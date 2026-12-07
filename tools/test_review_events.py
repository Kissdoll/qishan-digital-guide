"""公开评论活动推送、审核隔离和滚动窗口回归，不监听端口。"""
import asyncio
import json
import unittest
from unittest.mock import patch

from src.utils import data_store as store, user_auth as auth, review_events, review_moderation as moderation
from src.utils.volunteer_events import ActivityHub
from tools import test_volunteer_events as volunteer_tests


class ReviewActivityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        volunteer_tests.ActivityTests.setUp(self)
        self.hub = ActivityHub(roles=None, event_filter=lambda kind: kind == 'reviews_changed')
        mock = patch.object(review_events, 'HUB', self.hub)
        mock.start()
        self.addCleanup(mock.stop)

    async def test_public_publish_notifies_and_private_suggestions_do_not(self):
        token = self.hub.issue(self.users[0])
        listener = self.hub.subscribe(token)
        store.save_feedback('', 5, '这是一条公开的景区评价。', username=self.users[2]['username'], public=True)
        await asyncio.sleep(0)
        self.assertEqual(listener[1].get_nowait(), {'type':'activity', 'kind':'reviews_changed'})
        store.save_feedback('', 2, '这是私有的产品建议，不能发往公开评论区。', username=self.users[2]['username'])
        await asyncio.sleep(.01)
        self.assertTrue(listener[1].empty())
        self.hub.unsubscribe(token, listener)
        self.hub.revoke(token)

    async def test_pending_review_only_notifies_after_manual_approval(self):
        token = self.hub.issue(self.users[2])
        listener = self.hub.subscribe(token)
        with patch.object(moderation, 'classify_comment', return_value='审核异常'):
            result = moderation.submit_comment(self.users[0], 5, '景区的道路很清晰，散步的体验不错。')
        self.assertEqual(result['status'], 'pending')
        await asyncio.sleep(0)
        self.assertTrue(listener[1].empty())
        row = moderation.list_records(self.users[5])[0]
        moderation.moderate_record(self.users[5], row['id'], 'approve')
        await asyncio.sleep(0)
        self.assertEqual(listener[1].get_nowait()['kind'], 'reviews_changed')
        self.assertEqual(len(store.get_public_feedback()), 1)
        self.hub.unsubscribe(token, listener)
        self.hub.revoke(token)

    async def test_all_frontend_roles_can_subscribe_and_logout_revokes_connection(self):
        for user in self.users.values():
            token = self.hub.issue(user)
            listener = self.hub.subscribe(token)
            self.hub.revoke(token)
            await asyncio.sleep(0)
            self.assertEqual(listener[1].get_nowait()['type'], 'revoked')
            self.hub.unsubscribe(token, listener)
        self.assertEqual(self.hub.listeners, {})


class ReviewPanelActivityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.test_visitor_requirements import RequirementsTest
        cls.addClassCleanup(RequirementsTest.doClassCleanups)
        RequirementsTest.setUpClass()
        cls.demo = RequirementsTest.demo
        cls.user = auth.login('fixture', 'test1234')[2]

    def event(self, name):
        return next(e for e in self.demo.fns.values() if e.fn and e.fn.__name__ == name)

    def setUp(self):
        store._save_json('visitor_reviews.json', [dict(id=f'r{i:03}', timestamp=f'2024-06-03 12:{i:02}:00',
            username='fixture', rating=5, comment=f'景区游览体验{i}', public=True, source='visitor_comment_area',
            spot='', replies=[], votes={}) for i in range(35)])

    def test_both_panels_have_activity_refresh_and_no_refresh_buttons(self):
        self.assertFalse(any(c['type']=='button' and c['props'].get('value')=='刷新评论' for c in self.demo.config['components']))
        events = [e for e in self.demo.fns.values() if e.fn and e.fn.__name__=='review_activity_refresh']
        self.assertEqual(len(events), 2)
        components = {c['id']:c for c in self.demo.config['components']}
        for event in events:
            self.assertEqual(event.targets[0][1], 'input')
            self.assertEqual(components[event.targets[0][0]]['props']['elem_id'], 'review-activity-signal')
            self.assertEqual(len(event.outputs), 4)
            self.assertTrue(all(value=={'__type__':'update'} for value in event.fn(None, {})))

    def test_new_review_preserves_older_record_anchor_and_invalidates_old_scroll_requests(self):
        first = self.event('first_page').fn()
        scroll = self.event('scroll_reviews')
        older = scroll.fn(json.dumps(dict(start=20,token=first[3]['token'],spot='')), first[3])
        store.save_feedback('', 5, '新发布的景区评价。', username='fixture', public=True)
        refresh = self.event('review_activity_refresh')
        updated = refresh.fn(self.user, older[3])
        self.assertEqual(updated[0][0]['id'], older[0][0]['id'])
        self.assertNotEqual(updated[3]['token'], older[3]['token'])
        stale = scroll.fn(json.dumps(dict(start=0,token=older[3]['token'],spot='')), updated[3])
        self.assertTrue(all(value=={'__type__':'update'} for value in stale))
        top = refresh.fn(self.user, first[3])
        self.assertIn('新发布', top[0][0]['comment'])


if __name__ == '__main__':
    unittest.main()
