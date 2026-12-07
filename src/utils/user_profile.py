"""
用户兴趣画像模块 — 按用户累积提问历史，算出长期兴趣画像。

存储结构:
  data/user_profiles.json — {username: 画像}

与其他模块的两处关键差异，改代码前务必知悉:

  1. 顶层是 **dict**（username → 画像），不是 list。所以**不能**复用
     data_store._load_json —— 它假定顶层是 list，读到 dict 会静默返回 []，
     画像永远读不出来而且不报错。本模块自带 _load_all/_save_all。

  2. 写入与 data_store 的对话日志是**两个不同的文件**，各持各的锁。
     普通问答和语音通话可并发，画像的读改写共用一把可重入锁。

打分策略（为什么不直接用 recommendation.detect_interests 的输出累加）:
  detect_interests 的置信度是 `命中数 / 该类关键词总数 × 3`，分母逐类不同，
  类别之间**不可比** —— 命中 1 个词时住宿休闲（7 词）得 0.428，历史文化
  （11 词）只得 0.273。单次推荐无所谓，但跨几十道题累加会让「词少的类别」
  系统性膨胀，画像直接失真。本模块因此只累加**原始题数**，归一化推迟到
  展示/注入时按占比做（见 interest_weights）。
"""

import os
import json
from datetime import datetime
from threading import RLock

from src.utils.recommendation import INTEREST_KEYWORDS, match_keywords


DATA_DIR = os.path.join(os.path.dirname(__file__), '..', '..', 'data')
PROFILE_FILE = 'user_profiles.json'

_w_lock = RLock()

MAX_RECENT_QUESTIONS = 50        # 每个用户保留的最近提问条数，超出丢最旧的
MIN_QUESTIONS_FOR_PROFILE = 3    # 提问数少于此值不展示、不注入 prompt
SUMMARY_EVERY = 10               # 每积累 N 题，调一次千问重新总结
TOP_CATEGORIES = 3               # 画像里展示/注入的兴趣类别个数

# 画像摘要用哪个模型。**必须显式钉死一个快档，不能靠 LLMTalker.default_model。**
# 原因：maybe_summarize 是**同步**跑在聊天热路径上的（app_sadtalker.py 在 TTS 之前
# 调它），也就是游客每 10 题里有一次要多等一个 LLM 往返才听到语音。而它是唯一不传
# model 的调用点 —— 一旦有人把 default_model 调到旗舰档，这里会跟着变慢，而且从这
# 行代码上看不出来任何异常。钉死它就切断这条隐性耦合。
# 型号须与 llm_talker._MODEL_EXTRA 里登记的一致。
PROFILE_MODEL = 'qwen-flash'


# ------------------------------------------------------------------
# 基础读写
# ------------------------------------------------------------------

def _ensure_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def _load_all():
    """读整个 user_profiles.json。文件缺失或损坏一律返回 {}。"""
    from src.utils.scenic_sites import scoped_path
    path = str(scoped_path(os.path.join(DATA_DIR, PROFILE_FILE)))
    if not os.path.exists(path):
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_all(profiles):
    """整份写回。先写 .tmp 再 os.replace —— replace 在同卷上是原子的。

    直接 open(path,'w') 会先截断：万一写到一半进程被杀（用户 Ctrl-C 关服务、
    或机器断电），文件就是空的或半截，_load_all 捕获异常返回 {}，
    所有用户的画像**静默清零**。原子替换把最坏后果限制为「丢掉最后一次写入」。
    """
    _ensure_dir()
    from src.utils.scenic_sites import scoped_path
    path = str(scoped_path(os.path.join(DATA_DIR, PROFILE_FILE)))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with _w_lock:
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(profiles, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)


def _empty_profile(username):
    return {
        'username': username,
        'created_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'updated_at': '',
        'question_count': 0,
        # 类别 → 被命中的题数（不是关键词命中次数，见 record_question）
        'category_counts': {},
        'recent_questions': [],
        'summary': '',
        'summary_at_count': 0,
    }


def get_profile(username):
    """读单个用户的画像。没有记录时返回空骨架，但**不落盘**。

    返回空骨架而不是 None，调用方可以无脑取字段；判断「有没有画像」
    用 question_count == 0 或下面的 has_profile()。
    """
    if not username:
        return None
    return _load_all().get(username) or _empty_profile(username)


def has_profile(profile):
    """这份画像够不够格被展示/注入。样本太少的一律不算。"""
    return bool(profile) and profile.get('question_count', 0) >= MIN_QUESTIONS_FOR_PROFILE


# ------------------------------------------------------------------
# 打分与累加
# ------------------------------------------------------------------

def score_message(user_message):
    """对一条消息做兴趣打分，返回 {类别: 命中关键词个数}，只保留命中 > 0 的类别。

    这里刻意**不做归一化** —— 归一化的分母逐类不同、跨类不可比（见模块头注释），
    而且要累加的是「这个人在哪些类别上反复提问」，原始命中数就够了。

    匹配逻辑全部委托给 recommendation.match_keywords：全项目只有那一份实现，
    免得后台两个画像面板对同一个游客给出不同的类别。
    """
    return match_keywords(user_message, INTEREST_KEYWORDS)


def record_question(username, user_message):
    """把一次提问累加进该用户的画像，返回更新后的画像（无用户名为 None）。

    **每个类别一道题最多计 1 次** —— 用户粘一段长文本把所有类别都提一遍，
    也不会把任何一个类别刷爆。这是画像不被单条噪声带偏的主要防线。
    """
    # 通话与普通问答可以并发；读改写必须持有同一把锁，避免覆盖别人的画像。
    with _w_lock:
        return _record_question(username, user_message)


def _record_question(username, user_message):
    if not username:
        return None
    from src.utils.data_store import is_greeting_only
    if is_greeting_only(user_message):
        return get_profile(username)

    profiles = _load_all()
    profile = profiles.get(username) or _empty_profile(username)

    profile['question_count'] = profile.get('question_count', 0) + 1
    profile['updated_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    counts = profile.get('category_counts') or {}
    for category in score_message(user_message):
        counts[category] = counts.get(category, 0) + 1
    profile['category_counts'] = counts

    recent = profile.get('recent_questions') or []
    text = (user_message or '').strip()[:200]
    if text:
        recent.append(text)
    profile['recent_questions'] = recent[-MAX_RECENT_QUESTIONS:]

    profiles[username] = profile
    _save_all(profiles)
    return profile


def interest_weights(profile):
    """把累加的题数折算成一组**和为 1** 的兴趣占比，按占比降序返回 [(类别, 占比)]。

    用「被命中的题数」而不是原始关键词命中数：题数天然封顶（一题一类最多一次），
    所以一道提到 8 个类别的长问句不会把分布带偏。
    """
    counts = (profile or {}).get('category_counts') or {}
    total = sum(counts.values())
    if total <= 0:
        return []
    return sorted(((cat, n / total) for cat, n in counts.items()),
                  key=lambda kv: kv[1], reverse=True)


def interest_breakdown(profile):
    """展示用的兴趣分布：**全部**类别都列出来，一次都没命中的占 0%。

    `interest_weights` 只返回命中过的类别（和为 1，推荐合并与 top-3 注入都用它，
    语义不能改）。后台「兴趣分布」表要让人看见「哪些方向是空的」，所以这里把
    INTEREST_KEYWORDS 的每一类都铺开；占比分母仍是全部命中题数，因此 0 次
    的类别占比就是 0。

    排序：题数降序；同题数保持词表原顺序（sort 稳定，且显式带上词表下标，
    免得将来换成别的排序实现时 0 的那一整段顺序悄悄变掉）。
    画像里若残留**词表之外**的旧类别（关键词表改版前的数据），也一并列出，
    不静默丢 —— 后台数字对不上时排查看得见比看不见好。
    返回 [(类别, 占比, 题数)]。
    """
    counts = (profile or {}).get('category_counts') or {}
    total = sum(counts.values())
    order = {cat: i for i, cat in enumerate(INTEREST_KEYWORDS)}
    cats = list(INTEREST_KEYWORDS) + [c for c in counts if c not in INTEREST_KEYWORDS]
    rows = [(cat, counts.get(cat, 0)) for cat in cats]
    rows.sort(key=lambda kv: (-kv[1], order.get(kv[0], len(order))))
    return [(cat, n / total if total > 0 else 0.0, n) for cat, n in rows]


def merge_interests(current, profile, alpha=0.7):
    """把「当前消息的兴趣」与「该用户的长期画像」加权融合。

    alpha 是当前消息的权重：即时意图主导（用户临时问「有什么好吃的」就该答美食），
    长期画像只提供一个 1-alpha 的底噪，让推荐不偏离这个人一贯的偏好。

    返回 [(类别, 分数)] 按分数降序 —— 与 detect_interests 的返回结构一致，
    调用方可以直接接 get_recommendations。画像不够格时原样返回 current。
    """
    if not has_profile(profile):
        return list(current or [])

    long_term = dict(interest_weights(profile))
    if not long_term:
        return list(current or [])

    merged = {}
    for cat, score in (current or []):
        merged[cat] = merged.get(cat, 0.0) + alpha * score
    for cat, weight in long_term.items():
        merged[cat] = merged.get(cat, 0.0) + (1 - alpha) * weight

    return sorted(merged.items(), key=lambda kv: kv[1], reverse=True)


# ------------------------------------------------------------------
# 注入对话
# ------------------------------------------------------------------

def build_profile_prompt(profile):
    """生成注入 system prompt 的「长期兴趣画像」片段；不够格时返回空串。

    两三道题还谈不上「长期兴趣」，硬注入只会让模型瞎猜，所以设了样本门槛。
    """
    if not has_profile(profile):
        return ''

    weights = interest_weights(profile)[:TOP_CATEGORIES]
    if not weights:
        return ''

    cats = '、'.join(f'{cat}({pct:.0%})' for cat, pct in weights)
    lines = [
        '【该游客的长期兴趣画像】',
        f'历史累计提问 {profile.get("question_count", 0)} 次，兴趣集中在：{cats}。',
    ]
    summary = (profile.get('summary') or '').strip()
    if summary:
        lines.append(summary)
    lines.append('请在回答当前问题的前提下，适当结合上述长期兴趣展开。')
    return '\n'.join(lines)


# ------------------------------------------------------------------
# 千问总结
# ------------------------------------------------------------------

def needs_summary(profile, every=SUMMARY_EVERY):
    """离上次总结够不够 N 题。"""
    if not has_profile(profile):
        return False
    n = profile.get('question_count', 0)
    return n - profile.get('summary_at_count', 0) >= every


def maybe_summarize(username, llm, every=SUMMARY_EVERY, force=False):
    """每积累 N 题，调一次千问把提问记录总结成一句自然语言画像。返回是否更新了。

    这是本模块唯一的外部调用，也是最容易失败的一步（无网络 / 额度不足 /
    模型名失效）。因此整个函数**吞掉所有异常，只打日志**：总结失败绝不能
    影响对话主流程。关键词画像照常更新，summary 保留上一次的旧值，
    所以即使千问一直失败，画像也不是空的。
    """
    if not username or llm is None:
        return False

    profile = _load_all().get(username)
    if not profile:
        return False
    if not force and not needs_summary(profile, every):
        return False

    questions = profile.get('recent_questions') or []
    if not questions:
        return False

    cats = '、'.join(f'{c}({p:.0%})' for c, p in interest_weights(profile)[:TOP_CATEGORIES])
    prompt = (
        '下面是一位景区智能导游的游客历史提问记录。请用一两句话概括这位游客的'
        '兴趣偏好和关注重点。直接输出画像描述本身，不要复述问题、不要加标题。\n\n'
        f'关键词统计出的兴趣分布：{cats or "暂不明显"}\n'
        f'提问总数：{profile.get("question_count", 0)}\n\n'
        '最近提问：\n' + '\n'.join(f'- {q}' for q in questions[-20:])
    )

    try:
        summary = llm.test(messages=[{'role': 'user', 'content': prompt}],
                           model=PROFILE_MODEL,
                           temperature=0.5, top_p=0.8, max_tokens=150)
        summary = (summary or '').strip()
        if not summary:
            return False
    except Exception as e:
        print(f'[画像] 千问总结失败（不影响对话）: {e}')
        return False

    # 重新读一次再写：总结这几秒里用户可能又问了新问题，
    # 直接写回开头那份旧快照会把那些累加结果覆盖掉。
    with _w_lock:
        profiles = _load_all()
        profile = profiles.get(username)
        if not profile:
            return False
        profile['summary'] = summary[:300]
        profile['summary_at_count'] = profile.get('question_count', 0)
        profile['updated_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        profiles[username] = profile
        _save_all(profiles)
    print(f'[画像] 已更新 {username} 的画像总结（{len(summary)} 字）')
    return True


# ------------------------------------------------------------------
# 管理后台
# ------------------------------------------------------------------

def list_profiles(usernames=None):
    """后台列表用：所有用户的画像摘要，按提问次数降序。

    usernames 非空时只返回其中的用户 —— 后台传 list_users() 的结果进来，
    这样被封禁/已删除用户的僵尸画像不会出现在界面上。
    """
    rows = []
    for username, profile in _load_all().items():
        if usernames is not None and username not in usernames:
            continue
        weights = interest_weights(profile)
        rows.append({
            'username': username,
            'question_count': profile.get('question_count', 0),
            'top_interests': '、'.join(c for c, _ in weights[:TOP_CATEGORIES]) or '—',
            'updated_at': profile.get('updated_at', '') or '—',
            'summary': profile.get('summary', ''),
        })
    rows.sort(key=lambda r: r['question_count'], reverse=True)
    return rows


def clear_profile(username):
    """删除某个用户的画像，返回是否真的删掉了东西（隐私出口）。"""
    if not username:
        return False
    with _w_lock:
        profiles = _load_all()
        if username not in profiles:
            return False
        del profiles[username]
        _save_all(profiles)
    return True
