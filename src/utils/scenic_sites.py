"""Saved service areas and the single globally active area.

Complete material saved by the site center becomes authoritative for every reader.
Operational records keep their existing area directories; accounts and visitor
records are never migrated or overwritten by material editing.
"""
import copy
import json
import math
import os
import re
import threading
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILE = ROOT / 'data' / 'scenic_sites.json'
SEEDS = ROOT / 'assets' / 'scenics' / 'sites.json'
LEGACY_ID = 'wanfo'
CAMPUS_ID = 'fjnu_qishan'
_lock = threading.RLock()
_context = ContextVar('service_scenic_id', default=None)


def _read():
    path = FILE if FILE.exists() else SEEDS
    try:
        state = json.loads(path.read_text(encoding='utf-8-sig'))
        assert state['schema'] == 1 and isinstance(state['sites'], list)
        ids = [s['id'] for s in state['sites']]
        assert len(ids) == len(set(ids)) and state['active_id'] in ids
        assert all(re.fullmatch(r'[a-z0-9_]{1,64}', key) for key in ids)
        return state
    except (OSError, ValueError, KeyError, TypeError, AssertionError) as exc:
        raise RuntimeError('景区配置读取失败，请检查或恢复 scenic_sites.json；原资料未被覆盖。') from exc


def _write(state):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = FILE.with_name(FILE.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temporary, FILE)
    finally:
        temporary.unlink(missing_ok=True)


def list_sites():
    with _lock:
        return copy.deepcopy(_read()['sites'])


def ensure_sites():
    with _lock:
        if not FILE.exists():
            _write(_read())


def active_id():
    return _context.get() or _read()['active_id']


def current_service_id():
    """The published area, even while an older in-flight request is pinned."""
    return _read()['active_id']


def active_token():
    state = _read()
    site = next(s for s in state['sites'] if s['id'] == state['active_id'])
    from src.utils.route_store import FILE as route_file
    route_file = scoped_path(route_file, state['active_id'])
    revision = str(route_file.stat().st_mtime_ns) if route_file.exists() else '0'
    return f"{state['active_id']}:{state.get('epoch', 0)}:{site.get('version', 0)}:{revision}"


def get_site(site_id=None):
    key = site_id or active_id()
    site = next((s for s in list_sites() if s['id'] == key), None)
    if site is None:
        raise ValueError('景区不存在，请刷新列表。')
    return site


def is_legacy():
    return active_id() == LEGACY_ID


def scoped_path(path, site_id=None):
    path = Path(path)
    key = site_id or active_id()
    if not re.fullmatch(r'[a-z0-9_]{1,64}', key):
        raise ValueError('无效的景区标识。')
    return path if key == LEGACY_ID else path.parent / 'scenics' / key / path.name


@contextmanager
def site_scope(site_id=None):
    token = _context.set(site_id or active_id())
    try:
        yield
    finally:
        _context.reset(token)


def scenic_request(function):
    @wraps(function)
    def call(*args, **kwargs):
        with site_scope():
            return function(*args, **kwargs)
    return call


def require_developer(user):
    from src.utils.user_auth import current_account
    return current_account(user, ('developer',))


def managed_content():
    return bool(get_site().get('content_managed'))


@contextmanager
def edit_scope(user, site_id):
    # Validate the real session against the published area before selecting an
    # inactive profile. Only the checked internal identity crosses this boundary.
    account = require_developer(user)
    get_site(site_id)
    with site_scope(site_id):
        yield account


def editable_site(site_id=None):
    """Complete effective material, including older map and administrator edits."""
    site = get_site(site_id)
    if not site.get('content_managed'):
        from src.utils.scenic_map_data import load_all_spots
        with site_scope(site['id']):
            site['spots'] = [{k: v for k, v in s.items() if k != 'raw'} for s in load_all_spots()]
        if site['id'] == LEGACY_ID:
            from src.utils.recommendation import ATTRACTION_KEYWORDS
            from src.utils.scenic_facts import SCENIC_FACTS_HEAD, _SCENIC_FACTS_TAIL, _OFF_MAP_SPOTS
            site['intro'] = site.get('intro') or ''
            if not site.get('knowledge'):
                overview = SCENIC_FACTS_HEAD.split('一、寺院概况', 1)[-1].strip()
                culture = _SCENIC_FACTS_TAIL.split('四、实用信息', 1)[0].strip()
                site['knowledge'] = overview + '\n\n' + culture
            defaults = dict(opening='07:00—19:00；具体以现场公告为准。', tickets='门票免费；具体以现场公告为准。',
                            transport='公交171路直达旗山万佛寺站，357路、923路可达。地铁2号线厚庭站或董屿·师大站转车；现场交通安排优先。',
                            contact='0591-22815043', rules='大殿内禁止拍照；禁止大声喧哗和携带荤食入寺；着装得体，不随意触摸佛像文物，香烛在指定区域点燃。')
            for key, value in defaults.items():
                site[key] = site.get(key) or value
            names = {s['name'] for s in site['spots']}
            for name, facts in _OFF_MAP_SPOTS:
                if name not in names:
                    site['spots'].append(dict(name=name, desc=facts, facts=facts, geo=None, px=None, img=None))
            for spot in site['spots']:
                spot.setdefault('aliases', ATTRACTION_KEYWORDS.get(spot['name'], []))
    for spot in site['spots']:
        spot.setdefault('id', 'spot_' + uuid.uuid5(uuid.NAMESPACE_URL, site['id'] + ':' + spot['name']).hex)
        spot.setdefault('images', [spot['img']] if spot.get('img') else [])
        spot.setdefault('facts', spot.get('desc', ''))
    legacy = site['id'] == LEGACY_ID
    defaults = dict(login_title='智游旗山，慧解万佛' if legacy else site['name'],
                    login_subtitle='用 AI 发现更深的文化，用科技解锁更好的旅行体验',
                    login_tagline='一座寺庙 · 一段故事 · 一次心灵之旅' if legacy else '发现风景 · 了解故事 · 记录旅程',
                    sidebar_note='智游旗山，慧解万佛。' if legacy else '了解' + site['name'],
                    footer_text=site['name'] + ' AI 数字导游 · 管理后台',
                    welcome_title='欢迎使用 传图问导游', welcome_text='上传图片或语音提问，开启你的旅行咨询之旅')
    for key, value in defaults.items():
        site.setdefault(key, value)
    return site


def _text(value, label, limit=2000):
    if not isinstance(value, str) or len(value.strip()) > limit or '<' in value or '>' in value:
        raise ValueError(f'{label}请填写不超过 {limit} 字的纯文字。')
    return value.strip()


def save_site(user, site_id, fields, expected_version=None):
    account = require_developer(user)
    return _save_site(account, site_id, fields, expected_version)


def save_spots(user, spots, expected_version):
    """Existing console may edit spot content, but cannot edit service settings."""
    from src.utils.user_auth import require_section
    account = require_section(user, 'console')
    site = editable_site()
    if not site.get('content_managed'):
        raise ValueError('该景区尚未启用统一资料管理。')
    return _save_site(account, site['id'], dict(site, spots=spots), expected_version)


def _save_site(account, site_id, fields, expected_version):
    clean = {key: _text(fields.get(key, ''), label, limit) for key, label, limit in (
        ('name', '景区名称', 80), ('intro', '景区简介', 4000), ('address', '地址', 300),
        ('opening', '开放与预约说明', 1500), ('tickets', '票务说明', 1000),
        ('transport', '交通说明', 1500), ('contact', '联系方式', 500),
        ('knowledge', '补充讲解资料', 16000))}
    if len(clean['name']) < 2:
        raise ValueError('景区名称至少需要两个字。')
    with _lock:
        state = _read()
        old = next((s for s in state['sites'] if s['id'] == site_id), None)
        if site_id and old is None:
            raise ValueError('景区已不存在，请刷新列表。')
        if old and expected_version != old.get('version', 0):
            raise ValueError('资料已被更新，请重新加载后编辑。')
        if any(s['id'] != site_id and s['name'] == clean['name'] for s in state['sites']):
            raise ValueError('已有同名景区。')
        saved = dict(old or {}, **clean, id=site_id or 'site_' + uuid.uuid4().hex,
                     version=old.get('version', 0) + 1 if old else 1, updated_by=account['username'])
        saved.setdefault('spots', [])
        saved.setdefault('sources', [])
        for key, limit in (('rules', 3000), ('login_title', 100), ('login_subtitle', 200),
                           ('login_tagline', 150), ('sidebar_note', 300), ('footer_text', 200),
                           ('welcome_title', 100), ('welcome_text', 300)):
            if key in fields:
                saved[key] = _text(fields[key], key, limit)
        if 'sources' in fields:
            from urllib.parse import urlparse
            sources = fields['sources']
            if not isinstance(sources, list) or len(sources) > 30:
                raise ValueError('资料来源最多填写30条。')
            saved['sources'] = []
            for source in sources:
                url = _text(source.get('url', ''), '来源链接', 1000)
                if urlparse(url).scheme not in ('http', 'https') or not urlparse(url).netloc:
                    raise ValueError('资料来源需要有效的http或https链接。')
                saved['sources'].append(dict(title=_text(source.get('title', ''), '来源标题', 100), url=url))
        if fields.get('content_managed'):
            saved['content_managed'] = True
        for key in ('cover', 'guide_image', 'guide_size'):
            if key in fields:
                saved[key] = fields[key]
        for key in ('cover', 'guide_image'):
            picture = saved.get(key)
            if picture:
                path = ROOT / 'assets' / picture
                if not path.resolve().is_relative_to((ROOT / 'assets').resolve()) or not path.is_file():
                    raise ValueError('封面和导览图必须使用已上传的本地素材。')
        size = saved.get('guide_size') or []
        if size and (not isinstance(size, list) or len(size) != 2 or
                     any(type(edge) is not int or not 1 <= edge <= 8000 for edge in size)):
            raise ValueError('导览图尺寸无效，请重新上传图片。')
        if 'spots' in fields and (site_id != LEGACY_ID or saved.get('content_managed')):
            previous = editable_site(site_id)['spots'] if old else []
            saved['spots'] = validate_spots(fields['spots'], previous)
            from src.utils import route_store
            with site_scope(saved['id']):
                routes = route_store.list_routes()
            names = {s['name'] for s in saved['spots']}
            if any(stop['spot'] not in names for route in routes for stop in route['stops']):
                raise ValueError('有景点仍被游览路线使用，请先修改相应路线，再删除或更名该景点。')
            size = saved.get('guide_size') or []
            if size and any(s.get('px') and (s['px'][0] > size[0] or s['px'][1] > size[1]) for s in saved['spots']):
                raise ValueError('景点图上坐标超出导览图宽高，请重新标注。')
        if old:
            state['sites'][state['sites'].index(old)] = saved
        else:
            state['sites'].append(saved)
        _write(state)
        return copy.deepcopy(saved)


def activate_site(user, site_id):
    require_developer(user)
    with _lock:
        state = _read()
        if not any(s['id'] == site_id for s in state['sites']):
            raise ValueError('请选择已有景区。')
        if state['active_id'] != site_id:
            state.update(active_id=site_id, epoch=state.get('epoch', 0) + 1)
            _write(state)
    return get_site(site_id)


def active_name():
    return get_site()['name']


def validate_spots(spots, existing=()):
    if not isinstance(spots, list) or len(spots) > 100:
        raise ValueError('每个景区最多录入100个景点。')
    old = {s['name']: s for s in existing}
    old_ids = {s['id']: s for s in existing if s.get('id')}
    result, names, ids = [], set(), set()
    for row in spots:
        name = _text(row.get('name', ''), '景点名称', 60)
        if any(char in name for char in '\'"{}&'):
            raise ValueError('景点名称不能包含引号、花括号或&符号。')
        if not name or name in names:
            raise ValueError('景点名称不能为空或重复。')
        names.add(name)
        previous = old_ids.get(row.get('id')) or old.get(name, {})
        item = dict(previous, name=name, num=len(result) + 1,
                    desc=_text(row.get('desc', ''), '景点介绍', 2000))
        item.setdefault('id', 'spot_' + uuid.uuid4().hex)
        if item['id'] in ids:
            raise ValueError('景点标识重复，请为新景点留空标识。')
        ids.add(item['id'])
        item['facts'] = _text(row.get('facts', item['desc']), '景点讲解资料', 4000)
        if 'images' in row:
            pictures = row['images']
            if not isinstance(pictures, list) or len(pictures) > 30:
                raise ValueError('每个景点最多30张图片。')
            for picture in pictures:
                path = ROOT / 'assets' / picture
                if not isinstance(picture, str) or not path.resolve().is_relative_to((ROOT / 'assets').resolve()) or not path.is_file():
                    raise ValueError('景点图片必须使用已上传的本地素材。')
            item['images'] = list(dict.fromkeys(pictures))
            item['img'] = item['images'][0] if item['images'] else None
        item['aliases'] = [_text(a, '别名', 60) for a in row.get('aliases', []) if a.strip()]
        for key, limits in (('geo', ((-90, 90), (-180, 180))), ('px', ((0, 100000), (0, 100000)))):
            value = row.get(key)
            if value is None:
                item[key] = None
                continue
            if not isinstance(value, (tuple, list)) or len(value) != 2:
                raise ValueError('坐标需要完整填写两个值，或两个都留空。')
            try:
                coords = list(map(float, value))
            except (TypeError, ValueError):
                raise ValueError('坐标需要填写数字。') from None
            if any(not math.isfinite(v) or not low <= v <= high for v, (low, high) in zip(coords, limits)):
                raise ValueError('坐标超出有效范围。')
            item[key] = coords
        item.setdefault('img', None)
        result.append(item)
    return result
