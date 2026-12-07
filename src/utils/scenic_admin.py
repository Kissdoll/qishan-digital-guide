"""Editable scenic content and explicitly synthetic visitor heat records."""
import json
import os
import threading
import uuid
from datetime import date, datetime
from pathlib import Path
from PIL import Image, ImageOps
from src.utils.scenic_sites import scoped_path

ROOT = Path(__file__).resolve().parents[2]
CONTENT_FILE = ROOT / 'data/scenic_content.json'
HEAT_FILE = ROOT / 'data/spot_visits.json'
# 后台新增景点的名称长度上限。事实卡那一行是「另：{名称} —— {介绍}」，名称越长卡片越胖，
# 而卡片有硬上限（见 scenic_facts 与 check_scenic_alignment 的 §13.2）。现有的最长景点名
# 是「五观堂·万缘斋」（7 字），12 字有富余。
NAME_MAX = 12
# 新增景点的介绍长度带，与 scenic_facts 里 facts 的 20~160 同一档 —— 这段文字同时就是
# 数字人的知识行，短了没信息、长了稀释指令遵循度，而且直接顶事实卡的总长上限。
DESC_MIN, DESC_MAX = 20, 160
# 新名字里不许出现的字符：引号/花括号是给「将来万一有人把它导出进 html 的 JS 数组」
# 留的余地（那里的格式红线禁这些），尖括号是禁 HTML。
NAME_BAD = set('\'"{}<>')
_lock = threading.RLock()

# 图片入库的流水线参数：解码重编码（不留原始文件名与内嵌元数据）、最长边 1800、JPEG q92。
MAX_IMAGE_BYTES = 15 * 1024 * 1024
IMAGE_EDGE = 1800
IMAGE_QUALITY = 92


def _write_content(data):
    file = scoped_path(CONTENT_FILE)
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, file)


def _store_image(image_path):
    """一张上传图 → 落进 assets/spots/managed/ 后的相对路径（相对 assets/）。

    save_spot（现有景点）与 add_spot（新增景点）共用这一份 —— 校验与重编码只有一处，
    抄第二份迟早两条路的安全口径走样。
    """
    if Path(image_path).stat().st_size > MAX_IMAGE_BYTES:
        raise ValueError('图片不能超过 15 MB。')
    with Image.open(image_path) as source:
        source.load()
        img = ImageOps.exif_transpose(source).convert('RGB')
        img.thumbnail((IMAGE_EDGE, IMAGE_EDGE))
        target = ROOT / 'assets/spots/managed' / (uuid.uuid4().hex + '.jpg')
        target.parent.mkdir(parents=True, exist_ok=True)
        img.save(target, 'JPEG', quality=IMAGE_QUALITY)
    return target.relative_to(ROOT / 'assets').as_posix()


def _all_names():
    from src.utils.scenic_map_data import load_all_spots
    return [r['name'] for r in load_all_spots()]


def read_content():
    file = scoped_path(CONTENT_FILE)
    if not file.exists():
        return {}
    with file.open(encoding='utf-8') as f:
        return json.load(f)


def require_admin(user):
    """景点资料的写入口卫。能进「后台管理」的角色都放行。

    ⚠️ 判据是 user_auth.ROLES 那张表，这里**不写死 'admin'** ——
       2026-10-13 起「产品开发人员」也能看到后台管理，写死 'admin' 会让他
       点得进板块、却一保存就报权限错误，页面上还看不出是权限配置的问题。
    """
    from src.utils.user_auth import list_users, can_open, login_device
    if login_device((user or {}).get('client_device')) == 'mobile':
        raise PermissionError('手机端不支持访问后台页面，请使用电脑访问。')
    from src.utils.scenic_sites import active_id
    if (user or {}).get('service_scenic_id') and user['service_scenic_id'] != active_id():
        raise PermissionError('服务景区已切换，请刷新页面后重新登录。')
    name = (user or {}).get('username')
    if not name or not any(u['username'] == name and can_open(u.get('role'), 'console')
                           and u.get('status', 'active') == 'active' for u in list_users()):
        raise PermissionError('需要具备后台管理权限的账号登录后才能操作景点资料。')


def save_spot(user, name, description, image_path=None, *, image_paths=None):
    require_admin(user)
    # 名单用 load_all_spots()：后台新增的景点也要能在这里继续编辑、继续加图。
    if name not in _all_names():
        raise ValueError('请选择已有景点，景点名称和坐标不可在此修改。')
    description = (description or '').strip()
    if not 5 <= len(description) <= 500:
        raise ValueError('景点介绍需要 5—500 个字。')
    if '<' in description or '>' in description:
        raise ValueError('请输入纯文字介绍，不使用 HTML 标签。')
    paths = image_paths if image_paths is not None else ([image_path] if image_path else [])
    image_rels = [_store_image(path) for path in paths]
    from src.utils import scenic_sites as sites
    if sites.managed_content():
        with sites._lock:
            site = sites.editable_site()
            for record in site['spots']:
                if record['name'] == name:
                    if not record.get('facts') or record.get('facts') == record.get('desc'):
                        record['facts'] = description
                    record['desc'] = description
                    if image_rels:
                        record['images'] = list(record.get('images', [])) + image_rels
                    break
            sites.save_spots(user, site['spots'], site['version'])
        return '已保存到景区管理中心，地图、讲解与后台均使用更新后的资料。'
    with _lock:
        data = read_content()
        record = dict(data.get(name, {}))
        record.update(desc=description, facts=description,
                      updated_at=datetime.now().isoformat(timespec='seconds'),
                      updated_by=user['username'])
        if image_rels:
            images = spot_images(name)
            images.extend(image_rels)
            record.update(images=images, img=images[0])
        data[name] = record
        _write_content(data)
    return '已保存。地图重新打开后显示新内容，后续问答立即使用新介绍。'


def add_spot(user, name, description, image_paths=None):
    """新增一个**不在导览图上**的景点：命名 + 若干张图 + 一段介绍。

    2026-09-29 新增。它进不了地图（没有 geo/px，也不可能让管理员手工标定坐标），
    所以走的是「后台新增」这一层：数字人认识它（事实卡「另：」那一档）、聊天里能配上
    它的图、后台能继续编辑/删图/删除。地图页一个像素都不动。
    """
    require_admin(user)
    name = (name or '').strip().replace('\n', '').replace('\r', '')
    if not 2 <= len(name) <= NAME_MAX:
        raise ValueError(f'景点名称需要 2—{NAME_MAX} 个字。')
    if NAME_BAD & set(name):
        raise ValueError('景点名称里不能有引号、花括号或尖括号。')
    existing = _all_names()
    if name in existing:
        raise ValueError(f'已经有叫「{name}」的景点了，换一个名字。')
    _reject_shadowing(name, existing)

    description = ' '.join((description or '').split())
    if not DESC_MIN <= len(description) <= DESC_MAX:
        raise ValueError(f'景点介绍需要 {DESC_MIN}—{DESC_MAX} 个字（这段文字同时是数字人的知识行）。')
    if '<' in description or '>' in description:
        raise ValueError('请输入纯文字介绍，不使用 HTML 标签。')

    stored = [_store_image(p) for p in (image_paths or []) if p]
    from src.utils import scenic_sites as sites
    if sites.managed_content():
        with sites._lock:
            site = sites.editable_site()
            site['spots'].append(dict(name=name, desc=description, facts=description, images=stored,
                                      aliases=[], geo=None, px=None))
            sites.save_spots(user, site['spots'], site['version'])
        return f'已新增「{name}」，可在景区管理中心继续编辑和标注点位。'
    now = datetime.now().isoformat(timespec='seconds')
    with _lock:
        data = read_content()
        if name in data and not data[name].get('added'):
            # 极小概率的同名并发：宁可直接报错，也不要覆盖掉一条地图景点的编辑记录。
            raise ValueError(f'「{name}」已存在，请刷新后重试。')
        data[name] = dict(added=True, desc=description, facts=description,
                          images=stored, img=stored[0] if stored else None,
                          created_at=now, created_by=user['username'],
                          updated_at=now, updated_by=user['username'])
        _write_content(data)
    tip = f'已新增「{name}」，共 {len(stored)} 张图片。' if stored else \
          f'已新增「{name}」，但目前没有图片 —— 游客在对话里提到它时配不出图。'
    return tip + ' 后台与后续问答立即生效；导览图上不会出现它（它没有坐标，这是设计如此）。'


def _reject_shadowing(name, existing):
    """新名字不能「罩住」已有景点名或它的别名。

    scenic_spots._alias_table 里有一条 `any(n != label and kw in n)`：只要某个关键词落在
    **别的**景点名里面，那条别名就被整条剔掉。于是新增一个叫「素食餐厅东厅」的景点，
    游客再打「素斋」就配不出图了 —— 页面上没有任何报错，只看得出「配图变少了」。
    这条校验就是为了让这种事故在保存那一刻被挡住，而不是三天后靠肉眼发现。
    """
    from src.utils.recommendation import current_attraction_keywords
    for old in existing:
        if old in name:
            raise ValueError(f'名称里含有已有的景点「{old}」，会让它的配图别名失效，换个名字。')
        if name in old:
            # 反方向：新增一个叫「五观堂」的景点，会让游客打「五观堂」时**优先**命中它，
            # 而不是原来的「五观堂·万缘斋」（scenic_spots._ranked 的第 1 级按完整景点名
            # 匹配，位置更早、名字更短的那个反而赢）。同属「配图悄悄配错地方」。
            raise ValueError(f'名称「{name}」是已有景点「{old}」的一部分，会把它顶掉，换个名字。')
    for label, keywords in current_attraction_keywords().items():
        for kw in keywords:
            if len(kw) >= 2 and kw in name:
                raise ValueError(f'名称里含有「{label}」的别名「{kw}」，'
                                 f'会让游客打这个词时配不出图，换个名字。')


def delete_added_spot(user, name):
    """删掉一个**后台新增的**景点。地图自带的景点拒绝删除。

    图片文件**留在盘上**（只断开关联）—— 与 delete_spot_image 的「保留素材以便恢复」
    同一条约定。哪些文件成了孤儿，用 print 报出来，别让它变成一笔无声的账。
    """
    require_admin(user)
    from src.utils import scenic_sites as sites
    if sites.managed_content():
        with sites._lock:
            site = sites.editable_site()
            if name not in {s['name'] for s in site['spots']}:
                raise ValueError('请选择已有景点。')
            sites.save_spots(user, [s for s in site['spots'] if s['name'] != name], site['version'])
        return f'已删除「{name}」，相关图片文件保留。'
    with _lock:
        data = read_content()
        record = data.get(name)
        if not (record or {}).get('added'):
            # ⚠️ 这里**不能**只判 `record is None` 就报「找不到」：地图自带的景点大多
            # 根本没在 content 文件里留记录（只有被后台编辑过才会留下那份覆盖记录），
            # 于是「选中山门点删除」会得到一句「找不到这个景点，请刷新后重试」——
            # 管理员只会以为自己点错了，而不是「这个不能删」。
            if name in _all_names():
                raise ValueError('这是导览图上的景点，不能在这里删除（它的名称与坐标由地图文件决定）。')
            raise ValueError('找不到这个景点，请刷新后重试。')
        orphan = [ROOT / 'assets' / p for p in (record.get('images') or []) if p]
        del data[name]
        _write_content(data)
    if orphan:
        print(f'[景点] 已删除后台新增景点「{name}」，{len(orphan)} 张图片保留在磁盘上未删：'
              + '、'.join(str(p) for p in orphan))
    return f'已删除「{name}」。地图本来就没有它，数字人和后台即刻不再提供这个景点。'


def spot_images(name):
    # load_all_spots()：地图上的 + 后台新增的。用 load_attractions() 的话，新增景点的
    # 编辑框会永远显示「暂无图片」，而图片其实好好地躺在 assets/spots/managed 里。
    from src.utils.scenic_map_data import load_all_spots
    for spot in load_all_spots():
        if spot['name'] == name:
            return list(spot['images']) if 'images' in spot else ([spot['img']] if spot.get('img') else [])
    return []


def image_view(name, index=0):
    images = spot_images(name)
    if not images:
        return None, 0, '暂无图片，请新增图片。'
    index = int(index or 0) % len(images)
    return str(ROOT / 'assets' / images[index]), index, f'第 {index + 1} / {len(images)} 张'


def delete_spot_image(user, name, index):
    require_admin(user)
    from src.utils import scenic_sites as sites
    if sites.managed_content():
        with sites._lock:
            site = sites.editable_site()
            record = next((s for s in site['spots'] if s['name'] == name), None)
            if record is None:
                raise ValueError('请选择已有景点。')
            pictures = list(record.get('images', []))
            if pictures:
                pictures.pop(max(0, min(int(index or 0), len(pictures) - 1)))
            record['images'] = pictures
            sites.save_spots(user, site['spots'], site['version'])
        return image_view(name, index)
    with _lock:
        images = spot_images(name)
        if not images:
            raise ValueError('当前景点没有可删除的图片。')
        removed = images.pop(int(index or 0) % len(images))
        data = read_content()
        record = dict(data.get(name, {}))
        # Remove the published association; preserve the asset for recovery.
        record.setdefault('removed_images', []).append(removed)
        record.update(images=images, img=images[0] if images else None,
                      updated_by=user['username'], updated_at=datetime.now().isoformat(timespec='seconds'))
        data[name] = record
        _write_content(data)
    return image_view(name, index)


def load_spot(name):
    from src.utils.scenic_map_data import load_all_spots
    for spot in load_all_spots():
        if spot['name'] == name:
            path = ROOT / 'assets' / spot['img'] if spot.get('img') else None
            return (str(path) if path and path.exists() else None, spot.get('desc', ''))
    return None, ''


def heat_dates():
    from src.utils.time_dimension import iso_day
    if not scoped_path(HEAT_FILE).exists():
        return []
    data = json.loads(scoped_path(HEAT_FILE).read_text(encoding='utf-8'))
    return sorted({value for row in data if (value := iso_day(row.get('date')))}, reverse=True)


def heat_report(start, end=None):
    import matplotlib.pyplot as plt
    import numpy as np
    from src.utils.scenic_map_data import attraction_names
    rows = json.loads(scoped_path(HEAT_FILE).read_text(encoding='utf-8')) if scoped_path(HEAT_FILE).exists() else []
    # 时间维度只提供经过校验的起止日期，包含首尾；后续绘图与聚合保持原样。
    from src.utils.time_dimension import filter_dates, iso_day
    first, last = iso_day(start), iso_day(end)
    # 保留单日服务调用兼容性；界面只提交完整区间。
    if end is None:
        last = first
    rows = filter_dates(rows, first, last)
    day = first if first == last else f'{first} 至 {last}'
    names, hours = attraction_names(), list(range(7, 20))
    if not names:
        fig, ax = plt.subplots(figsize=(13, 6.5))
        ax.text(.5, .5, 'No scenic spots configured', ha='center', va='center')
        ax.set_axis_off()
        plt.close(fig)
        return fig, []
    matrix = np.zeros((len(names), len(hours)), dtype=int)
    for r in rows:
        if r['spot'] in names and r['hour'] in hours:
            matrix[names.index(r['spot']), hours.index(r['hour'])] += r['visits']
    with plt.rc_context({'font.sans-serif': ['Microsoft YaHei', 'SimHei'], 'axes.unicode_minus': False}):
        fig, ax = plt.subplots(figsize=(13, 6.5))
        im = ax.imshow(matrix, aspect='auto', cmap='Purples')
        ax.set_yticks(range(len(names)), names)
        ax.set_xticks(range(len(hours)), [f'{h}:00' for h in hours])
        ax.set_title(f'{day or "暂无数据"} 景点到访热度（合成演示数据，非实际客流）', pad=15)
        fig.colorbar(im, ax=ax, label='模拟到访次数 / 小时')
        # Gradio serializes after rc_context exits, so retain the CJK family
        # on each text artist instead of relying on temporary rcParams.
        from matplotlib.text import Text
        for artist in fig.findobj(Text):
            artist.set_fontfamily(['Microsoft YaHei', 'SimHei'])
        fig.tight_layout()
        plt.close(fig)
    table = [[name, int(matrix[i].sum()), f'{hours[int(matrix[i].argmax())]}:00']
             for i, name in enumerate(names)]
    return fig, table
