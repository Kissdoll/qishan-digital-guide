"""景点名 ↔ 本地图片：给「数字人回复自动配图」用。

映射表**不在本文件里手写**：ATTRACTIONS（加上后台新增的景点，见 load_all_spots）是
「景点叫什么、照片是哪张」的唯一权威来源
（见 scenic_map_data 的 docstring），再抄一份进来，两边迟早对不上 —— 而对不上的表现是
「地图上有图、聊天里没有图」，**没有任何报错**，只能靠人肉眼发现。

解析在 `scenic_map_data`（全项目唯一一份，两种形状都认）。本模块只做**投影**：
从完整记录里取 img、再查文件是否真的存在 —— 这个过滤只对配图有意义，
不该拖累事实卡（它要的是没有照片的那些景点的文字）。
"""

import os
import re

from src.utils.scenic_map_data import ASSETS_DIR, load_all_spots

# 每轮回复最多配几张图。
#
# 2026-09-25 由 1 改成 2：原来写死 1 张的理由是「配图是辅助说明，不是图集，
# 一屏里塞三张景点照会把对话本身顶跑」—— 那条理由仍然成立，只是 2 张
# 正好并排占一行（显示层一条缩略图条总高约 112px，见 _illustration_html），
# 一句话里讲到两处殿堂时不用二选一。再多就换行、又开始顶对话。
MAX_SPOT_IMAGES = 2

# 去重窗口：最近 N 条**带配图的回复**内不重复配同一个景点。
#
# 注意单位是「带配图的回复条数」，不是「消息条数」，也不是「对话轮数」——
# 历史上这里踩过一次：常量叫 ILLUSTRATE_RECENT_TURNS、实现切的是 history[-4:]
# （4 条消息），而每轮会往 history 追加 2~3 条（user + assistant，命中个性化
# 时还有一条「🎯 为您推荐」气泡），于是「最近 4 轮」实际只覆盖约 1.5 轮，
# 同一个景点隔两轮就被重新推一遍。见 recent_illustrated_spots()。
ILLUSTRATE_RECENT_SPOTS = 2

# 游客**明确索图**的话术。命中时做两件事：
#   1. 「游客提到的景点」优先于「回复里提到的景点」（spot_search_order）
#   2. 绕过去重（should_skip_spot）—— 游客连问两轮要同一张图，第二轮被
#      静默跳过是这条链路最像 bug 的行为，只有清空对话才能把图要回来
#
# 代价说明：`什么样` 这类词会有误判（游客只是随口问，并没有要图），
# 后果仅是「优先配游客说的那处」+「允许重复配一次」。比原来那种
# 「什么都配不出来、也不说为什么」轻得多，所以按这个口径收。
EXPLICIT_PIC_RE = re.compile(r'照片|图片|相片|长什么样|什么样子|什么样')

_cache = None


def _parse_map(records):
    """完整记录 → {景点名: 绝对路径}。无图的、图不存在的，在**这一层**过滤掉。

    这是本模块唯一做投影的地方 —— 事实卡走的是 load_attractions()，
    不经过这里，所以「没有照片的景点」不会连带丢掉它的文字。
    """
    pairs = {}
    for rec in records:
        name, rel = rec.get('name'), rec.get('img')
        if not name or not rel:
            # 没有 img（源文件里写作 img: null）—— 跳过，地图弹窗同样走占位
            # 样式，不是错误。2026-09-23 起 15 个景点都有图，走到这一支
            # 通常意味着地图被改坏了。
            continue
        path = os.path.join(ASSETS_DIR, rel.replace('/', os.sep))
        if not os.path.isfile(path):
            print(f'[配图] 地图里的「{name}」指向 {rel}，文件不存在，已跳过')
            continue
        pairs[name] = path
    return pairs


def spot_images():
    """Project the current administrator-maintained records, including image changes.

    `load_all_spots()`（地图上的 + 后台新增的，2026-09-29）：新增景点带图就自动进这张表，
    游客提到它的**全名**时配得出图。已知限制：第 2 级的别名表只认
    recommendation.ATTRACTION_KEYWORDS，新增景点不在那张表里，所以打简称配不出
    —— 不扩表是刻意的（那会牵动 check_scenic_alignment 的「两表与地图同序」两条断言）。
    """
    return _parse_map(load_all_spots())


def image_for(name):
    """景点名 → 绝对路径，没有则 None。"""
    return spot_images().get(name)


def _alias_table():
    """别名 → 景点名，取自 recommendation.ATTRACTION_KEYWORDS。

    两道过滤，都是为了让别名**只补位、不抢戏**：
      1. 只保留真的有图的景点（img: null 的景点，其别名也配不出图）；
      2. 剔掉本身就是**别的**景点名子串的别名。举上一座景区的实例：别名「弥勒」
         是景点「百子戏弥勒」的子串，留着会让「百子戏弥勒的铜雕」被错配成
         另一处「天下第一掌」的照片。（该例已随换景区失效，规则本身仍然需要 ——
         见下方 2026-09-18 那段。）
    第 2 级匹配只在第 1 级（完整景点名）完全没命中时才会走到，所以这里的别名
    不会覆盖精确匹配的结果。
    """
    from src.utils.recommendation import current_attraction_keywords

    have = spot_images()
    all_names = list(have.keys())
    out = {}
    for label, keywords in current_attraction_keywords().items():
        if label not in have:
            continue
        for kw in keywords:
            # 与 recommendation.MIN_KEYWORD_LEN 同一条约束：单字词必然误配
            if len(kw) < 2:
                continue
            # 只在别名会「抢到**别的**景点头上」时才剔除，即 `kw` 落在某个**不是
            # 自己**的景点名里面。`n != label` 这个条件是 2026-09-18 换景区时修正的，
            # 原来写的是 `kw != label`（即只要有任何一个景点名包含它就剔）。
            #
            # 为什么必须改：万佛寺的景点名带间隔号或长后缀 ——「放生池·观音岛」
            # 「五观堂·万缘斋」「入不二门牌坊」。游客嘴里说的是「放生池」「五观堂」
            # 「入不二门」，这些简称**必然**是自己那个长名字的子串。按旧条件会被
            # 全部剔除，于是第 2 级匹配对它们完全失效，游客只打简称就配不出图。
            # 而「别名包含在自己键名里」根本无害：它只会把游客引回正确的那个景点。
            #
            # 旧条件真正要防的场景是「弥勒 ⊂ 百子戏弥勒」那种跨景点抢戏 —— 那由
            # `n != label` 精确覆盖，被削弱的只是误伤。
            if any(n != label and kw in n for n in all_names):
                continue
            out.setdefault(kw, label)
    return out


def find_spots(text, limit=MAX_SPOT_IMAGES):
    """从一段文本里挑景点，返回景点名列表（最多 limit 个，按出现位置排序）。

    两级匹配，先精确后模糊：
      1. 地图里的完整景点名（15 个）
      2. 只有第 1 级没命中，才退到 ATTRACTION_KEYWORDS 的别名（'素斋' → 五观堂·万缘斋）

    两级都按**出现位置最早**取，位置相同取名字更长的那个。不能按字典顺序取：
    句子里同时出现「五观堂」和「五观堂·万缘斋」时，谁先被遍历到纯属字典插入
    顺序的巧合，结果是配图随机地漂。

    2026-09-25：limit 以前是**死参数** —— 函数体里一次都没引用过，`earliest()`
    只返回一个 label，所以 find_spots(text, limit=99) 依然最多返回 1 个。
    现在改成真正排序后截断。**limit=1 的结果与旧实现逐字一致**（排序键里
    保留了 label 作为最后一级比较，与旧 `min()` 的元组比较同一套语义），
    工具里的老断言因此不用改。
    """
    text = text or ''
    if not text:
        return []
    have = spot_images()
    if not have:
        return []

    level1 = _ranked(text, [(name, name) for name in have])
    if level1:
        return level1[:limit]
    return _ranked(text, list(_alias_table().items()))[:limit]


def _ranked(text, candidates):
    """候选 [(关键词, 景点名)] → 命中的景点名列表，按出现位置排序。

    排序键 (位置, -词长, 景点名)：
      · 位置最早的在前；
      · 同一位置取更长的词（「五观堂·万缘斋」胜「五观堂」）；
      · 再同则比景点名 —— 这一级纯粹是为了与改造前的 `min()` 元组比较
        保持逐字一致，不是为了「更合理」。
    同一个景点被多个别名命中时只记它最早、最长的那一次。
    """
    best = {}
    for kw, label in candidates:
        pos = text.find(kw)
        if pos < 0:
            continue
        key = (pos, -len(kw), label)
        if label not in best or key < best[label]:
            best[label] = key
    return [label for label, _ in sorted(best.items(), key=lambda kv: kv[1])]


def recent_illustrated_spots(history, recent_spots=ILLUSTRATE_RECENT_SPOTS):
    """最近 N 条**带配图的回复**里配过的景点名，新的在前。

    只数 `role=='assistant' and 'spot' in msg` 的条目：`spot` 只在真的挂上
    图片时才写（见 app_sadtalker.chat_handler 的配图段），所以「🎯 为您推荐」
    那种气泡、以及没配图的普通回答都不占窗口 —— 这正是旧实现
    （切 history 的最后 4 条**消息**）说一套做一套的地方。
    """
    out = []
    for msg in reversed(list(history or [])):
        if msg.get('role') != 'assistant' or not msg.get('spot'):
            continue
        out.append(msg['spot'])
        if len(out) >= recent_spots:
            break
    return out


def should_skip_spot(name, history, user_text='', recent_spots=ILLUSTRATE_RECENT_SPOTS):
    """这个景点该不该跳过配图。

    最近配过就跳过 —— 除非游客这次**明确索图**（「再给我看看大雄宝殿的照片」）。
    """
    if not name:
        return True
    if user_text and EXPLICIT_PIC_RE.search(user_text):
        return False
    return name in recent_illustrated_spots(history, recent_spots)


def spot_search_order(reply_text, user_text, limit=MAX_SPOT_IMAGES):
    """配图取哪些景点：回复优先，游客索图时游客优先。

    历史上这里是一句 `find_spots(reply_text) or find_spots(user_text)` ——
    **`or` 短路**：只要回复里命中了任何一个景点，游客那句话就再也不看。
    典型翻车：游客问「石松古寺怎么走」，回答按动线讲「从山门进来，经天王殿…
    最后到石松古寺」，配的是**山门**的照片，游客问的那处反而没有图。

    现在：回复命中的不够 limit 个时，用游客句里没被回复提到的景点补位。
    """
    user_spots = find_spots(user_text, limit=limit)
    if user_spots and EXPLICIT_PIC_RE.search(user_text or ''):
        return user_spots
    reply_spots = find_spots(reply_text, limit=limit)
    if not reply_spots:
        return user_spots
    for name in user_spots:
        if len(reply_spots) >= limit:
            break
        if name not in reply_spots:
            reply_spots.append(name)
    return reply_spots
