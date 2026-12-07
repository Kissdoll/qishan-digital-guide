"""后台日期数据源；仅提供区间，保留原有统计和分页。"""
from src.utils import data_store as store
from src.utils.time_dimension import resolve_rows


def source_selection(raw=None, source='feedback'):
    filename = {'chat': 'chat_logs.json', 'feedback': 'feedback.json'}[source]
    rows = store._load_json(filename)
    if source == 'chat':
        rows = [dict(row, timestamp=row.get('timestamp') or row.get('date')) for row in rows]
    return resolve_rows(raw, rows, 'timestamp')


def range_pair(selection):
    return selection['start'], selection['end']
