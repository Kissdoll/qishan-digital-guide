"""地图评分的真实存储汇总及 Gradio 刷新链路测试；数据全部在临时目录。"""
import html
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.utils import data_store as store, map_ratings


class RatingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.mock = patch.object(store, 'DATA_DIR', self.temp.name)
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def review(self, spot, rating, **extra):
        return dict({'spot': spot, 'rating': rating, 'public': True,
                     'source': 'visitor_comment_area'}, **extra)

    def test_average_and_exclusions(self):
        store._save_json('visitor_reviews.json', [
            self.review('天王殿', 5), self.review('天王殿', 4),
            self.review('山门', 3), self.review('', 1),
            self.review('天王殿', 1, public=False),
            self.review('天王殿', 1, source='usage_suggestion'),
            *[self.review('天王殿', x) for x in (True, 0, 6, '5', None, 4.3)]])
        store._save_json('feedback.json', [self.review('山门', 1)])
        self.assertEqual(map_ratings.spot_ratings(), {
            '山门': {'avg': 3, 'count': 1}, '天王殿': {'avg': 4.5, 'count': 2}})

    def test_no_cache_after_edit_delete_or_approval(self):
        rows = [self.review('天王殿', 5), self.review('山门', 2, public=False)]
        store._save_json('visitor_reviews.json', rows)
        self.assertNotIn('山门', map_ratings.spot_ratings())
        rows[0]['rating'] = 1
        rows[1]['public'] = True
        store._save_json('visitor_reviews.json', rows)
        self.assertEqual(map_ratings.spot_ratings()['天王殿']['avg'], 1)
        self.assertEqual(map_ratings.spot_ratings()['山门']['avg'], 2)
        rows[0]['public'] = False
        store._save_json('visitor_reviews.json', rows)
        self.assertNotIn('天王殿', map_ratings.spot_ratings())

    def test_empty_and_unrounded_average(self):
        self.assertEqual(map_ratings.spot_ratings(), {})
        store._save_json('visitor_reviews.json', [self.review('山门', r) for r in (5, 4, 4)])
        self.assertEqual(map_ratings.spot_ratings()['山门']['avg'], 13 / 3)

    def test_signal_contains_only_escaped_summary(self):
        store._save_json('visitor_reviews.json', [self.review('<测试>', 5, username='secret', comment='private')])
        signal = map_ratings.ratings_signal_html()
        self.assertNotIn('<测试>', signal)
        self.assertNotIn('secret', signal)
        self.assertNotIn('private', signal)
        payload = signal.split(' hidden>', 1)[1].split('</span>', 1)[0]
        self.assertEqual(json.loads(html.unescape(payload)), {'<测试>': {'avg': 5, 'count': 1}})


class MapIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.test_visitor_requirements import RequirementsTest
        cls.fixture = RequirementsTest
        cls.addClassCleanup(RequirementsTest.doClassCleanups)
        RequirementsTest.setUpClass()
        cls.demo, cls.app = RequirementsTest.demo, RequirementsTest.app

    def test_timer_updates_signal_only(self):
        events = [e for e in self.demo.fns.values()
                  if e.fn and e.fn.__name__ == 'ratings_signal_html']
        self.assertEqual(len(events), 1)
        self.assertEqual([o.elem_id for o in events[0].outputs], ['scenic-map-ratings'])
        self.assertFalse(events[0].queue)
        timers = [c for c in self.demo.config['components'] if c['type'] == 'timer']
        self.assertTrue(any(t['props']['value'] == 5 and t['props']['active'] for t in timers))

    def test_initial_iframe_injection(self):
        with patch.object(map_ratings, 'spot_ratings', return_value={'天王殿': {'avg': 4.5, 'count': 2}}):
            markup = html.unescape(self.app._build_scenic_map_html())
        self.assertIn('let SPOT_RATINGS = {"天王殿": {"avg": 4.5, "count": 2}};', markup)
        self.assertIn('startRatingLink();', markup)


if __name__ == '__main__':
    unittest.main(verbosity=2)
