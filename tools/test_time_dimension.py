"""时间维度快捷范围、边界、异常及原热力图聚合回归；仅使用临时数据。"""
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.utils.time_dimension import resolve_selection, filter_dates
from src.utils.time_dimension_ui import picker_html
from src.utils import scenic_admin as admin


class TimeDimensionTests(unittest.TestCase):
    def test_all_shortcuts_use_latest_dataset_date(self):
        cases = {
            '今天': ('2026-10-15', '2026-10-15'),
            '昨天': ('2026-10-14', '2026-10-14'),
            '近7天': ('2026-10-09', '2026-10-15'),
            '近30天': ('2026-09-16', '2026-10-15'),
            '本月': ('2026-10-01', '2026-10-15'),
            '上月': ('2026-09-01', '2026-09-30'),
        }
        for preset, expected in cases.items():
            selection = resolve_selection({'preset': preset}, '2026-10-15')
            self.assertEqual((selection['start'], selection['end']), expected)
            self.assertEqual(selection['label'], preset)
        initial = resolve_selection(latest='2026-10-15')
        self.assertEqual(initial['preset'], '近30天')
        self.assertEqual((date.fromisoformat(initial['end']) - date.fromisoformat(initial['start'])).days + 1, 30)

    def test_year_month_and_leap_boundaries(self):
        for latest, preset, expected in [
            ('2026-01-01', '昨天', ('2025-12-31', '2025-12-31')),
            ('2026-01-15', '上月', ('2025-12-01', '2025-12-31')),
            ('2024-03-03', '上月', ('2024-02-01', '2024-02-29')),
            ('2025-03-03', '上月', ('2025-02-01', '2025-02-28')),
        ]:
            result = resolve_selection({'preset': preset}, latest)
            self.assertEqual((result['start'], result['end']), expected)

    def test_custom_same_day_and_strict_validation(self):
        result = resolve_selection({'preset': '自定义', 'start': '2026-09-16', 'end': '2026-09-16'}, '2026-10-15')
        self.assertEqual(result['label'], '2026-09-16 ~ 2026-09-16')
        for raw in [
            {'preset': '自定义', 'start': '2026-10-15', 'end': '2026-10-14'},
            {'preset': '自定义', 'start': '2026-02-30', 'end': '2026-03-01'},
            {'preset': '自定义', 'start': '', 'end': '2026-03-01'},
            {'preset': '全部'}, [], 'bad JSON',
        ]:
            with self.assertRaises(ValueError):
                resolve_selection(raw, '2026-10-15')

    def test_preset_is_recomputed_when_latest_data_changes(self):
        old = resolve_selection(latest='2026-09-30')
        new = resolve_selection(json.dumps(old), '2026-10-15')
        self.assertEqual((new['start'], new['end']), ('2026-09-16', '2026-10-15'))

    def test_empty_dataset_has_no_system_date_fallback(self):
        result = resolve_selection()
        self.assertEqual((result['start'], result['end'], result['latest']), ('', '', ''))
        self.assertIn('暂无日期数据', picker_html(result))

    def test_inclusive_filter_and_invalid_rows(self):
        rows = [{'date': d} for d in ['invalid', '', '2026-10-01', '2026-10-02T23:59:59', '2026-10-03']]
        self.assertEqual(filter_dates(rows, '2026-10-01', '2026-10-02'), rows[2:4])
        self.assertEqual(filter_dates(rows, '2026-10-02', '2026-10-02'), rows[3:4])
        with self.assertRaises(ValueError):
            filter_dates(rows, '2026-10-03', '2026-10-01')


class HeatAggregationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'spot_visits.json'
        rows = [dict(date=d, spot='山门', hour=h, visits=v) for d,h,v in [
            ('2026-10-01', 7, 2), ('2026-10-02', 8, 3), ('2026-10-03', 8, 5), ('2026-10-04', 9, 99), ('bad', 8, 1000)]]
        self.path.write_text(json.dumps(rows), encoding='utf-8')
        for mock in [patch.object(admin, 'HEAT_FILE', self.path),
                     patch('src.utils.scenic_map_data.attraction_names', return_value=['山门'])]:
            mock.start()
            self.addCleanup(mock.stop)

    def test_range_keeps_hourly_matrix_and_table(self):
        figure, table = admin.heat_report('2026-10-01', '2026-10-03')
        self.assertEqual(table, [['山门', 10, '8:00']])
        self.assertEqual(list(figure.axes[0].images[0].get_array()[0,:3]), [2, 8, 0])

    def test_single_day_and_empty_ranges(self):
        self.assertEqual(admin.heat_report('2026-10-02', '2026-10-02')[1], [['山门', 3, '8:00']])
        self.assertEqual(admin.heat_report('2026-10-02')[1], [['山门', 3, '8:00']])
        self.assertEqual(admin.heat_report('2027-01-01', '2027-01-03')[1][0][1], 0)
        self.assertEqual(admin.heat_report('', '')[1][0][1], 0)
        self.assertEqual(admin.heat_dates()[0], '2026-10-04')


if __name__ == '__main__':
    unittest.main(verbosity=2)
