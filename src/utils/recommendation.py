"""
个性化导览推荐引擎 — 兴趣检测 + 景点推荐 + 个性化提示词生成
"""

from typing import List, Dict, Tuple

# ===========================================================================
# 关键词表 —— 全项目唯一一份，改这里即可。
#
# 有两条**正交**的轴，别混：
#   INTEREST_KEYWORDS   —— 游客关心「什么话题」（历史？美食？票务？）
#   ATTRACTION_KEYWORDS —— 游客问到了「哪个景点」
# 同一个词可能同时出现在两条轴上（"素斋" 既是美食餐饮也是灵山精舍），这是
# 对的：两条轴回答的是不同问题，不是重复统计。
#
# 约束：**关键词一律至少 2 个字**。匹配走子串，单字词必然误配 ——
# "住" 命中「记住」、"吃" 命中「吃亏」、"高"/"米" 命中「多高」「玉米」。
# 见 match_keywords()，它会直接跳过并告警单字词，所以这条约束不会被无声破坏。
# ===========================================================================

MIN_KEYWORD_LEN = 2

INTEREST_KEYWORDS = {
    "历史文化": ["历史", "唐代", "千年", "玄奘", "古刹", "宋代", "明代", "渊源", "传承", "文化", "佛教史"],
    # 原「内容偏好」维度里有这一类，合并时差点丢掉 —— 灵山是佛教景区，
    # 「佛教文化」是真实存在的一类兴趣，不能因为旧表被删就一起消失
    "佛教文化": ["佛教", "佛法", "佛经", "禅宗", "慈悲", "菩萨", "罗汉", "法会", "经文", "因果"],
    "建筑艺术": ["建筑", "梵宫", "雕刻", "壁画", "木雕", "石窟", "艺术", "设计", "琉璃", "金碧辉煌", "坛城"],
    "祈福体验": ["祈福", "抱佛脚", "摸掌", "许愿", "拜佛", "求签", "开光", "保佑", "平安", "吉祥"],
    "禅修体验": ["禅修", "打坐", "抄经", "冥想", "早课", "修行", "禅意", "坐禅"],
    "演出活动": ["表演", "九龙灌浴", "演出", "喷泉", "音乐", "灯光", "壮观", "仪式"],
    "自然风光": ["太湖", "山水", "风景", "自然", "花园", "银杏", "古树", "景色", "拍照", "打卡",
               "登高", "爬山", "观景", "俯瞰", "远眺"],
    "美食餐饮": ["素斋", "素面", "好吃", "餐厅", "美食", "小吃", "餐饮", "吃饭", "吃素", "素食", "饮料"],
    "住宿休闲": ["住宿", "酒店", "精舍", "民宿", "过夜", "休息", "宾馆", "客房", "订房"],
    # 门票原本混在「交通攻略」里，语义上不对 —— 问票价和问怎么去是两回事
    "票务信息": ["门票", "票价", "多少钱", "价格", "优惠", "免票", "学生票", "成人票", "开放时间", "营业时间"],
    "交通攻略": ["怎么去", "交通", "路线", "公交", "地铁", "开车", "停车", "自驾", "打车", "导航", "一日游"],
}

ATTRACTION_KEYWORDS = {
    "灵山大佛": ["灵山大佛", "大佛", "佛像", "青铜佛", "抱佛脚"],
    "灵山梵宫": ["梵宫", "卢浮宫", "佛教艺术", "吉祥颂", "琉璃", "木雕", "敦煌壁画"],
    "九龙灌浴": ["九龙灌浴", "灌浴", "太子像", "佛陀诞生", "喷泉"],
    "五印坛城": ["五印坛城", "坛城", "藏传", "转经", "曼茶罗", "经筒"],
    "祥符禅寺": ["祥符禅寺", "禅寺", "古刹", "玄奘", "古井", "银杏", "撞钟"],
    # 键名从「佛手广场」改成真实景点名「天下第一掌」：地图上的景点叫这个名字，
    # 而 ATTRACTION_RECOMMENDATIONS 里本来也写的是「天下第一掌」，三处现在对齐了。
    # 关键词一个没动（"佛手" 还在表里），所以后台「景点偏好」的计数完全不变 ——
    # 那个维度是 data_store 从聊天日志实时算的，不存历史标签，改名不会造成数据割裂。
    "天下第一掌": ["佛手", "天下第一掌", "摸掌", "百子戏弥勒", "弥勒"],
    "曼飞龙塔": ["曼飞龙塔", "傣族", "飞龙塔"],
    "灵山精舍": ["精舍", "禅意", "素斋", "早课"],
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

    为什么是子串匹配、不分词：这张表里全是景区专有复合词（九龙灌浴、抱佛脚、
    素斋、五印坛城）。分词器会把它们切成「素/斋」「九龙/灌浴」，碎片一个都
    不在表里，反而全漏 —— 在这个词表上子串匹配更准。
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

# ---- 景点推荐（按兴趣类别） ----
ATTRACTION_RECOMMENDATIONS = {
    "历史文化": [
        {"name": "祥符禅寺", "reason": "千年古刹，玄奘法师弟子窥基创建，宋真宗赐名"},
        {"name": "小灵山古迹", "reason": "唐代佛教渊源遗址，千年银杏与六角古井"},
        {"name": "灵山佛教文化博览馆", "reason": "了解佛教传播史和灵山千年传承"},
    ],
    "佛教文化": [
        {"name": "灵山佛教文化博览馆", "reason": "系统了解佛教传播史与基本教义"},
        {"name": "祥符禅寺", "reason": "千年古刹，法会与讲经活动的主要场所"},
        {"name": "大雄宝殿", "reason": "礼佛朝拜、听经闻法的正殿"},
    ],
    "建筑艺术": [
        {"name": "灵山梵宫", "reason": "佛教艺术的卢浮宫，东阳木雕+敦煌壁画+景泰蓝"},
        {"name": "五印坛城", "reason": "藏传佛教艺术瑰宝，坛城建筑美学巅峰"},
        {"name": "曼飞龙塔", "reason": "南传佛教建筑风格，精巧细致"},
    ],
    "祈福体验": [
        {"name": "灵山大佛", "reason": "88米青铜立佛，抱佛脚祈福"},
        {"name": "天下第一掌", "reason": "摸掌祈福，沾福气保平安"},
        {"name": "大雄宝殿", "reason": "礼佛朝拜，虔诚祈愿"},
    ],
    "禅修体验": [
        {"name": "灵山精舍", "reason": "禅修住宿，可随早课体验出家人的清净生活"},
        {"name": "祥符禅寺", "reason": "古刹听经、撞钟静心，最宜禅坐冥想"},
    ],
    "演出活动": [
        {"name": "九龙灌浴广场", "reason": "大型动态音乐喷泉，再现佛陀诞生盛景"},
        {"name": "梵宫圣坛", "reason": "大型佛教音乐演出《吉祥颂》"},
    ],
    "自然风光": [
        {"name": "太湖观景台", "reason": "三万顷太湖碧波尽收眼底"},
        {"name": "青龙山步道", "reason": "登山望远，三山环抱的天然氧吧"},
        {"name": "银杏广场", "reason": "千年银杏，秋季金黄一片"},
    ],
    "美食餐饮": [
        {"name": "灵山素斋馆", "reason": "正宗佛门素斋，精致素食料理"},
        {"name": "梵宫素面馆", "reason": "素面一碗，简单而美味"},
    ],
    "住宿休闲": [
        {"name": "灵山精舍", "reason": "禅修住宿，体验出家人的清净生活"},
        {"name": "太湖度假酒店", "reason": "太湖畔高端住宿，休闲度假"},
    ],
    # 票价这类会变动的信息一律不写死数字，只指路 —— 与 system_prompt 里
    # 「不要编造具体数字，统一回答具体以景区现场公告为准」的要求一致
    "票务信息": [
        {"name": "游客服务中心", "reason": "门票政策、优惠票种与开放时间以现场公告为准"},
    ],
    "交通攻略": [
        {"name": "游客服务中心", "reason": "获取地图、寄存行李、咨询游览路线"},
        {"name": "精华一日游路线", "reason": "大佛→梵宫→九龙灌浴→五印坛城→祥符禅寺"},
        {"name": "深度二日游路线", "reason": "Day1主打景点 + Day2精舍禅修+太湖风光"},
    ],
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
    seen = set()
    result = []
    for category, confidence in interests:
        if category in ATTRACTION_RECOMMENDATIONS:
            for attr in ATTRACTION_RECOMMENDATIONS[category]:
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
