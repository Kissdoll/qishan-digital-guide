"""Half-star persistence, moderation, maintenance, statistics and UI contracts."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import test_review_moderation as fixtures
from src.utils import data_store as store, map_ratings, review_management as management
from src.utils import review_moderation as moderation, admin_records
from src.utils.public_reviews import public_feedback_page
from src.utils.review_discussion import review_html, spot_summary_html
from src.utils.ratings import SCORES, normalize_rating


class HalfStarTests(unittest.TestCase):
    setUp = fixtures.ModerationTests.setUp

    def test_all_ten_scores_roundtrip_without_truncation(self):
        for score in SCORES:
            store.save_feedback('', score, '游览体验', username='visitor', public=True, spot='天王殿')
            store.save_feedback('', score, '产品建议', username='visitor')
        self.assertEqual(sorted(r['rating'] for r in store.get_public_feedback('天王殿')), list(SCORES))
        stats = store.get_feedback_stats()
        summary = store.get_spot_feedback_summary('天王殿')
        analysis = store.get_feedback_analysis()
        for distribution in (stats['distribution'], summary['distribution'], analysis['rating_breakdown']):
            self.assertEqual(sum(distribution.values()), 10)
            self.assertTrue(all(count == 1 for count in distribution.values()))
        self.assertEqual((stats['avg_rating'], summary['avg']), (2.75, 2.75))
        self.assertEqual(map_ratings.spot_ratings()['天王殿'], dict(avg=2.75, count=10))
        self.assertIn('0.5 星', spot_summary_html('天王殿'))
        self.assertIn('4.5 / 5 分', review_html(dict(rating=4.5)))
        store.save_feedback('', 4.5, '景区体验', username='visitor', public=True)
        self.assertIn('width:50%', public_feedback_page()[0])

    def test_moderation_and_admin_edits_preserve_half_scores(self):
        result = moderation.submit_comment(self.users['visitor'], 4.5, '天王殿的环境安静，参观体验很好。', '天王殿')
        self.assertEqual(result['status'], 'published')
        row = store.get_public_feedback('天王殿')[0]
        self.assertEqual(row['rating'], 4.5)
        audited = moderation.list_records(self.users['manager'], '全部')[0]
        self.assertEqual(audited['rating'], 4.5)
        view = management.get_review(self.users['manager'], row['id'])
        management.edit_review(self.users['manager'], row['id'], view['revision'], 3.5, '调整后的游览体验', '景点评论', '天王殿')
        self.assertEqual(store.get_feedback_detail(row['id'])['rating'], 3.5)
        self.assertEqual(map_ratings.spot_ratings()['天王殿']['avg'], 3.5)
        created = management.create_review(self.users['manager'], 0.5, '新增的景区游览评价')
        self.assertEqual(store.get_feedback_detail(created)['rating'], 0.5)
        key = store.save_feedback('', 4.5, '希望讲解更详细', username='visitor')
        original = admin_records.get_record(self.users['manager'], 'feedback', key)
        updated = admin_records.edit_record(self.users['manager'], 'feedback', key,
                    admin_records.revision(original), rating=2.5, comment='修改产品建议')
        self.assertEqual(updated['rating'], 2.5)

    def test_empty_invalid_and_nonfinite_scores_are_rejected(self):
        for score in (None, True, False, 0, -0.5, 5.5, 1.2, float('nan'), float('inf'), ''):
            with self.subTest(score=score):
                with self.assertRaises(ValueError):
                    normalize_rating(score)
                with self.assertRaises(ValueError):
                    store.save_feedback('', score, '无效评分不得写入')
        self.assertEqual(store._load_json('feedback.json'), [])

    def test_pending_review_keeps_half_score_after_manual_approval(self):
        self.classify.return_value = '广告导流'
        result = moderation.submit_comment(self.users['visitor'], 4.5, '天王殿参观体验很好，建议增加休息区域。', '天王殿')
        self.assertEqual(result['status'], 'pending')
        self.assertEqual(store.get_public_feedback('天王殿'), [])
        row = management.list_reviews(self.users['manager'], status='待审核')[0]
        self.assertEqual(row['rating'], 4.5)
        management.act_review(self.users['manager'], row['id'], 'approve', row['revision'])
        self.assertEqual(store.get_public_feedback('天王殿')[0]['rating'], 4.5)


if __name__ == '__main__':
    unittest.main()
