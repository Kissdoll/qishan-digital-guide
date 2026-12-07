"""地图列表评分：只输出已公开景点评论的汇总，不向前端传递评论或身份。"""
import html
import json

from src.utils import data_store as store
from src.utils.ratings import valid_rating


def spot_ratings():
    """一次读取评论库；保留未舍入均值用于排序，展示层再保留一位小数。"""
    totals = {}
    with store._w_lock:
        records = store._load_json('visitor_reviews.json')
    for record in records:
        if not record.get('public') or record.get('source') != 'visitor_comment_area':
            continue
        spot = (record.get('spot') or '').strip()
        rating = record.get('rating')
        if not spot or not valid_rating(rating):
            continue
        total, count = totals.get(spot, (0, 0))
        totals[spot] = (total + rating, count + 1)
    return {spot: {'avg': total / count, 'count': count}
            for spot, (total, count) in sorted(totals.items())}


def ratings_signal_html():
    """Gradio 定时刷新这个隐藏信号；不替换地图 iframe。"""
    payload = html.escape(json.dumps(spot_ratings(), ensure_ascii=False), quote=True)
    return ('<style>#scenic-map-ratings{display:none!important}</style>'
            '<span data-map-ratings="true" hidden>' + payload + '</span>')
