"""
个性化导览推荐引擎 — 兴趣检测 + 景点推荐 + 个性化提示词生成
"""

from typing import List, Dict, Tuple
import re
from src.utils.route_store import list_routes as current_routes, preferences as current_preferences

# ===========================================================================
# 关键词表 —— 全项目唯一一份，改这里即可。
#
# 有两条**正交**的轴，别混：
#   INTEREST_KEYWORDS   —— 游客关心「什么话题」（历史？美食？票务？）
#   ATTRACTION_KEYWORDS —— 游客问到了「哪个景点」
# 同一个词可能同时出现在两条轴上（"素斋" 既是美食餐饮也是五观堂·万缘斋），这是
# 对的：两条轴回答的是不同问题，不是重复统计。
#
# 约束：**关键词一律至少 2 个字**。匹配走子串，单字词必然误配 ——
# "住" 命中「记住」、"吃" 命中「吃亏」、"高"/"米" 命中「多高」「玉米」。
# 见 match_keywords()，它会直接跳过并告警单字词，所以这条约束不会被无声破坏。
# ===========================================================================

MIN_KEYWORD_LEN = 2


def current_attraction_keywords():
    from src.utils.scenic_sites import is_legacy, managed_content
    if is_legacy() and not managed_content():
        return ATTRACTION_KEYWORDS
    from src.utils.scenic_map_data import load_all_spots
    return {s['name']: list(dict.fromkeys([s['name'], *s.get('aliases', [])])) for s in load_all_spots()}

INTEREST_KEYWORDS = {
    "历史文化": ["历史", "北宋", "南宋", "宋代", "明代", "千年", "古刹", "渊源", "传承", "文化",
               "佛教史", "天石和尚", "广霖"],
    # 原「内容偏好」维度里有这一类，合并时差点丢掉 —— 万佛寺是佛教寺院，
    # 「佛教文化」是真实存在的一类兴趣，不能因为旧表被删就一起消失
    #
    # 「罗汉」是 2026-09-18 换景区时**刻意删掉**的：素材文档 1.3.2 明确写「大殿
    # 两侧供的不是十八罗汉，而是万尊佛像」。留着这个词会让系统持续把游客往一个
    # 被官方否定的概念上引 —— 这是换景区才暴露出来的问题，灵山时期并没有。
    "佛教文化": ["佛教", "佛法", "佛经", "禅宗", "慈悲", "菩萨", "如来", "法会", "经文", "因果",
               "白瓷佛", "佛像", "七如来"],
    # 灵山专属的「梵宫/琉璃/坛城/石窟/金碧辉煌」换成文档有据的仿宋建筑术语
    "建筑艺术": ["建筑", "仿宋", "雕刻", "壁画", "木雕", "艺术", "设计", "榫卯", "龙柱",
               "斗拱", "飞檐", "青石"],
    # 删「抱佛脚」「摸掌」（灵山大佛的专属体验），换成万佛寺真实存在的两种祈福
    "祈福体验": ["祈福", "添砖加瓦", "许愿", "拜佛", "求签", "开光", "保佑", "平安", "吉祥",
               "放生", "喂锦鲤"],
    # 删「早课」—— 那是灵山精舍的禅修产品，万佛寺文档里没有这项服务
    "禅修体验": ["禅修", "打坐", "抄经", "冥想", "修行", "禅意", "坐禅", "食存五观"],
    # 万佛寺**没有每日演出**（灵山有九龙灌浴音乐喷泉）。这里换成文档里真实存在的
    # 年度活动词。⚠️ 这一类会明显偏冷，后台热度条接近空白 —— 那是诚实的表现，
    # 不要为了「好看」往里塞词。
    "演出活动": ["表演", "演出", "传灯", "无人机", "庆典", "仪式", "论坛", "法会"],
    # 「太湖」→「旗山」；「银杏」→「山茶」「玉兰」（文档 1.5 隐藏彩蛋：12 月—2 月可赏）
    "自然风光": ["旗山", "山水", "风景", "自然", "花园", "古树", "景色", "拍照", "打卡",
               "登高", "爬山", "观景", "俯瞰", "远眺", "山茶", "玉兰", "锦鲤"],
    # 「素面」保留（文档里有罗汉素面）；补上文档提到的具体斋堂与菜名
    "美食餐饮": ["素斋", "素面", "好吃", "餐厅", "美食", "小吃", "餐饮", "吃饭", "吃素", "素食",
               "饮料", "自助餐", "五观堂", "万缘斋", "罗汉素面"],
    # ⚠️ 只删了灵山专属的「精舍」，其余 7 个通用词全部保留，理由有两条：
    #   (a) 类别名必须保持不变 —— user_profile.record_question() 把类别名当字符串
    #       键存进 data/user_profiles.json 的 category_counts，改名会让新旧键并存，
    #       同一个游客在画像面板里看到两个类别，且 interest_weights 的归一化分母被
    #       旧键撑大、所有占比系统性偏低（user_profile.py 里没有任何迁移代码）；
    #   (b) 万佛寺素材文档**完全没有住宿信息**（既没写提供也没写不提供），但游客
    #       仍会问「附近有酒店吗」，保留通用词才能把这类问题归到这一类。
    # 事实卡里也不为这一维度编造住宿，只指路到官方电话。
    "住宿休闲": ["住宿", "酒店", "民宿", "过夜", "休息", "宾馆", "客房", "订房"],
    # 门票原本混在「交通攻略」里，语义上不对 —— 问票价和问怎么去是两回事
    # 免费寺院没有票种，删「学生票」「成人票」，补「免费」「几点」
    "票务信息": ["门票", "票价", "多少钱", "价格", "优惠", "免票", "免费", "开放时间",
               "营业时间", "几点"],
    # 这一类只管**怎么到寺里**（171/357/923 路、地铁 2 号线、自驾停车）。
    #
    # 2026-09-22 把「路线」「一日游」移出到下面新增的「游览路线」：原先这两件事混成
    # 一类，游客问「推荐一条游览路线」，系统回的是公交怎么坐 —— 语义错位，而且四个
    # 兴趣探针全绿、没有任何机制能发现。移走的两个词一个字都没删，只是换了类。
    "交通攻略": ["怎么去", "交通", "公交", "地铁", "开车", "停车", "自驾", "打车", "导航"],
    # 「游览路线」是**话题轴**上的新类别，与 ATTRACTION_KEYWORDS 那条轴无关。
    #
    # ⚠️ 路线名（佛教文化深度游…）**不进这张表** —— 那是 ROUTES[].aliases 的活，
    #   由 detect_routes 用。放进来只会让「问某条路线」被算成「对历史文化感兴趣」，
    #   实测确实如此：'佛教文化深度游怎么走' 命中的是 历史文化/佛教文化 各 0.23。
    # ⚠️ 路线名也**不进 ATTRACTION_KEYWORDS** —— 那张表会被 scenic_spots._alias_table()
    #   / find_spots() 拿去找照片，路线名进去就会返回一个配不出图的「景点名」。
    "游览路线": ["路线", "动线", "一日游", "游览顺序", "顺序", "怎么逛", "先看什么",
               "半天游", "游览建议", "亲子", "带孩子", "怎么安排"],
}

# ★ 键名 = assets/scenic_map.html 里 ATTRACTIONS[].name，**逐字相同**，改一个就要两边一起改。
#   三个消费者全靠这个对齐：
#     1. scenic_spots._alias_table()   —— 别名表按键名取图
#     2. scenic_map.html 的问答联动     —— ATTRACTION_KEYWORDS[a.name]，取不到就是 undefined，
#                                        然后在 kws.some() 上抛 TypeError，被 catch(e){} 吞掉，
#                                        表现成「问答联动偶尔不灵」，是最难查的一类
#     3. data_store.get_visitor_profile() —— 后台「景点偏好」维度的标签名
#
# ⚠️ 本景区的头号陷阱：**「万佛」二字绝不能进任何词表**。
#   万佛寺的寺名里就有「万佛」，游客每句话几乎都带这三个字，而地图页的联动是
#   裸的 text.includes(kw)、**不受 MIN_KEYWORD_LEN 保护**。放了「万佛」进来，
#   任何一句提到寺名的话都会被判成在问万佛殿。同理排除「万佛寺」「佛寺」「佛」「寺」。
#
# 别的抢戏风险（都对应一个具体的词，不是泛泛而谈）：
#   · 白瓷佛、榫卯 在两个景点都讲 —— 只归一处，靠 _alias_table 的 setdefault 定归属
#     是**静默**的（谁先遍历到谁赢），所以宁可主动去重，不要留给字典顺序
#   · 「弥勒」在灵山时期是经典抢戏源（是「百子戏弥勒」的子串），本景区 15 个景点名
#     里没有含「弥勒」的，可以放心用
ATTRACTION_KEYWORDS = {
    # 2026-09-25 删掉了「飞檐」「斗拱」：两个都是泛词，讲**任何**一座殿宇的
    # 屋檐斗拱都会命中它们，于是「大雄宝殿的斗拱不用一根钉子」被配成山门的照片。
    # 配图宁可少一张，也不要配错一处 —— 配错比不配更让人以为数字人讲错了地方。
    "山门":          ["山门", "入口"],
    "放生池·观音岛":  ["放生池", "观音岛", "锦鲤", "喂鱼", "喂锦鲤", "放生"],
    # 同日删掉「红墙」：寺里红墙不止一处，留着会让任何提到红墙的话都配到天王殿。
    # 「拱桥」保留 —— 殿前那座拱桥是这一处的具体拍照点，别的景点没有。
    "天王殿":        ["天王殿", "弥勒", "四大天王", "拱桥", "赵朴初"],
    "大雄宝殿":      ["大雄宝殿", "大雄", "七如来", "如来", "龙柱", "青石龙柱",
                     "鲤跃龙门", "清明上河图", "榫卯", "大殿"],
    # 顺序照抄素材文档 4.2 的路线顺序，与 scenic_map.html 的 ATTRACTIONS 完全一致。
    # 顺序本身目前不影响任何行为（15 个景点之间没有重复关键词），但留着两个表不同序，
    # 「逐字对齐」这条注释就成了半真话；而且真到了有重复词的那天，
    # _alias_table 的 setdefault 会让「谁赢」由字典插入顺序**静默**决定。
    #
    # ── 2026-09-27 把「吃的那部分」整批搬去素食餐厅 ─────────────────────────
    # 素材文档把两者写成一处（「素食餐厅（又称五观堂、万佛素斋）」），但实地是**两栋楼**：
    # 五观堂是僧人用斋的斋堂（「食存五观」），素食餐厅是面向游客的自助素斋（28 元/位、
    # 罗汉素面）。两条 desc 也是分开写的，所以别名得跟着分 —— 否则游客问「素斋在哪儿吃」，
    # 地图高亮的是僧人的斋堂，配的也是斋堂的照片，**两处都指错**。
    # 分法：**面向游客的吃食（菜名/自助/价格/吃素这套说法）→ 素食餐厅；
    #       斋堂本身与「用斋」这个行为 → 五观堂·万缘斋。**
    # 「吃饭」也归素食餐厅：游客说这句几乎都是在找**自己**能吃的地方
    # （「你们这儿有吃饭的地方吗」），而问僧人用斋会说「用斋」「斋堂」。
    # ⚠️ 别再加「素食」：它已经归「素食餐厅」了，同词两意时谁赢由
    # _alias_table 的 setdefault 静默决定。
    "五观堂·万缘斋":  ["五观堂", "万缘斋", "斋堂", "用斋"],
    # 万佛殿**已于 2026-09-23 从本表删除**（实地采景没拍到照片也没测到坐标）。
    # 注意只删了这张表：scenic_facts.py 事实卡里那一行刻意保留，所以数字人仍答得
    # 出万佛殿的问题，只是不配图、地图上不定位。**顺带保住了一条老约束** ——
    # 原来「白瓷佛」「玉佛」「万尊」这几个词是挂在万佛殿名下的，现在它们不在任何
    # 词表里，等于永久免疫了「寺名 / 殿名互相抢戏」这个头号陷阱。
    "石松古寺":      ["石松古寺", "石松寺", "石松", "法真松碑", "天石和尚", "龙爪松",
                     "植松", "求签"],
    # 名字按下面这样去引号写：素材文档 4.1 / 6.1 写成「"入不二门"牌坊」，那两个引号
    # 会让 text.includes(name) 永远不命中 —— 没有游客会在句子里打出引号。
    # 2026-09-25 删掉「牌坊」：纯泛词，且寺里牌坊不止一座，游客单说「牌坊」
    # 指哪座都不确定。全名「入不二门牌坊」与简称「不二门」都还在，够用。
    "入不二门牌坊":   ["入不二门牌坊", "入不二门", "不二门", "不二法门", "维摩诘"],
    # ↓ 以下 8 个是 2026-09-23 实地采景后补进来的（原本不在景点表里）。
    # ⚠️ 别名**刻意收得很窄**，基本就是景点名本身。原因有两个：
    #   ① 素材文档对这 8 处**一个字都没提**（提及次数实测为 0），多写一个别名就等于
    #      凭空断言一个「这处有什么」的事实 —— 数字人照着配图讲了，讲的就是编的。
    #   ② 「上客堂」和「尊客堂」共用一个「客堂」会让前者永远抢不到，所以宁可都不放。
    # 等它们的简介补上真实内容、再放开别名，那时才有依据。
    "罗汉园":        ["罗汉园"],
    "弘法楼":        ["弘法楼"],
    "上客堂":        ["上客堂"],
    "尊客堂":        ["尊客堂"],
    "迎宾楼":        ["迎宾楼"],
    # 2026-09-25 删掉「讲堂」：泛词，寺里讲经的地方不止这一处；且这 8 个新景点
    # 的别名本来就刻意收窄（见上面那段理由），多留一个泛词与那条原则相冲。
    "万福讲堂":      ["万福讲堂"],
    "中医慈善堂":    ["中医慈善堂", "慈善堂", "中医"],
    # 2026-09-27 从「五观堂·万缘斋」搬来 9 个词（素斋/素面/自助餐/罗汉素面/斋饭/
    # 斋菜/吃斋/吃素/素菜/素饭）—— 它们说的都是**游客吃的那一顿**，而游客吃在素食餐厅。
    # 原来全挂在五观堂·万缘斋名下，于是「这儿有斋饭吃吗」这类最实在的问法
    # 高亮的是僧人斋堂、配的也是斋堂的照片，两处都指错。
    # 这 9 个词一个字都没改，只是换了归属（与 2026-09-22「路线/一日游」搬去
    # 「游览路线」是同一种搬法）。
    "素食餐厅":      ["素食餐厅", "素食", "素餐厅", "素斋", "素面", "自助餐",
                     "罗汉素面", "斋饭", "斋菜", "吃斋", "吃素", "素菜", "素饭",
                     "吃饭"],
}

# 后台「多维度游客画像」展示的两个维度，与上面两条轴一一对应。
# 顺序即展示顺序。原来那张 _VISITOR_PROFILE_DICT 已删除 ——
# 它的「活动偏好」「内容偏好」两个维度与本表高度重叠却换了套标签，
# 同一个游客在两个后台面板里看到的类别名对不上，这正是要消除的。
VISITOR_PROFILE_DIMS = [
    ("景点偏好", ATTRACTION_KEYWORDS),
    ("兴趣偏好", INTEREST_KEYWORDS),
]

_warned_short_keywords = set()


def match_keywords(text, table=None):
    """统计 text 里命中各标签的关键词个数，返回 {标签: 个数}（只留命中 > 0 的）。

    全项目**唯一**的关键词匹配实现：兴趣检测、长期画像、后台多维度画像三处
    都调它，保证口径完全一致 —— 否则同一个游客在两个面板里数字对不上，
    而且没人能说清哪个对。

    为什么是子串匹配、不分词：这张表里全是景区专有复合词（添砖加瓦、食存五观、
    鲤跃龙门、五观堂·万缘斋）。分词器会把它们切成「添砖/加瓦」「食存/五观」，
    碎片一个都不在表里，反而全漏 —— 在这个词表上子串匹配更准。
    """
    text = (text or '').lower()
    hits = {}
    for label, keywords in (table if table is not None else INTEREST_KEYWORDS).items():
        n = 0
        for kw in keywords:
            if len(kw) < MIN_KEYWORD_LEN:
                # 单字词是这块表最大的噪声来源，出现即跳过并告警一次
                if kw not in _warned_short_keywords:
                    _warned_short_keywords.add(kw)
                    print(f'[关键词表] 已忽略单字关键词 {kw!r}（{label}）：'
                          f'子串匹配下单字必然误配，请改用两字以上的词')
                continue
            if kw in text:
                n += 1
        if n:
            hits[label] = n
    return hits

# ===========================================================================
# 首次运行的默认主题路线。运行时统一读取 current_routes()，后台保存的数据
# 位于 data/tour_routes.json；此表只作为尚未保存时的初始资料。
#
# 依据：《旗山万佛寺数字人项目素材文档》4.2「主题路线数据（绑定讲解话术）」，
# 文档里共四条，四条全收：
#     ROUTE_001 佛教文化深度游   约 3 小时    8 站
#     ROUTE_002 亲子休闲游       约 2 小时    4 站
#     ROUTE_003 摄影打卡路线     约 2.5 小时  5 站
#     ROUTE_004 闽台文化寻根路线 约 2 小时    4 站
#   ⚠️ 上面四个数字是**文档里的**原数，不是本表实际站数。实际是 7 / 4 / 5 / 3 ——
#     ROUTE_001 与 ROUTE_004 各少一站，理由写在各自路线里的 ⚠️ 段（ROUTE_001 是
#     2026-09-23 删掉的「万佛殿」，它不在景点表里）。别把这里的数字改成实际值：
#     那会变成假装文档就是 7 站，而「文档说 8、我们收 7、为什么」正是要能答的问题。
#
# ★ 「站点名」与「展示名」是**两个字段**，这是本表最容易改错的地方。
#   文档 4.2 的节点名有些是取景说法而不是景点名：
#     · ROUTE_003 的「天王殿红墙」「放生池荷花」
#     · ROUTE_004 的「石松古寺文物区」
#   这些名字讲出来更好听，但**点不亮地图左侧列表** —— 那边的灯是按景点名点的，
#   对不上的站静默漏掉，表现成「路线上少了两站」，不报任何错。所以拆开：
#     spot —— 真实景点名，必须逐字等于 ATTRACTION_KEYWORDS 的键（地图靠它点亮）
#     as   —— 文档里的取景说法，缺省时等于 spot（数字人靠它讲得生动）
#   文档每个节点都给了 spot_id，映射已逐个核对：SPOT_007「五观堂」在本仓库的
#   全名是「五观堂·万缘斋」，其余七个逐字相同。
#
# ★ 文档每个节点还带 stay（停留分钟数）与 interaction（互动引导）。两项都**刻意
#   不收** —— stay 会诱使数字人报秒表式行程，interaction 是工程备注不是讲解词。
#   tip 一律从事实卡 / 地图 desc 改写，不在这里新造事实。
#
# ⚠️ tip 里不许出现全角冒号或换行：站点行是 `第 N 站 · 站名：tip` 的形状，tip 里
#   再来一个冒号会把那一行切成两段（check_scenic_alignment 会拦）。
#
# ⚠️ 数组顺序有意义：ROUTES[0] 是**主路线**，泛意图（「怎么逛」「一日游」）一律给它。
#   文档 1.2 的「黄金动线」就是 ROUTE_001。别随手调换。
#
# ⚠️ 别名要**窄**，不要贪多。「拍照」「打卡」这种裸词千万别写成别名：事实卡里写着
#   「大殿内禁止拍照」，写成裸词会让「大殿里能拍照吗」被当成「我要走摄影路线」，
#   数字人答非所问地念完 5 站。一律带「路线」二字。
# ===========================================================================
ROUTES = [
    {
        "id": "ROUTE_001",
        "name": "佛教文化深度游",
        "hours": 3,
        "target": "文化爱好者、信徒",
        "aliases": ["深度游", "佛教文化游", "文化深度游", "黄金路线"],
        "stops": [
            {"spot": "山门",
             "tip": "高 23 米、宽 60 米的仿宋山门，飞檐斗拱用宋代榫卯技法，不用一根铁钉"},
            {"spot": "放生池·观音岛",
             "tip": "60 亩放生池依山傍水，池中观音岛供观音菩萨，锦鲤成群，可喂鱼放生"},
            {"spot": "天王殿",
             "tip": "匾额由赵朴初先生题写，殿前红墙拱桥是全寺最出片的拍照点，殿内供弥勒菩萨与四大天王"},
            {"spot": "大雄宝殿",
             "tip": "层高 30 米，正面 12 根青石龙柱雕「鲤跃龙门」，殿门是整块花梨木雕的《清明上河图》，殿内供七如来与万尊白瓷佛"},
            {"spot": "五观堂·万缘斋",
             "tip": "素斋餐厅，一楼自助 28 元/位，二楼可点餐，两层可同时供 750 人就餐，招牌罗汉素面"},
            # ⚠️ 这里原有第 6 站「万佛殿」，2026-09-23 删掉了 —— 它已不在景点表里
            #    （采景没拍到照片也没测到坐标），留着会让路线讲到一个地图上不存在的站。
            #    这条路线现在是 7 站。新加的景点**不能拿来补位**：素材文档对它们
            #    零记载，硬塞一站就得现编一个 tip，那是编造，不是补全。
            {"spot": "石松古寺",
             "tip": "本寺根脉，南宋天石和尚在此「破石植松」，后立《法真松碑》，可在此体验求签"},
            {"spot": "入不二门牌坊",
             "tip": "动线终点，「不二法门」出自《维摩诘所说经》，寓意放下分别心、回归本心，附近常有白鸽"},
        ],
    },
    {
        "id": "ROUTE_002",
        "name": "亲子休闲游",
        "hours": 2,
        "target": "家庭游客",
        "aliases": ["亲子游", "亲子路线", "亲子", "带孩子"],
        "stops": [
            {"spot": "放生池·观音岛",
             "tip": "先喂锦鲤，孩子最喜欢，饲料 15 元一大袋"},
            {"spot": "天王殿",
             "tip": "匾额由赵朴初先生题写，殿前红墙拱桥适合给全家拍张合影"},
            {"spot": "大雄宝殿",
             "tip": "带小朋友找 12 根青石龙柱上的「鲤跃龙门」，再看整块花梨木雕的《清明上河图》"},
            {"spot": "五观堂·万缘斋",
             "tip": "在这里用斋，一楼自助 28 元/位，午斋 11:00—13:30，周末人多建议 11 点前到"},
        ],
    },
    {
        "id": "ROUTE_003",
        "name": "摄影打卡路线",
        "hours": 2.5,
        "target": "摄影爱好者",
        "aliases": ["摄影路线", "摄影打卡", "拍照路线", "打卡路线"],
        "stops": [
            {"spot": "山门",
             "tip": "仰拍飞檐斗拱，宋代榫卯技法不用一根铁钉"},
            {"spot": "天王殿", "as": "天王殿红墙",
             "tip": "殿前红墙拱桥取宋代山水画意境，是全寺最出片的拍照点"},
            {"spot": "大雄宝殿",
             "tip": "整块花梨木殿门雕《清明上河图》重达千斤，适合拍特写"},
            {"spot": "放生池·观音岛", "as": "放生池荷花",
             "tip": "60 亩放生池依山傍水可赏荷，锦鲤成群"},
            {"spot": "入不二门牌坊",
             "tip": "动线尽头开阔安静，附近常有白鸽，适合合影"},
        ],
    },
    {
        "id": "ROUTE_004",
        "name": "闽台文化寻根路线",
        "hours": 2,
        "target": "台湾游客、文化研究者",
        "aliases": ["闽台文化", "闽台路线", "寻根路线", "文化寻根"],
        "stops": [
            {"spot": "大雄宝殿",
             "tip": "礼佛正殿，供奉七如来与万尊白瓷佛"},
            {"spot": "石松古寺", "as": "石松古寺文物区",
             "tip": "南宋天石和尚「破石植松」处，存《法真松碑》与宋代船形石槽、莲瓣式石盆、石构舍利塔"},
            # ⚠️ 原有第 3 站「万佛殿」2026-09-23 删除（同 ROUTE_001 的理由）。
            #    本路线现在只剩 3 站，**正好压在自检 len(stops) >= 3 的下限上**：
            #    以后谁再想删一站，自检会拦，拦得对 —— 两站谈不上是一条路线。
            {"spot": "入不二门牌坊",
             "tip": "动线终点；本寺 2024 年 11 月入选福州第二批台胞寻根示范点，闽台佛教文化论坛自 2009 年起已办十一届"},
        ],
    },
]


def route_display_name(route):
    """路线显示名，如「佛教文化深度游（约 3 小时）」。

    ⚠️ 括号是全角「（）」、数字两侧是**半角空格**。这个格式是**冻结**的 ——
    tools/check_scenic_alignment.py 的 ALLOWED_NONSPOT 按逐字相等断言它，推荐气泡
    和地图侧栏也都渲染它。改一个空格，三处**同时**失配，而且三处都不报错。
    """
    return f"{route['name']}（约 {route['hours']} 小时）"


def route_stop_label(stop):
    """站点在**讲解里**叫什么 —— 优先用文档的取景说法（「天王殿红墙」）。"""
    return stop.get('as') or stop['spot']


def route_reason(route):
    """推荐项里的行程串，如「山门→放生池·观音岛→…」。用取景说法，读起来才像行程。"""
    return "→".join(route_stop_label(s) for s in route['stops'])


def route_recommendations():
    """把 ROUTES 渲染成 ATTRACTION_RECOMMENDATIONS 的条目。

    写成函数而不是在表里手抄一遍：路线名原先就是**手写**在「交通攻略」下的，于是
    「路线改了名、推荐气泡还念旧名」这种漂移没有任何机制能发现。理由与
    scenic_map_data.parse_attractions 从地图反解景点表完全相同 —— 权威源只留一份。
    它必须在 ATTRACTION_RECOMMENDATIONS 字面量**之前**定义（模块级求值顺序）。
    """
    return [{"name": route_display_name(r), "reason": route_reason(r)} for r in current_routes()]


def routes_for_map():
    """给地图注入的路线数据。**只带地图用得上的字段。**

    刻意不含 tip / hours / target：地图侧的路线高亮只需要「id + 显示名 + 简称 +
    站点名顺序」，多注入一个字段就多一处漂移面，而地图上没有任何地方会渲染讲解要点。
    intent / transport 两份词表直接取兴趣表，**不另建表** —— 另建一张就要再加一条
    对齐断言，而且迟早漂移；漂移的表现是「游客问『怎么逛』，Python 认得出、地图不认」。

    ⚠️ 将来也不要往里加 img：这份数据落在 `const ROUTE_DATA`，**在** ATTRACTIONS
    数组之外，正常路径下碰不到。但 scenic_map_data.parse_attractions 在
    `ATTRACTIONS = [` 那个标记匹配不上时会**兜底扫全文**，那时每条 route 都带
    `name:`，再加一个 `img:` 就是一个凭空多出来的「景点」，而 _alias_table /
    find_spots 会拿路线名去配图 —— 不报错。
    """
    return {
        "intent": list(INTEREST_KEYWORDS["游览路线"]),
        "transport": list(INTEREST_KEYWORDS["交通攻略"]),
        "routes": [{"id": r["id"], "name": r["name"], "label": route_display_name(r),
                    "alias": list(r.get("aliases") or []),
                    "stops": [s["spot"] for s in r["stops"]]} for r in current_routes()],
    }


def is_route_name(name):
    """推荐项是不是一条主题路线（而不是景点 / 服务指路项）。给聊天气泡挑图标用。"""
    return name in {route_display_name(r) for r in current_routes()}


# ===========================================================================
# 默认游览偏好及初始顺序；运行时读取 current_preferences()。
#
# 四张卡 = 四条主题路线，**一对一**，不重不漏。表里只写「怎么称呼这个取向」，
# 路线本身一个字段都不复制 —— 卡上的路线名、站数、时长全由 route_id 现算
# （visit_option_summary / build_visit_preference_prompt），所以路线改了名、
# 加减了站，浮层自动跟着变，不会出现「卡片说 4 站、讲出来 3 站」。
#
# ⚠️ route_id 必须逐字等于 ROUTES[].id，且**四条各出现一次**。
#   tools/check_scenic_alignment.py 里有一条断言守着这两件事 —— 少写一条路线，
#   表现是「有一条路线永远没人选得到」，页面上完全看不出来。
#
# ⚠️ subtitle 是**给人看的取舍理由**，不是路线数据。别往里写站数/时长，
#   那些由 visit_option_summary 现算；写死就会漂移。
#
# 排序即卡片位置（第 1、2 张在第一行，第 3、4 张在第二行）。顺序按「主路线优先」：
# ROUTE_001 是文档 1.2 的黄金动线，摆在第二张（第一张留给最常来的亲子客）。
# 想调顺序就改这里，别改 app 里的构造顺序 —— 两边会失配，而 CSS 是按位置写的。
# ===========================================================================
VISIT_PREFERENCES = [
    {"key": "family", "title": "亲子出行", "subtitle": "轻松节奏 · 亲子友好",
     "route_id": "ROUTE_002"},
    {"key": "culture", "title": "文化寻访", "subtitle": "历史典故 · 深度讲解",
     "route_id": "ROUTE_001"},
    # 「银龄慢游」配的是**站数最少**的那条（3 站 / 2 小时），不是名字最像的那条：
    # 银龄要的慢与省力，落在数据上就是「走得最少、歇得最多」。四条里只有
    # ROUTE_004 是 3 站，其余是 7 / 4 / 5 站 —— 这是唯一对得上的映射。
    # 卡片上会照实写出路线名「闽台文化寻根路线（约 2 小时）· 3 站」，不藏。
    {"key": "senior", "title": "银龄慢游", "subtitle": "少走缓行 · 休憩优先",
     "route_id": "ROUTE_004"},
    {"key": "photo", "title": "摄影打卡", "subtitle": "机位推荐 · 光线提示",
     "route_id": "ROUTE_003"},
]

# ===========================================================================
# NO_ROUTE —— route_signal 里「没有选中任何一条路线」的**显式**写法。
#
#   · 四个 route_id = 游客选定了某一条主题路线
#   · ''            = 还没有做选择（浮层「暂时跳过」，或从没碰过）
#   · NO_ROUTE      = 显式地表示「就是没有选中任何路线」（标签页「清空选择」）
#
# ⚠️ '' 与 NO_ROUTE 对**推荐**的效果是同一个：都算「未选路线偏好」，都保留
#   泛意图兜底与个性化导览推荐。分野只在语义上，不在行为上 —— 别读成
#   「NO_ROUTE 会关掉推荐」。真值表见 resolve_route_hits，另有一条验收测试
#   （tools/test_visitor_requirements.py:test_unselected_restores_recommendations）
#   直接钉着 `resolve_route_hits(hits, NO_ROUTE) == hits`。
#   唯一会关掉路线推荐的是**选中了一条真实路线**——判据 visit_preference(id)
#   非空，见 chat_handler 的 _route_muted。
#
# ⚠️ 值不能与任何 ROUTES[].id 撞名（现有 ROUTE_001..004）。取 'none' 是安全的，
#   而且它天然走下坡路：visit_preference('none') / find_route('none') 都返回
#   None → build_visit_preference_prompt 返回 ""，不需要为哨兵加任何分支。
# ⚠️ 定义在**这里**而不是 app_sadtalker.py：app 不能被 import（一 import 就拉起
#   整台应用 + dashscope），而静态守则与纯探针都要能拿到它。
# ===========================================================================
NO_ROUTE = 'none'


def find_route(route_id):
    """按 id 取一条路线，取不到返回 None（探测口径，不抛异常）。"""
    for r in current_routes():
        if r["id"] == route_id:
            return r
    return None


def chat_route_choice(message):
    """只解析本轮明确的选路/取消指令；询问、否定、假设不改变选择。"""
    text = (message or '').strip()
    if re.search(r'[?？]|如果|假如|是否|要不要|好吗|可以吗|怎么样', text):
        return None
    if re.fullmatch(r'(?:我(?:想|要)?|请)?(?:取消|清空)(?:当前|已选|我的|本次)?路线(?:选择)?[。！!\s]*', text):
        return NO_ROUTE
    selected = None
    for clause in re.split(r'[，,。；;！!\n]', text):
        if re.search(r'不选|不要|不想|不走|别选|没选|未选', clause):
            continue
        match = re.search(r'(?:选择|选定|我选(?:择|定)?|就选(?:择|定)?|改成|改为|改走|换成|换为|就走|决定走|要走)\s*[「“"『]?(.*)', clause)
        if not match:
            continue
        target = match.group(1)
        hits = []
        for route in current_routes():
            pref = visit_preference(route['id']) or {}
            names = [route['name'], route['id'], pref.get('title', '')] + route.get('aliases', [])
            if any(target.startswith(name) for name in names if name):
                hits.append(route['id'])
        if len(hits) == 1:
            selected = hits[0]
    return selected


def apply_chat_route_choice(message, current_route):
    choice = chat_route_choice(message)
    return choice if choice is not None else current_route


def visit_preference(route_id):
    """按路线 id 反查「游览偏好」条目，取不到返回 None。

    刻意**按 route_id 查**而不是按 key / 下标查：前后端之间来回传的是路线 id
    （地图高亮认的也是它），所以查询键必须和传输键是同一个，否则中间要再套一层
    映射，那一层就是漂移面。
    """
    for p in current_preferences():
        if p["route_id"] == route_id:
            return p
    return None


def visit_option_summary(pref):
    """卡片选中后显示的一行「→ 路线（约 X 小时） · N 站」。取不到路线返回 ""。"""
    r = find_route(pref["route_id"])
    if not r:
        return ""
    return f"{route_display_name(r)} · {len(r['stops'])} 站"


def build_visit_preference_prompt(route_id):
    """把「本次游览偏好」写成一个**短**提示词片段。没选 / id 不认识 → ""。

    与 build_route_prompt 的分工是本函数存在的全部理由：
      · 那一个是**动作** —— 命中就让数字人把整条路线按站念一遍（400 字上限）；
      · 这一个是**取向** —— 游客登录时选过一次，之后每一轮都带着，但**不念路线**。
    所以这里明写「不要把路线整条念一遍」，否则游客选了亲子出行之后问一句
    「洗手间在哪」都会听到四站讲解。真问到路线时，detect_routes 命中、
    build_route_prompt 接管，那时本片段只是给同一条路线加一点取向色彩，不冲突。

    位置必须拼在 SCENIC_TAIL_GUARD **之前**（同 build_route_prompt 的理由）：
    尾闸是 recency 防线，它那句「2~4 句、150 字以内」是最后读到的。
    本片段不需要尾闸开例外 —— 它不加长回答，只换取向。
    """
    pref = visit_preference(route_id)
    r = find_route(route_id) if pref else None
    if not pref or not r:
        return ""
    stops = "、".join(route_stop_label(s) for s in r["stops"])
    return "\n".join([
        "【本次游览偏好（游客登录后自己选的，只在本次会话内有效）】",
        f"游客选了「{pref['title']}」（{pref['subtitle']}），"
        f"对应主题路线：{route_display_name(r)}，共 {len(r['stops'])} 站：{stops}。",
        "1. 回答时优先照顾这个取向：节奏、先讲哪个景点、讲解角度都往它靠；"
        "游客问「怎么逛」「先看什么」时，解释已选路线的走法；不要重新推荐或劝选路线。",
        "2. **不要把这条路线整条念一遍** —— 只有游客明确问到路线时才逐站讲，"
        "那时由本轮路线任务负责。",
        "3. 本轮问题与这个取向无关时（问洗手间、问票价之类），照常直接回答，不要硬扯路线。",
    ])


def resolve_route_hits(route_hits, visit_route):
    """未选（含跳过、清空）保留自动推荐；已选路线覆盖泛意图，明确点名仍优先。"""
    if not route_hits:
        return route_hits

    # 未选择、跳过和清空统一恢复自动推荐。
    if visit_route == NO_ROUTE:
        return route_hits

    if visit_route and route_hits[0][1] == 'intent':
        pref_route = find_route(visit_route)
        if pref_route and pref_route['id'] != route_hits[0][0]['id']:
            print(f'[游览偏好] 泛意图改走预选的「{pref_route["name"]}」（原为主路线）')
            return [(pref_route, 'intent')]
    return route_hits


# ---- 景点推荐（按兴趣类别） ----
# ★ 约束：这里的 name **只能是 15 个真实景点名，或素材文档 4.2 里真有名字的主题路线，
#   或「寺院咨询服务」这类明确的服务指路项**。绝不编造场馆。
#   理由：build_personalized_prompt() 会把它渲染成「主动推荐列表中与该兴趣最匹配的
#   景点」塞进 prompt —— 编一个不存在的馆名，等于让数字人**主动**说出一个假景点，
#   那比答错更糟（游客会照着去找）。
#   灵山那版之所以能写「灵山佛教文化博览馆」「太湖观景台」，是因为那些地方真实存在
#   于那座景区；换到万佛寺，同样的位置没有任何依据可填。
#
# 「演出活动」和「住宿休闲」只有 1~2 项，是**刻意的**：
#   · 万佛寺没有每日演出（灵山才有九龙灌浴），只有年度活动
#   · 素材文档完全没写住宿
# 宁可保留真实的冷门项，也不要为了「每类 2~3 个」凑数。
ATTRACTION_RECOMMENDATIONS = {
    # 「历史文化」「佛教文化」两类都**从 3 项减到 2 项**：删掉的都是原「万佛殿」那条，
    # 它已不在景点表里（自检会拦「推荐了一个不存在的景点」）。不补位 —— 补位只能从
    # 新的景点里挑，而素材文档对它们零记载，reason 一个字都写不出来。
    # 这正是上面那句「宁可保留真实的冷门项，也不要为了每类 2~3 个凑数」的用法。
    "历史文化": [
        {"name": "石松古寺", "reason": "万佛寺根脉，南宋天石和尚破石植松处，《法真松碑》与宋代文物群"},
        {"name": "大雄宝殿", "reason": "保存较好的明代殿堂建筑，斗拱柱头用宋代榫卯技法"},
    ],
    "佛教文化": [
        {"name": "大雄宝殿", "reason": "礼佛正殿，供奉七如来与万尊白瓷佛"},
        {"name": "石松古寺", "reason": "「植松荫人」的禅者精神，本寺最动人的人文内核"},
    ],
    "建筑艺术": [
        {"name": "山门", "reason": "高 23 米、宽 60 米的仿宋山门，飞檐斗拱不用一根铁钉"},
        {"name": "大雄宝殿", "reason": "12 根青石龙柱，整块花梨木殿门雕《清明上河图》重达千斤"},
        {"name": "天王殿", "reason": "赵朴初题写匾额，殿前红墙拱桥取宋代山水画意境"},
    ],
    "祈福体验": [
        {"name": "放生池·观音岛", "reason": "观音岛前许愿、放生喂锦鲤，慈悲护生"},
        {"name": "石松古寺", "reason": "可在此体验求签，旁有志愿者指导"},
    ],
    "禅修体验": [
        {"name": "石松古寺", "reason": "寺后山坐禅室摩崖题刻，禅茶一味"},
        {"name": "放生池·观音岛", "reason": "静心观鱼，放生是「慈悲护生」的修行"},
        {"name": "五观堂·万缘斋", "reason": "「食存五观」，用斋本身也是修行"},
    ],
    "演出活动": [
        {"name": "闽台佛教文化论坛", "reason": "自 2009 年起已办十一届，一般每年下半年举办，以寺院公告为准"},
        {"name": "万佛宝塔开光庆典", "reason": "2024 年 11 月举办，宝塔为寺院标志性新建筑"},
    ],
    "自然风光": [
        {"name": "放生池·观音岛", "reason": "60 亩放生池依山傍水，锦鲤成群，可观荷"},
        {"name": "石松古寺", "reason": "寺后山摩崖题刻与古松，旗山东南麓灵凤山脚下"},
        {"name": "入不二门牌坊", "reason": "动线尽头开阔安静，附近常有白鸽停留"},
    ],
    "美食餐饮": [
        {"name": "五观堂·万缘斋", "reason": "一楼自助素斋 28 元/位，二楼可点餐，可容 750 人"},
    ],
    # 文档没有任何住宿信息 —— 不编酒店，只指路到官方电话，与「不编造」策略一致
    "住宿休闲": [
        {"name": "寺院咨询服务", "reason": "住宿与周边酒店信息，请拨打 0591-22815043 咨询"},
    ],
    # 票价这类会变动的信息一律不写死数字，只指路 —— 与 system_prompt 里
    # 「不要编造具体数字，统一回答具体以景区现场公告为准」的要求一致。
    # 唯一的例外是「免费」：它不是会变动的数字，而是 FAQ_003 的官方口径。
    "票务信息": [
        {"name": "寺院咨询服务", "reason": "门票免费，开放时间 07:00—19:00，变动以寺院现场公告为准"},
    ],
    "交通攻略": [
        {"name": "寺院咨询服务", "reason": "公交 171 路直达「旗山万佛寺站」，地铁 2 号线厚庭站 / 董屿·师大站转 350 路或打车约 8 公里"},
    ],
    # 路线**只**挂在这个新类别下，不再挂「交通攻略」（理由见 INTEREST_KEYWORDS 的注释）。
    # 四条路线全在，由 route_recommendations() 生成。get_recommendations(top_n=3) 会截到
    # 三条，而 ensure_route_recommended 会把游客真正问到的那条顶到第一位 —— 所以
    # 「四条都在表里」和「气泡只显示三条」并不冲突。
    "游览路线": route_recommendations(),
}


def detect_interests(user_message: str, history: List[Dict] = None) -> List[Tuple[str, float]]:
    """从用户消息中检测兴趣类别，返回 [(类别, 置信度), ...]

    置信度是**类别内归一化**的（命中数 / 该类关键词总数 × 3）—— 只用来排个序，
    **不能跨类别比较、更不能跨题累加**：分母逐类不同，命中 1 个词时 8 词的
    类别得 0.375、11 词的只得 0.273。长期画像因此只累加原始题数，
    见 user_profile.record_question。
    """
    text = user_message or ''
    # 也扫描最近的聊天历史
    if history:
        for msg in history[-3:]:
            if msg.get('role') == 'user':
                text += ' ' + (msg.get('content') or '')

    hits = match_keywords(text, INTEREST_KEYWORDS)
    scores = {category: min(n / len(INTEREST_KEYWORDS[category]) * 3, 1.0)
              for category, n in hits.items()}

    return sorted(scores.items(), key=lambda x: x[1], reverse=True)


def get_recommendations(interests: List[Tuple[str, float]], top_n: int = 4) -> List[Dict]:
    """根据兴趣返回推荐景点列表"""
    from src.utils.scenic_sites import is_legacy, managed_content
    if not is_legacy() or managed_content():
        from src.utils.scenic_map_data import load_all_spots
        if any(category == '游览路线' for category, _ in interests):
            return [{**r, 'category': '游览路线'} for r in route_recommendations()][:top_n]
        return [dict(name=s['name'], reason=s.get('desc', ''), category=interests[0][0])
                for s in load_all_spots()][:top_n] if interests else []
    seen = set()
    result = []
    for category, confidence in interests:
        if category in ATTRACTION_RECOMMENDATIONS:
            items = route_recommendations() if category == '游览路线' else ATTRACTION_RECOMMENDATIONS[category]
            for attr in items:
                if attr["name"] not in seen:
                    seen.add(attr["name"])
                    result.append({**attr, "category": category})
                    if len(result) >= top_n:
                        return result
    return result


def build_personalized_prompt(interests: List[Tuple[str, float]],
                               recommendations: List[Dict]) -> str:
    """构建个性化系统提示词"""
    if not interests:
        return ""

    top_categories = [cat for cat, _ in interests[:3]]
    cat_str = "、".join(top_categories)

    rec_text = "\n".join([
        f"- {r['name']}：{r['reason']}"
        for r in recommendations[:4]
    ])

    return f"""【用户兴趣分析】
检测到游客对以下方面最感兴趣：{cat_str}。

【个性化推荐景点】
{rec_text}

【讲解策略】
1. 回答时优先围绕上述兴趣类别展开详细讲解
2. 主动推荐列表中与该兴趣最匹配的景点
3. 用热情亲切的语气，让游客感受到专属定制体验
4. 仍然遵守基础要求：2~4 句话，150 字以内
"""


def build_personalized_rag_query(user_message: str, interests: List[Tuple[str, float]]) -> str:
    """根据兴趣构建增强的 RAG 检索查询"""
    base = user_message
    for cat, conf in interests[:2]:
        if conf > 0.3:
            keywords = INTEREST_KEYWORDS.get(cat, [])[:5]
            base += ' ' + ' '.join(keywords)
    return base


# ===========================================================================
# 路线讲解 —— 数字人「讲路线」的全部逻辑
# ===========================================================================

# 泛路线意图词 / 交通词 = 兴趣表的两类，取别名而不是复制一份（理由见 routes_for_map）。
ROUTE_INTENT_KEYWORDS = INTEREST_KEYWORDS["游览路线"]
TRANSPORT_KEYWORDS = INTEREST_KEYWORDS["交通攻略"]


def detect_routes(user_message):
    """从**本轮**消息里判断游客想走哪条路线。

    返回 [(route, strength), ...]，strength ∈ {'name', 'intent'}，强的在前；
    什么都没问到返回 []。route 就是 ROUTES 里的那个 dict，调用方直接拿去用。

    三级判定，顺序即优先级：
      1. 路线正名 / 简称命中（「佛教文化深度游」「深度游」「亲子」…）→ 强命中
      2. 句子里有交通词（公交 / 停车 / 自驾 / 导航…）→ **直接返回 []**：
         「公交路线怎么走」「开车怎么去」问的是怎么到寺里，不是进去之后怎么走。
         不设这道闸，游客问公交会听到数字人把 7 站念一遍 —— 正是本次要修的那个错位。
      3. 否则命中任一泛意图词（「怎么逛」「一日游」…）→ 给**主路线** ROUTES[0]

    刻意**不接受 history**，与 detect_interests 不同，理由有两条：
      1. 产物不同。detect_interests 的产物是「长期偏好」，历史必须参与；这里的产物是
         **动作** —— 命中就让数字人把整条路线讲一遍、地图左侧列表整条点亮。把最近 3 轮
         拼进来，「上一轮问过路线、这一轮问门票」也会重新触发，表现成数字人答非所问地
         念完 7 站，而日志里全绿。
      2. 本项目的历史本身就不干净 —— kiosk 换人时历史会串号（alice 的提问算到 bob 头上）。
         路线是动作，串号的代价比兴趣串号大得多。
    """
    text = (user_message or '').lower()
    if not text:
        return []

    named = []
    routes = current_routes()
    for r in routes:
        keys = [r["name"]] + list(r.get("aliases") or [])
        if any(k.lower() in text for k in keys if len(k) >= MIN_KEYWORD_LEN):
            named.append((r, "name"))
    if named:
        return named

    if any(k in text for k in TRANSPORT_KEYWORDS if len(k) >= MIN_KEYWORD_LEN):
        return []

    if routes and any(k in text for k in ROUTE_INTENT_KEYWORDS if len(k) >= MIN_KEYWORD_LEN):
        return [(routes[0], "intent")]
    return []


def build_route_prompt(route_hits):
    """构建「带游客按顺序走一遍这条路线」的系统提示词片段。没命中返回 ""。

    片段必须拼在 SCENIC_TAIL_GUARD **之前** —— 那个尾闸是 recency 防线。但尾闸里那句
    「2~4 句、150 字以内」会盖住本片段，所以 scenic_facts.SCENIC_TAIL_GUARD 里有一条
    专门为本段落写的例外条款，两处要一起看。
    """
    if not route_hits:
        return ""

    route, _strength = route_hits[0]
    stops = route["stops"]
    n = len(stops)
    # 每站字数预算。2026-09-27 随 ROUTE_REPLY_CHARS 320→400 从 30 提到 45：
    # 实测模型每站写 ~50 字（它不按 per 自限），最长路线 7 站 → 7×45+60 = 375 ≤ 400，
    # 是「n*per + 60 <= cap」在 n=7 下能取到的最大整数档，§12 会逐条验算这个不等式。
    # per 再往上（比如按实测的 50）就会让 7 站算成 410 > 400，§12 立刻红 —— 那是**故意**的：
    # 它同时在守「哪天有人加一条 8 站路线」的情形，那时必然放不下，需要重新配预算。
    # 改这里要同时看 app_sadtalker 里的 ROUTE_REPLY_CHARS。
    per = 45
    lines = [
        "【本轮路线任务 —— 请带游客按顺序走一遍这条路线】",
        f"路线：{route_display_name(route)}　适合：{route['target']}　共 {n} 站",
        f"路线简介：{route.get('intro', '')}",
        f"游览建议：{route.get('advice', '')}",
        "站点（**必须按下面这个顺序讲**）：",
    ]
    lines += [f"第 {i} 站 · {route_stop_label(s)}：{s['tip']}" for i, s in enumerate(stops, 1)]
    lines += [
        "",
        "讲解要求：",
        "1. 先用一句话报出路线名称、总时长、共几站，然后按序号依次讲每一站，站名前带上序号。",
        "2. 站名、顺序、总时长**只能**取自上面这段：不要增删站点、不要调换顺序，"
        "不要给每一站编停留时间、距离或方向。",
        f"3. 每站一句话、不超过 {per} 字；整段 6~10 句。本轮允许超过平时的 150 字上限"
        "（见本轮硬约束里的例外条款）。",
        # ★ 2026-09-27 实测记录（**这条不是修复，别当修复信**）：
        #   上面那句「每站不超过 per 字」模型当建议听，实际每站写 ~50 字，7 站产出
        #   327~404 字；按 ROUTE_REPLY_CHARS=320 截断后**丢掉最后两站**（实测保留
        #   5/7，丢「石松古寺」「入不二门牌坊」），且截断落在句末标点上 —— 听起来像
        #   讲完了，游客看不出少了站、日志也不报错。这是本功能最隐蔽的失效方式。
        #   下面这句把预算写成显式的整段总数，是为了让它至少是个能自己验算的数字，
        #   也让 §12 那条「n*per + 60 <= cap」的算术有出处。
        #   **但它没有修好这个问题**：加完再测 3/3 仍然超（397/384/404 字，仍丢 2 站）。
        #   结论是 qwen-flash 不做字数自限，靠提示词压不住。真正要修得动 cap 或动 tip
        #   长度，那是产品取舍，不要在这里再试措辞。
        f"3b. 整段**总字数不超过 {n * per} 字**（各站加起来，含站名与序号）。"
        "这一段超出后会被截断：**不会报错，只会把最后几站悄悄切掉**，而且断在句末，"
        "听起来就像讲完了。所以宁可每站少讲一个字，也不要写到被切。",
        "4. 素材写明「游览顺序可以双向」，可在结尾补一句「反着走也成立」，但上面这个顺序照讲。",
        "5. 口语化：不要小标题、不要 markdown。",
    ]
    if n >= 8:
        lines.append("6. 站数多，每站只讲最亮的一个点即可；宁可讲得短，也不要被字数上限截断。")
    if len(route_hits) > 1:
        lines.append("若游客在比较路线，用一句话提一下另一条："
                     + "、".join(route_display_name(r) for r, _ in route_hits[1:]) + "。")
    return "\n".join(lines)


def build_script_personalization(interests, route_hits) -> str:
    """讲稿级个性化 —— **路径不变，重心变**。没命中返回 ""。

    路线站序是手写的，本函数一个字都不动它（§12 的逐字断言守着）。这里只做一件事：
    在该游客的偏好方向上找到**这条路线里命中的那一站**，让模型把那一站的讲解重心
    换到那个方向上。同一句「带我逛佛教文化深度游」，摄影向游客在「山门」听到的是
    飞檐斗拱，文化向游客在「大雄宝殿」听到的是七如来 —— 站序、站数、总字数全一样。

    ★ 刻意**不**写成「多讲一句」：ROUTE_REPLY_CHARS = 400 是硬上限，站数多的路线
    本来就是贴着上限排的（§12 的「预算放得下」断言就是防这个）。多一句就会挤掉
    后面几站、被截断兜底切掉，游客听到的路线反而**变短**了。所以这句话明写
    「站数、站序、每站字数和整段长度都不变，只换讲法」，让预算算术完全不动。
    改动这段措辞前先看 §12 那条断言，它专门盯这个。

    ★ 句子里**不能**出现 `第 N 站 · 站名：` 这种格式：那是 §12 的 _STOP_RE 认的站点
    行格式，一旦撞上，自检解析出来的站序就全乱了。所以这里只用站名，不写站号。

    拿什么判「命中」：兴趣类别 → ATTRACTION_RECOMMENDATIONS[类别] 的条目名，与
    route['stops'][i]['spot'] 求交集。两边都是真数据（前者手写映射、后者真站名），
    零新常量表、零新数据结构。

    ATTRACTION_RECOMMENDATIONS 里混着非景点条目（「寺院咨询服务」「闽台佛教文化
    论坛」「万佛宝塔开光庆典」），它们永远不出现在 stops 里，交集天然滤掉 —— 这是
    特性不是巧合，别改成「取第一条」。
    """
    if not interests or not route_hits:
        return ""

    route, _strength = route_hits[0]

    # 外层按**兴趣强度**，内层按 **ATTRACTION_RECOMMENDATIONS 的手写优先序**（不是站序！）。
    # 站序内层会挑到「恰好排在前面」的那一站而不是「最能代表这个兴趣」的那一站 ——
    # 实测 ROUTE_004（大雄宝殿→石松古寺→入不二门牌坊）问 历史文化，站序内层给的是
    # 大雄宝殿，而手写表里 历史文化 的第一位是石松古寺。重心该压在手写表的排序上：
    # 那是这个项目自己给的「哪个景点最能代表这类兴趣」的答案。
    for cat, _conf in interests[:3]:
        for name in (a["name"] for a in ATTRACTION_RECOMMENDATIONS.get(cat, [])):
            for s in route["stops"]:
                if s["spot"] == name:
                    return (
                        "【本轮讲稿个性化 —— 只换重心，不改长度】\n"
                        f"该游客最关注「{cat}」，而这条路线里的「{route_stop_label(s)}」"
                        "正好是这个方向。\n"
                        f"讲到「{route_stop_label(s)}」时，把这一站的讲法往「{cat}」上偏："
                        "用该站素材里本来就有、只是原本没被讲到的那个点。\n"
                        "硬约束：**站数、站序、每站字数、整段长度都不变** —— "
                        "这是换讲法，不是加内容、不是多加一句。其余各站照上面「讲解要求」讲。\n"
                        "这段个性化**不要念出来**，也不要提「偏好」「兴趣」「个性化」这类词。"
                    )
    return ""


def ensure_route_recommended(recommendations, route_hits, top_n=3):
    """路线命中时，保证推荐气泡里**第一条**是这条路线。

    为什么需要这一手：兴趣类别是「话题」轴，而路线名不是话题词 —— 实测游客问
    「佛教文化深度游怎么走」时命中的是「历史文化 / 佛教文化」，「游览路线」这一类
    **根本不会触发**（两类各 0.23 并列首位，见 INTEREST_KEYWORDS 的注释）。
    路线讲解由 detect_routes 独立驱动，不受影响；但推荐气泡只认 get_recommendations，
    不补这一手，游客就会看到数字人嘴里讲路线、气泡里推荐石松古寺 —— 看起来像坏了，
    而日志里没有任何异常。长期画像把当前意图挤下去时同理。
    """
    if not route_hits:
        return recommendations
    r = route_hits[0][0]
    want = {"name": route_display_name(r), "reason": route_reason(r),
            "category": "游览路线"}
    rest = [x for x in (recommendations or []) if x["name"] != want["name"]]
    return [want] + rest[:max(0, top_n - 1)]


def strip_route_recommendations(recommendations):
    """把推荐里的**路线**条目摘掉，景点条目原样留着。

    用途只有一个：游客已经在登录浮层 /「游览偏好」标签页选好一条路线之后，
    别再往他面前推路线。他已经有路线了，回答底下还挂着另外两条他没选的，
    读起来像「没选中」。

    ⚠️ 路线从**两处**漏进推荐列表，只堵一处不够（实测选了「亲子休闲游」再问
    「怎么逛」，气泡里照样是三条路线、含没选的两条）：
      1. 兴趣类别命中「游览路线」→ get_recommendations 拿
         ATTRACTION_RECOMMENDATIONS['游览路线'] 的四条，按 top_n=3 截成三条；
      2. 路线任务命中 → ensure_route_recommended 再把那条顶到第一位。
    调用方要在 1 之后、2 之前把这条路判一次，两处都照着它走。

    摘的是「路线」，不是「推荐」—— 命中的其它兴趣类别（历史文化、摄影…）
    照常出景点卡片，所以本函数不做任何补位。

    ⚠️ 命中类别**只有**「游览路线」时，摘完就是空表，调用方那句
    `if personalized_recommendations:` 会让整条气泡不出现。这是**预期**结果
    （路线已经在「游览偏好」面板和地图上了），不是漏了东西 —— 别顺手补位。
    """
    return [x for x in (recommendations or []) if not is_route_name(x['name'])]
