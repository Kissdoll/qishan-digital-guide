"""时间维度：所有快捷范围以数据最新日为锚点，区间包含首尾两天。"""
from datetime import date, datetime, timedelta
import json

PRESETS = ('今天', '昨天', '近7天', '近30天', '本月', '上月', '自定义')


def iso_day(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value or '')[:10]).isoformat()
    except ValueError:
        return ''


def resolve_selection(raw=None, latest=''):
    """快捷选项每次按最新数据重新计算；自定义严格校验，不静默改写结束日。"""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            raise ValueError('请选择有效的时间范围。')
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError('请选择有效的时间范围。')
    preset = raw.get('preset', '近30天')
    if preset not in PRESETS:
        raise ValueError('请选择有效的时间维度。')
    latest = iso_day(latest)
    if preset == '自定义':
        start, end = iso_day(raw.get('start')), iso_day(raw.get('end'))
        if not start or not end:
            raise ValueError('请选择完整的开始日期和结束日期。')
        if end < start:
            raise ValueError('结束日期不能早于开始日期。')
    elif latest:
        anchor = date.fromisoformat(latest)
        end = anchor
        if preset == '今天':
            start = anchor
        elif preset == '昨天':
            start = end = anchor - timedelta(days=1)
        elif preset in ('近7天', '近30天'):
            start = anchor - timedelta(days=6 if preset == '近7天' else 29)
        elif preset == '本月':
            start = anchor.replace(day=1)
        else:
            end = anchor.replace(day=1) - timedelta(days=1)
            start = end.replace(day=1)
        start, end = start.isoformat(), end.isoformat()
    else:
        start = end = ''
    return dict(preset=preset, start=start, end=end, latest=latest,
                label=f'{start} ~ {end}' if preset == '自定义' else preset)


def filter_dates(rows, start, end, field='date'):
    """只替换筛选步骤；不参与热力图矩阵、统计或渲染。"""
    first, last = iso_day(start), iso_day(end)
    if not first or not last:
        return []
    if last < first:
        raise ValueError('结束日期不能早于开始日期。')
    return [row for row in rows if first <= iso_day(row.get(field)) <= last]


def resolve_rows(raw, rows, field='timestamp', *, start='', end=''):
    """基于当前业务可访问数据计算范围；数字和旧名称仅供内部调用兼容。"""
    dates = sorted({day for row in rows if (day := iso_day(row.get(field)))})
    latest = dates[-1] if dates else ''
    aliases = {'全部时间': 0, '今天': 1, '最近7天': 7, '最近30天': 30}
    if isinstance(raw, str) and raw in aliases:
        raw = aliases[raw]
    if raw == '自定义时间':
        if not iso_day(start) or not iso_day(end):
            raise ValueError('自定义时间请输入起止日期，格式为 YYYY-MM-DD。')
        raw = dict(preset='自定义', start=start, end=end)
    if type(raw) is int:
        if raw < 0:
            raise ValueError('请选择有效的时间范围。')
        if raw in (1, 7, 30):
            raw = {'preset': {1: '今天', 7: '近7天', 30: '近30天'}[raw]}
        elif latest:
            first = dates[0] if raw == 0 else (date.fromisoformat(latest) - timedelta(days=raw - 1)).isoformat()
            raw = dict(preset='自定义', start=first, end=latest)
        else:
            raw = None
    return resolve_selection(raw, latest)
