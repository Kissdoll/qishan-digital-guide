"""Shared, persistent itineraries for the planner, guide and management UI."""
import copy
import json
import math
import os
import threading
import uuid
from datetime import datetime
from pathlib import Path
from src.utils.scenic_sites import scoped_path, is_legacy

FILE = Path(__file__).resolve().parents[2] / 'data' / 'tour_routes.json'
_lock = threading.RLock()

DEFAULT_THEMES = {
    'ROUTE_001': ('沿建筑与文化脉络深入游览', '从入口空间进入主要殿宇，再追溯石松古寺的历史，最后在牌坊收束行程。适合愿意停下来观察建筑、阅读介绍的游客。', '逐站停留，先看建筑整体，再观察雕刻与匾额；殿内参观遵守现场提示。'),
    'ROUTE_002': ('观察自然与建筑的亲子行程', '以池畔观察作为开场，再从匾额、龙柱和建筑细节中寻找孩子容易理解的主题，控制讲解长度，多留互动时间。', '池边看护儿童；不把喂食或放生作为必选活动。五观堂以外观与斋堂文化介绍为主，用餐可另查看素食餐厅。'),
    'ROUTE_003': ('由全景到细节的摄影行程', '在入口记录建筑轮廓，在天王殿与大雄宝殿寻找线条和雕刻，再转向池畔环境与终点合影，形成不同尺度的照片组合。', '先拍全景、再拍细节；光线以当天现场为准。避让通道，尊重现场拍摄规定。'),
    'ROUTE_004': ('从礼佛空间回到历史根脉', '以大雄宝殿认识当下寺院格局，再到石松古寺关注历史遗存，最后通过牌坊理解整段游览的文化主题。', '减少单纯打卡，把时间留给文物和介绍阅读；遇到关闭区域只在允许范围内参观。'),
}


def _defaults():
    if not is_legacy():
        return []
    from src.utils.recommendation import ROUTES, VISIT_PREFERENCES
    prefs = {p['route_id']: p for p in VISIT_PREFERENCES}
    routes = copy.deepcopy(ROUTES)
    for route in routes:
        route['headline'], route['intro'], route['advice'] = DEFAULT_THEMES[route['id']]
        route['preference_title'] = prefs[route['id']]['title']
        route['preference_subtitle'] = prefs[route['id']]['subtitle']
        route['version'] = 0
    return routes


def list_routes():
    """Read on demand so edits are visible without restarting the application."""
    with _lock:
        file = scoped_path(FILE)
        if not file.exists():
            return _defaults()
        try:
            data = json.loads(file.read_text(encoding='utf-8'))
            routes = data['routes']
            if data['schema'] != 1 or not isinstance(routes, list):
                raise ValueError('invalid schema')
            ids = [r['id'] for r in routes]
            if len(ids) != len(set(ids)):
                raise ValueError('duplicate route id')
            for route in routes:
                if not isinstance(route['version'], int):
                    raise ValueError('invalid route version')
                _validate(route)
            return routes
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise RuntimeError('游览路线资料读取失败，请检查或恢复 data/tour_routes.json。现有文件不会被覆盖。') from exc


def preferences():
    from src.utils.recommendation import VISIT_PREFERENCES
    routes = list_routes()
    order = {p['route_id']: i for i, p in enumerate(VISIT_PREFERENCES)}
    routes.sort(key=lambda r: order.get(r['id'], len(order)))
    return [dict(key=r['id'], route_id=r['id'], title=r['preference_title'],
                 subtitle=r['preference_subtitle']) for r in routes]


def _text(value, label, minimum=0, maximum=500):
    if not isinstance(value, str):
        raise ValueError(f'{label}需要填写文字。')
    value = ' '.join(value.split())
    if not minimum <= len(value) <= maximum:
        raise ValueError(f'{label}需要 {minimum}—{maximum} 个字。')
    if '<' in value or '>' in value:
        raise ValueError(f'{label}请使用纯文字。')
    return value


def _validate(data):
    route = {key: _text(data.get(key, ''), label, minimum, maximum)
             for key, label, minimum, maximum in (
                 ('name', '路线名称', 2, 60), ('target', '适合人群', 1, 120),
                 ('headline', '路线主题', 0, 120), ('intro', '路线简介', 5, 2000),
                 ('advice', '游览建议', 0, 1000),
                 ('preference_title', '偏好名称', 2, 60),
                 ('preference_subtitle', '偏好说明', 0, 120))}
    try:
        hours = float(data.get('hours'))
    except (ValueError, TypeError):
        raise ValueError('预计时长需要填写大于 0、不超过 72 的小时数。') from None
    if not math.isfinite(hours) or not 0 < hours <= 72:
        raise ValueError('预计时长需要填写大于 0、不超过 72 的小时数。')
    route['hours'] = int(hours) if hours.is_integer() else hours
    aliases = data.get('aliases', [])
    if not isinstance(aliases, list) or len(aliases) > 30:
        raise ValueError('路线别名最多填写 30 个。')
    route['aliases'] = list(dict.fromkeys(_text(a, '路线别名', 2, 60) for a in aliases))
    stops = data.get('stops')
    if not isinstance(stops, list) or not 2 <= len(stops) <= 30:
        raise ValueError('一条路线需要包含 2—30 个沿途景点。')
    route['stops'] = []
    for stop in stops:
        if not isinstance(stop, dict):
            raise ValueError('沿途景点格式不正确。')
        item = dict(spot=_text(stop.get('spot', ''), '景点名称', 1, 60),
                    tip=_text(stop.get('tip', ''), '站点讲解要点', 1, 500))
        display = _text(stop.get('as', ''), '讲解显示名', 0, 60)
        if display:
            item['as'] = display
        route['stops'].append(item)
    names = [s['spot'] for s in route['stops']]
    if len(names) != len(set(names)):
        raise ValueError('沿途景点不能重复，请检查站点列表。')
    return route


def _write(routes):
    file = scoped_path(FILE)
    file.parent.mkdir(parents=True, exist_ok=True)
    temporary = file.with_name(file.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(dict(schema=1, routes=routes), ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temporary, file)
    finally:
        temporary.unlink(missing_ok=True)


def save_route(user, route_id, fields, expected_version=None):
    from src.utils.user_auth import require_section
    from src.utils.scenic_map_data import load_attractions
    account = require_section(user, 'console')
    route = _validate(fields)
    spots = {s['name'] for s in load_attractions()}
    if any(s['spot'] not in spots for s in route['stops']):
        raise ValueError('沿途景点必须从景区地图已有景点中选择。')
    with _lock:
        routes = list_routes()
        old = next((r for r in routes if r['id'] == route_id), None)
        if route_id and old is None:
            raise ValueError('这条路线已被删除，请刷新列表。')
        if old and expected_version != old['version']:
            raise ValueError('这条路线已被其他操作更新，请重新加载后编辑。')
        if any(r['id'] != route_id and r['name'] == route['name'] for r in routes):
            raise ValueError('已有同名路线，请使用其他名称。')
        route.update(id=route_id or 'ROUTE_' + uuid.uuid4().hex,
                     version=old['version'] + 1 if old else 1,
                     updated_by=account['username'], updated_at=datetime.now().isoformat(timespec='seconds'))
        if old:
            routes[routes.index(old)] = route
        else:
            routes.append(route)
        _write(routes)
    return route


def delete_route(user, route_id, expected_version=None):
    from src.utils.user_auth import require_section
    require_section(user, 'console')
    with _lock:
        routes = list_routes()
        old = next((r for r in routes if r['id'] == route_id), None)
        if old is None:
            raise ValueError('请选择仍然存在的路线。')
        if expected_version != old['version']:
            raise ValueError('这条路线已被其他操作更新，请重新加载后删除。')
        _write([r for r in routes if r['id'] != route_id])
