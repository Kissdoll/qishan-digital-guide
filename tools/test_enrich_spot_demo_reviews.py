"""演示评价追加、保留历史数据、备份及幂等验证。"""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from tools import enrich_spot_demo_reviews as seed


class EnrichTests(unittest.TestCase):
    def setUp(self):
        self.spots = [{'name': name} for name in seed.TARGETS]
        self.existing = [dict(id=f'old-{i}-{j}', spot=s['name'], rating=r, public=True,
                              source='visitor_comment_area', votes={'someone': 'up'}, replies=[{'comment': '保留回复'}])
                         for i, s in enumerate(self.spots) for j, r in enumerate((5, 4, 3, 2, 5, 3))]

    def test_all_fifteen_display_averages_are_distinct(self):
        before = copy.deepcopy(self.existing)
        added = seed.build_demo_records(self.existing, self.spots)
        self.assertEqual(self.existing, before)
        self.assertEqual(len(added), 210)
        self.assertEqual(len({r['id'] for r in added}), 210)
        averages = []
        for name, target in seed.TARGETS.items():
            rows = [r for r in self.existing + added if r['spot'] == name]
            self.assertEqual(len(rows), 20)
            avg = sum(r['rating'] for r in rows) / len(rows)
            self.assertAlmostEqual(avg, target)
            averages.append(f'{avg:.1f}')
        self.assertEqual(len(set(averages)), 15)
        self.assertTrue(all(r['is_demo'] and r['demo_batch'] == seed.BATCH for r in added))
        self.assertEqual(len({r['comment'] for r in added}), 210)

    def test_rerun_does_not_overwrite_admin_edits(self):
        added = seed.build_demo_records(self.existing, self.spots)
        added[0].update(rating=1, comment='管理员已修改', public=False)
        added[0]['votes'] = {'someone': 'down'}
        self.assertEqual(seed.build_demo_records(self.existing + added, self.spots), [])

    def test_dry_run_apply_backup_and_no_duplicate(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'visitor_reviews.json'
            file.write_text(json.dumps(self.existing), encoding='utf-8')
            before = file.read_bytes()
            self.assertEqual(seed.enrich(folder, self.spots)['added'], 210)
            self.assertEqual(file.read_bytes(), before)
            report = seed.enrich(folder, self.spots, apply=True)
            self.assertEqual((Path(report['backup']) / file.name).read_bytes(), before)
            saved = json.loads(file.read_text(encoding='utf-8'))
            self.assertEqual(saved[:len(self.existing)], self.existing)
            self.assertEqual(seed.enrich(folder, self.spots, apply=True)['added'], 0)

    def test_corrupt_data_is_not_replaced(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'visitor_reviews.json'
            file.write_text('{broken', encoding='utf-8')
            with self.assertRaises(ValueError):
                seed.enrich(folder, self.spots, apply=True)
            self.assertEqual(file.read_text(encoding='utf-8'), '{broken')


if __name__ == '__main__':
    unittest.main()
