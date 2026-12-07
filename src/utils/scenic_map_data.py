# -*- coding: utf-8 -*-
"""景点资料读取：统一管理的景区优先读取景区管理中心保存的资料。

content_managed 景区只使用 scenic_sites.json 中的景点，不再叠加旧地图或
scenic_content.json。下面保留的解析和覆盖规则仅用于首次保存前的旧资料兼容。

`assets/scenic_map.html` 里的 `ATTRACTIONS` 数组是景点名单的**唯一权威来源**：
叫什么名字、编号、经纬度、导览图上的像素位置、配哪张照片、图册简介（desc）、
数字人的知识行（facts）全在那里。Python 侧一律从它派生，不另立一份。

为什么方向是「html 当源、Python 派生」而不是反过来：
  · 坐标标定是**把 px 写回 html** 的（`CALIB_ENABLED = false` 之后不再动，但流程还在）；
  · 双击直接打开地图页调试，依赖文件里有完整数据；
  · 往 html 注入数据的先例已经有了（`_build_scenic_map_html` 注入
    ATTRACTION_KEYWORDS / ROUTE_DATA / TK）。
反向派生会砸掉这三件事。

**两种形状都要认**（历史上只认第一种，吃过一次静默失败）：
  · 源文件的形状           —— 单引号，name/num/geo/px/img 挤在第一行
  · 「导出全部坐标」的形状  —— JSON.stringify(out, null, 1)，双引号键名、每字段一行
标定流程就是把导出的那整段贴回 ATTRACTIONS 覆盖，所以两种形状随时可能互换。

── 契约在 2026-09-27 改过，别退回旧的 ────────────────────────────────────
原来这里（那时还在 scenic_spots.py 里）返回的是 `{景点名: 图片路径}`，**跳过无图条目**。
那个投影对配图正好用，但 scenic_facts 要是消费它就出事：**没有照片的景点会静默丢掉
facts**。2026-09-23 那天表里正好有 8 条 `img: null`（就是让万佛殿被删的那种状态），
于是数字人会「不知道」8 个景点，而没有任何报错。

所以现在分成两层：
  · `parse_attractions()` / `load_attractions()` —— **完整记录**，含无图条目，按文件顺序；
  · `spot_images()`（在 scenic_spots.py 里）—— **投影**，在它那一层做「取 img + 查文件
    是否存在」的过滤。

`tools/check_scenic_alignment.py` **故意不用本模块** —— 它是独立裁判，复用被测代码的
解析器就查不出解析器自己的错。那份实现在它文件里另有一份。

── 2026-09-29 又加了一层，别把两个名单混用 ──────────────────────────────
  · `load_attractions()` —— **导览图上的**景点（html 权威），语义自始至终没变；
  · `load_added_spots()` —— **后台新增的**景点，住在 data/scenic_content.json 里、
    带 `added: true` 标记，**不在导览图上**（没有 geo/px，所以不能进地图）；
  · `load_all_spots()` —— 两者的拼接，给「后台下拉框 / 事实卡 / 配图」这三处用。
为什么必须分开：`app_sadtalker._build_scenic_map_html` 是拿 `load_attractions()` 的整个
JSON 重写页面里 `ATTRACTIONS` 的，并进去就等于把无坐标的记录塞进导览图。

本模块**不得**在模块级 import `recommendation`（那会拉起一条迟早成环的链，
`scenic_spots._alias_table` 是故意把 import 延进函数里的），也不要 import 本项目的
其它 utils —— 它是被依赖的底层。
"""

import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))            # src/utils → 项目根
MAP_HTML = os.path.join(ROOT, 'assets', 'scenic_map.html')
ASSETS_DIR = os.path.join(ROOT, 'assets')

# ATTRACTIONS 数组的主体。内层还有 geo/px 这种小数组，但它们的收尾是 `],`
# 而不是 `];`，所以非贪婪匹配到第一个 `];` 就是数组末尾，不会提前截断。
_ARRAY_RE = re.compile(r'ATTRACTIONS\s*=\s*\[(.*?)\]\s*;', re.S)

# 条目按 { } 切。ATTRACTIONS 的条目里没有嵌套的对象，所以 [^{}]* 够用。
#
# ⚠️ 花括号在 JS 里**完全合法**，写进 desc / facts 里地图照常渲染、图钉照常显示，
# 但这里的 [^{}]* 过不去：匹配会从内层那个 { 才开始配对，结果**整条条目消失**
# （不是被切成两半 —— 实测如此，比预想的更糟）。表现是「数字人不知道某个景点」，
# 没有任何报错。scenic_map.html 里那条「格式红线」注释写着这条禁令，
# check_scenic_alignment 的 §13.2 盯着。
_ENTRY_RE = re.compile(r'\{([^{}]*)\}', re.S)

# 键名（两侧引号可有可无：源文件没有、导出格式有）。值另扫，见 _field_spans。
_KEY_RE = re.compile(r'["\']?([A-Za-z_]\w*)["\']?\s*:')

_cache = None


def _in_string(text, pos):
    """pos 是否落在字符串字面量里（数它前面未配对的引号）。

    必要的一步：desc / facts 是自由散文，里面完全可能出现 "img: ..." 这种字样，
    不跳过字符串就会把散文里的字当成字段名，取到一个假值。
    （与 tools/_shots/apply_calib_export.py 的 _in_string 同一套扫描思路。
    那边要的是**偏移**（原地替换 geo/px），本模块要的是**记录** —— 不合并，
    合出来会是个谁都不好用的东西。）
    """
    q = None
    i = 0
    while i < pos:
        c = text[i]
        if q:
            if c == '\\':
                i += 2
                continue
            if c == q:
                q = None
        elif c in '\'"':
            q = c
        i += 1
    return q is not None


def _value_end(text, start):
    """值从 start 开始，返回结束位置（不吃后面的逗号 / 空白）。

    引号和方括号都要配对：`[25.99, 119.2]` 里的逗号不是字段分隔符。
    """
    depth, i, n = 0, start, len(text)
    while i < n:
        c = text[i]
        if c in '\'"':
            q = c
            i += 1
            while i < n and text[i] != q:
                i += 2 if text[i] == '\\' else 1
            i += 1
            continue
        if c in '[{':
            depth += 1
        elif c in ']}':
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and c == ',':
            break
        i += 1
    return i


def _field_spans(entry):
    """条目源码 → [(键, 值文本)]，保持**文件里的顺序**。

    ⚠️ 顺序要紧：**先试键名，匹配不上才当字符串跳**。反过来的话，导出形状里
    `"name"` 的**那个前引号**会被当成字符串字面量的开头、整段键名跳过去，
    于是导出形状解析出**零个字段**（源文件的形状因为键名不带引号，反而没事 ——
    所以这个错只在「贴回导出坐标」之后才发作）。2026-09-27 抽出本模块时就是这么
    写错的，被两种形状的对拍测出来。值与键名共用引号，靠位置区分，不能靠字符。
    """
    out = []
    i, n = 0, len(entry)
    while i < n:
        m = _KEY_RE.match(entry, i)
        if not m:
            if entry[i] in '\'"':
                # 落在值里（正常情况下走不到：值由 _value_end 整段吃掉）——
                # 保险起见跳过整段字符串，免得把里面的字当成字段名。
                q = entry[i]
                i += 1
                while i < n and entry[i] != q:
                    i += 2 if entry[i] == '\\' else 1
                i += 1
                continue
            i += 1
            continue
        s = m.end()
        while s < n and entry[s] in ' \t':
            s += 1
        e = _value_end(entry, s)
        out.append((m.group(1), entry[s:e].strip()))
        i = e + 1
    return out


def decode(text):
    """值文本 → Python 值。

    `'abc'` / `"abc"` → str（去引号、还原 \\' \\" \\\\）
    `[1, 2]`         → [int/float, ...]
    `null`/`None`    → None
    `123`            → int
    认不出来的一律**原样返回字符串** —— 宁可让上层拿到一个怪字符串，也不要抛异常：
    这个模块被 scenic_facts 在模块级调用，而 check_scenic_alignment 会 import 它，
    抛了就是检查工具自己先崩，连 FAIL 都报不出来。
    """
    t = (text or '').strip()
    if not t or t in ('null', 'None', 'undefined'):
        return None
    if t[0] in '\'"' and t[-1:] == t[0] and len(t) >= 2:
        body = t[1:-1]
        return re.sub(r'\\(.)', r'\1', body)
    if t.startswith('[') and t.endswith(']'):
        vals = []
        for tok in t[1:-1].split(','):
            tok = tok.strip()
            if not tok:
                continue
            try:
                vals.append(int(tok))
            except ValueError:
                try:
                    vals.append(float(tok))
                except ValueError:
                    vals.append(decode(tok))
        return vals
    try:
        return int(t)
    except ValueError:
        pass
    try:
        return float(t)
    except ValueError:
        pass
    return t


def parse_attractions(src):
    """ATTRACTIONS 源码 → [记录]，按文件顺序，**含无图条目**。

    每条记录 = 它自己有的键（name/num/geo/px/img/desc/facts…）的**解码后**的值，
    外加 `raw` —— 该条目原样的 {键: 值文本}。`raw` 是为将来留的：本模块不认识的新
    字段不会被丢掉，调用方想读也读得到。（2026-09-27 之前这里不认识 facts，
    于是它整批消失而无人察觉 —— 加 `raw` 就是为了不再有第二次。）
    """
    src = src or ''
    m_array = _ARRAY_RE.search(src)
    body = m_array.group(1) if m_array else src

    out = []
    for entry in _ENTRY_RE.findall(body):
        pairs = _field_spans(entry)
        raw = {}
        for key, text in pairs:
            # 同一条目里同名键只取第一次 —— 与游标式扫描一致，也让散文里的
            # 假字段名顶不掉真的。
            raw.setdefault(key, text)
        if not raw.get('name'):
            # 没有名字的 { } 块（CSS 规则、别的 JS 对象）—— 不是景点，落空即可。
            continue
        rec = {k: decode(v) for k, v in raw.items()}
        rec['name'] = decode(raw['name']) or ''
        rec['raw'] = raw
        out.append(rec)
    return out


def load_attractions():
    """读文件 + 进程内缓存。读失败返回 **[]**，不抛。

    与 spot_images() 既有的「只降级、不抛」一致：这条链上游挂着一个会在模块级
    import 本模块的事实卡，抛异常会让 app 连登录页都起不来、也让检查工具自己先崩。
    降级会被 check_scenic_alignment 的 §13.2 抓成 FAIL，不会静默。
    """
    from src.utils.scenic_sites import is_legacy, get_site
    site = get_site()
    if site.get('content_managed'):
        return [dict(s) for s in site.get('spots', [])]
    global _cache
    legacy = is_legacy()
    if legacy and _cache is None:
        try:
            with open(MAP_HTML, encoding='utf-8-sig') as f:
                _cache = parse_attractions(f.read())
        except Exception as e:
            print(f'[景点数据] 读取 {MAP_HTML} 失败（{type(e).__name__}: {e}），景点名单为空')
            _cache = []
    # Read the small editor override on demand so other workers see published changes.
    from src.utils.scenic_admin import read_content
    edits = read_content()
    records = _cache if legacy else get_site().get('spots', [])
    return [dict(rec, **{k: v for k, v in edits.get(rec['name'], {}).items()
                         if k in ('desc', 'facts', 'img', 'images', 'geo', 'px')}) for rec in records]


def attraction_names():
    """**地图上的**全部景点名，按文件顺序。

    ⚠️ 它**不等于** `[r['name'] for r in load_all_spots()]` —— 后台新增的景点不在这个
    名单里，这是**有意的**：热力图（scenic_admin.heat_report）就是拿它当行标签的，
    而新增景点不该出现在热度报表里（无数据、会多出一整行零）。要不含地图 vs 含新增，
    看下面两个函数的 docstring。
    """
    return [r['name'] for r in load_attractions()]


def load_added_spots():
    """**后台新增的**景点：不在导览图上，但数字人认识、聊天能配图。

    2026-09-29 新增。它们住在 `data/scenic_content.json` 里，靠记录上的 `added: true`
    标记认出来 —— 标记是**刻意的白名单**：只按「名字不在地图里」判断的话，save_spot
    的一个错别字就会凭空造出一个不在图上的景点，页面上看不出任何异常。

    ⚠️ **绝不能把它们并进 `load_attractions()`。** `app_sadtalker._build_scenic_map_html`
    是拿 `load_attractions()` 的整个 JSON 去重写导览图页面里的 `ATTRACTIONS` 数组的，
    一旦并进去，这些没有 geo/px 的记录就会带着 undefined 的坐标进页面 —— 图钉、图册、
    列表、推演全乱。要「全部景点」的地方显式调 `load_all_spots()`。

    没有 `raw` 字段（`parse_attractions` 那个「条目原文」）：这些记录不是从文件里解析出来的，
    没有原始文本片段。唯一的消费者（`_build_scenic_map_html`）只是把它过滤掉，缺了不影响。
    """
    from src.utils.scenic_sites import managed_content
    if managed_content():
        return []
    from src.utils.scenic_admin import read_content
    try:
        edits = read_content()
    except Exception as e:
        # 与 load_attractions 同一条约定：只降级、不抛（上游挂着模块级 import 的事实卡）。
        print(f'[景点数据] 读取后台新增景点失败（{type(e).__name__}: {e}），本次当作没有新增景点')
        return []
    if not isinstance(edits, dict):
        return []
    out = []
    for name, rec in edits.items():
        if not isinstance(rec, dict) or not rec.get('added'):
            continue
        images = [p for p in (rec.get('images') or []) if p]
        if not images and rec.get('img'):
            images = [rec['img']]
        out.append(dict(name=name,
                        desc=rec.get('desc') or '',
                        # 与 save_spot 一致：facts 缺失时退回 desc（那两处写的本来就是同一段字）
                        facts=rec.get('facts') or rec.get('desc') or '',
                        img=images[0] if images else None,
                        images=images,
                        added=True,
                        created_at=rec.get('created_at'),
                        created_by=rec.get('created_by')))
    return out


def load_all_spots():
    """地图上的 + 后台新增的，**地图的在前**，各组内保持自己的顺序。"""
    return load_attractions() + load_added_spots()
