"""全部游客评论增删改查回归，使用临时数据，不修改正式评论。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import test_review_moderation as fixtures
from src.utils import data_store as store, review_management as manager, review_moderation as moderation
from src.utils.review_moderation_ui import detail_html


class ReviewManagementTests(unittest.TestCase):
    setUp = fixtures.ModerationTests.setUp

    def legacy(self, text='历史景区评论', spot='', **kwargs):
        return store.save_feedback('', 4, text, username='visitor', public=True, spot=spot, **kwargs)

    def get(self, key):
        return manager.get_review(self.users['manager'], key)

    def test_all_legacy_scenic_and_spot_reviews_are_visible_without_migration(self):
        scenic = self.legacy()
        spot = self.legacy('历史景点评论', '天王殿')
        store.save_feedback('', 1, '私有产品建议，不能混入评论')
        before = (Path(self.temp.name) / 'visitor_reviews.json').read_bytes()
        rows = manager.list_reviews(self.users['manager'])
        self.assertEqual({r['id'] for r in rows}, {scenic, spot})
        self.assertEqual({r['classification'] for r in rows}, {'未自动审核'})
        self.assertEqual((Path(self.temp.name) / 'visitor_reviews.json').read_bytes(), before)
        self.assertFalse((Path(self.temp.name) / moderation.LOG_FILE).exists())

    def test_merged_list_does_not_duplicate_audited_published_review(self):
        moderation.submit_comment(self.users['visitor'], 5, '山门环境安静，今天游览体验很好。')
        rows = manager.list_reviews(self.users['manager'])
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]['is_public'])

    def test_filters_search_both_kinds_authors_and_ids(self):
        scenic = self.legacy('山门附近交通方便')
        spot = self.legacy('放生池锦鲤很漂亮', '放生池·观音岛')
        self.assertEqual([r['id'] for r in manager.list_reviews(self.users['manager'], kind='景区评价')], [scenic])
        self.assertEqual([r['id'] for r in manager.list_reviews(self.users['manager'], kind='景点评论', spot='放生池·观音岛')], [spot])
        self.assertEqual([r['id'] for r in manager.list_reviews(self.users['manager'], keyword='锦鲤')], [spot])
        self.assertEqual(len(manager.list_reviews(self.users['manager'], keyword='VISITOR')), 2)
        self.assertEqual([r['id'] for r in manager.list_reviews(self.users['manager'], keyword=scenic)], [scenic])

    def test_admin_can_create_both_kinds_under_own_identity(self):
        admin = self.users['manager']
        scenic = manager.create_review(admin, 5, '管理员新增景区体验')
        spot = manager.create_review(admin, 3, '管理员新增天王殿体验', '景点评论', '天王殿')
        self.assertEqual(store.get_public_feedback()[0]['id'], scenic)
        self.assertEqual(store.get_public_feedback('天王殿')[0]['id'], spot)
        self.assertEqual(self.get(scenic)['username'], 'manager')
        self.assertEqual(self.get(scenic)['user_id'], admin['id'])
        self.assertEqual(self.get(scenic)['status'], 'approved')
        self.classify.assert_not_called()

    def test_edit_legacy_preserves_author_votes_replies_id_and_timestamp(self):
        key = self.legacy()
        store.vote_feedback(key, 'other', 'up')
        store.reply_feedback(key, 'other', '历史回复保持原样')
        before = store.get_feedback_detail(key)
        view = self.get(key)
        manager.edit_review(self.users['manager'], key, view['revision'], 2, '修改后的景点体验', '景点评论', '天王殿')
        after = store.get_feedback_detail(key)
        for field in ('id', 'username', 'user_id', 'timestamp', 'votes', 'replies'):
            self.assertEqual(after[field], before[field])
        self.assertEqual((after['rating'], after['comment'], after['spot']), (2, '修改后的景点体验', '天王殿'))
        self.assertEqual(store.get_public_feedback(), [])
        self.assertEqual(store.get_spot_feedback_summary('天王殿')['avg'], 2)
        self.assertEqual(self.get(key)['history'][-1]['before']['comment'], '历史景区评论')

    def test_stale_edit_or_delete_cannot_overwrite_other_changes(self):
        key = self.legacy()
        old = self.get(key)
        manager.edit_review(self.users['manager'], key, old['revision'], 5, '另一位管理员已修改', '景区评价')
        with self.assertRaises(ValueError):
            manager.edit_review(self.users['builder'], key, old['revision'], 1, '旧页面覆盖', '景区评价')
        with self.assertRaises(ValueError):
            manager.act_review(self.users['builder'], key, 'delete', old['revision'])
        self.assertEqual(store.get_feedback_detail(key)['comment'], '另一位管理员已修改')

    def test_pending_edit_does_not_publish_until_explicit_approval(self):
        self.classify.return_value = '广告导流'
        moderation.submit_comment(self.users['visitor'], 4, '这是待审核的游客评论')
        row = manager.list_reviews(self.users['manager'], status='待审核')[0]
        manager.edit_review(self.users['manager'], row['id'], row['revision'], 5, '修正为正常游览体验', '景区评价')
        self.assertEqual(store.get_public_feedback(), [])
        fresh = self.get(row['id'])
        self.assertEqual(fresh['status'], 'pending')
        manager.act_review(self.users['manager'], row['id'], 'approve', fresh['revision'])
        self.assertEqual(store.get_public_feedback()[0]['comment'], '修正为正常游览体验')

    def test_delete_legacy_hides_comment_but_preserves_interactions_and_audit(self):
        key = self.legacy()
        store.vote_feedback(key, 'other', 'down')
        row = self.get(key)
        manager.act_review(self.users['manager'], key, 'delete', row['revision'])
        self.assertIsNone(store.get_feedback_detail(key))
        self.assertEqual(store._load_json('visitor_reviews.json')[0]['votes'], {'other': 'down'})
        self.assertEqual(manager.list_reviews(self.users['manager'], status='已删除')[0]['id'], key)

    def test_bad_admin_inputs_do_not_create_reviews(self):
        for rating, text, kind, spot in ((0, '内容', '景区评价', ''), (1.2, '内容', '景区评价', ''),
                                         (True, '内容', '景区评价', ''), (5, '', '景区评价', ''),
                                         (5, '内容', '景点评论', ''), (5, '内容', '景点评论', '不存在的景点')):
            with self.assertRaises(ValueError):
                manager.create_review(self.users['manager'], rating, text, kind, spot)
        self.assertEqual(store.get_public_feedback(), [])

    def test_missing_legacy_author_id_cannot_ban_same_name_account(self):
        key = self.legacy()
        row = self.get(key)
        with self.assertRaises(ValueError):
            manager.act_review(self.users['manager'], key, 'ban', row['revision'])
        self.assertTrue(fixtures.auth.login('visitor', 'test1234')[0])

    def test_normal_users_staff_and_spoofed_roles_cannot_manage_comments(self):
        key = self.legacy()
        rev = self.get(key)['revision']
        for name in ('visitor', 'worker'):
            user = dict(self.users[name], role='developer')
            calls = ((manager.list_reviews, ()), (manager.get_review, (key,)),
                     (manager.create_review, (5, '伪造新增')), (manager.edit_review, (key, rev, 5, '伪造修改', '景区评价')),
                     (manager.act_review, (key, 'delete', rev)))
            for fn, args in calls:
                with self.assertRaises(PermissionError):
                    fn(user, *args)

    def test_deleted_and_processing_records_cannot_be_edited(self):
        key = self.legacy()
        manager.act_review(self.users['manager'], key, 'delete')
        with self.assertRaises(ValueError):
            manager.edit_review(self.users['manager'], key, self.get(key)['revision'], 5, '不能复活删除记录', '景区评价')

    def test_legacy_html_and_edits_are_escaped_in_detail(self):
        key = self.legacy('<script>alert(1)</script>')
        rendered = detail_html(self.get(key))
        self.assertNotIn('<script>', rendered)
        self.assertIn('&lt;script&gt;', rendered)


if __name__ == '__main__':
    unittest.main(verbosity=2)
