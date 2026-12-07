"""
数据存储模块 — JSON 持久化，无需额外数据库依赖。

存储结构:
  data/chat_logs.json   — 每次对话记录
  data/feedback.json    — 游客反馈
  data/daily_stats.json — 每日运营统计
"""

import os
import json
import time
import uuid
import re
from datetime import datetime, date, timedelta
from threading import RLock
from src.utils.scenic_sites import scoped_path, active_id
from src.utils.ratings import normalize_rating, valid_rating, rating_distribution

# 关键词表全项目只有 recommendation.py 那一份，这里不另建
from src.utils.recommendation import VISITOR_PROFILE_DIMS, match_keywords


DATA_DIR = os.path.join(os.path.dirname(__file__), '..', '..', 'data')

_w_lock = RLock()

# ------------------------------------------------------------------
# 基础读写
# ------------------------------------------------------------------

def _ensure_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def _load_json(filename):
    path = str(scoped_path(os.path.join(DATA_DIR, filename)))
    if not os.path.exists(path):
        return []
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return []


def _save_json(filename, data):
    _ensure_dir()
    path = str(scoped_path(os.path.join(DATA_DIR, filename)))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with _w_lock:
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(path + '.tmp', path)
    if filename == 'visitor_reviews.json':
        from src.utils.review_events import published_data_changed
        published_data_changed()


def _append_json(filename, record):
    with _w_lock:
        data = _load_json(filename)
        data.append(record)
        _save_json(filename, data)


# ------------------------------------------------------------------
# 会话日志
# ------------------------------------------------------------------

def log_chat(user_message: str, assistant_reply: str,
             model: str = '', voice: str = '',
             status: str = 'ok', error: str = '',
             llm_ms: int = 0, tts_ms: int = 0, username: str = '',
             images=None, spot: str = '', *, user_id: str = '', scenic_name: str = '') -> str:
    """记录一次对话，返回 log_id。

    username 为空串表示无法归属（未登录，或服务端被绕过调用）。

    ── 耗时字段：2026-09-27 拆过，别退回单个 duration_ms ──────────────────
    原来只有一个 `duration_ms`，名字听着像「这一轮总共花了多久」，实际它是在
    **TTS 之前**结算的（app_sadtalker 的 log_chat 调用点在 TTS 与视频渲染**之前**），
    所以它只等于「LLM + 看图」那一段。而本项目自己实测的两段大头都在它外面：
    TTS 约 0.226 秒/字、视频渲染约 0.42 + 0.93×音频时长 —— 一条 300 字的回答，
    真正让游客等待的是后面这两段，却一毫秒都没进这个数。照它做一个「平均响应
    时间」指标卡，是系统性漏掉耗时最大的部分，评委拿秒表一量当场对不上。

    现在拆成三条，各自只装自己那段：
      · llm_ms  —— 出题到拿到文字（含多模态）；log_chat 时就有值
      · tts_ms  —— 语音合成；log_chat 时就有值
      · render_ms / total_ms —— 视频渲染 + 三段合计；**渲染发生在另一个 handler 里**
        （render_video_handler，游客按了「生成视频」之后），所以这两条在 log_chat
        时写不了，留 None，随后由 update_chat_log() 回填。
    老记录里的 `duration_ms` 保持原样不动 —— 它的口径 = 现在的 llm_ms，
    但**不要**在新代码里读它，也别把两者混在一个求平均的池子里。

    另两个字段是 2026-09-25 加的，给后台「对话日志」用（原「运营数据」板块
    2026-09-29 撤掉，它的汇总表并进了「对话日志」的「运营概况」）：
      · images —— 游客本轮上传的图片**绝对路径**列表（data/uploads/... 下的持久副本；
        存绝对路径是因为后台画廊要直接 isfile() 判存在，而这份日志只在本机读）。
        ⚠️ 只存路径，**绝不存 base64**：chat_logs.json 是全量读写的
        （见 _append_json：load + append + save），塞图进去会让这个文件
        每轮都被完整重写一遍、几十兆起步，迟早写崩。
      · spot —— 本轮自动配图命中的景点名（没配图就是空串）。它是「配图覆盖率」
        唯一可统计的来源：在这之前配图是否命中既不进日志也不进画像。

    ⚠️ 原来的 `kb_used` 字段 2026-09-27 删掉了。它自 2026-09-16 移除 RAG 之后
    就被调用点**写死成 False**，后台「知识库命中」那一列因此恒显 0 却照常渲染 ——
    是一个「指标在、数据假」的样板。没有检索就没有命中判定，这个字段不该存在。
    """
    # 纯「你好」不进入对话记录及分析；带有实际问题或图片的消息仍正常记录。
    if is_greeting_only(user_message) and not images:
        return ''
    log_id = uuid.uuid4().hex[:12]
    imgs = [p for p in (images or []) if isinstance(p, str)]
    record = {
        'id': log_id,
        'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'date': str(date.today()),
        'username': username or '',
        'user_id': user_id,
        'scenic_name': scenic_name,
        'scenic_id': active_id(),
        # Frontend history needs the complete conversation; UI summaries truncate separately.
        'user_message': user_message,
        'assistant_reply': assistant_reply,
        'model': model,
        'voice': voice,
        'status': status,
        'error': error[:200],
        'llm_ms': llm_ms,
        'tts_ms': tts_ms,
        'render_ms': None,      # 由 update_chat_log() 在渲染结束后回填
        'total_ms': None,       # 同上
        'images': imgs,
        'image_count': len(imgs),
        'spot': spot or '',
    }
    _append_json('chat_logs.json', record)
    return log_id


def is_greeting_only(text):
    return re.sub(r'[\s，。！？,.!?~～]+', '', str(text or '')) == '你好'


def update_chat_log(log_id: str, **fields) -> bool:
    """按 id 回填一条已写的日志，返回是否找到。

    存在的理由只有一个：**视频渲染在另一个 handler 里**。chat_handler 写完日志就
    返回了（TTS 之后就把语音和 payload 交给前端），渲染是游客按「生成数字人视频」
    才开始、几十秒后才结束的，那时 log_chat 早就返回了。没有这个回填口，
    render_ms 永远没地方写，而「平均响应时间」就永远是错的。

    传进来的字段名必须已经在 log_chat 的 record 里（render_ms / total_ms）。
    找不到 id 就返回 False —— 不抛：渲染可能发生在应用重启之后，那时这条日志
    属于上一个进程，丢掉它是正常的，不该让一个统计动作把渲染结果带崩。
    """
    if not log_id:
        return False
    with _w_lock:
        logs = _load_json('chat_logs.json')
        for rec in logs:
            if rec.get('id') == log_id:
                rec.update(fields)
                _save_json('chat_logs.json', logs)
                return True
        return False


def backfill_render_ms(log_id: str, render_ms: int) -> bool:
    """回填视频渲染耗时，并据此结算这一轮的总耗时。

    total = llm_ms + tts_ms + render_ms。三段分散在三处结算，只有走到这里才第一次
    凑齐：llm_ms 在拿到文字时、tts_ms 在语音合成后、render_ms 在渲染结束。
    **缺任何一段就不写 total_ms**（留 None），绝不拿部分和冒充总耗时 ——
    那正是修复前的状态：一个名叫 duration_ms 的字段，实际只有 llm 那一段。
    """
    if not log_id or not render_ms:
        return False
    with _w_lock:
        logs = _load_json('chat_logs.json')
        for rec in logs:
            if rec.get('id') == log_id:
                rec['render_ms'] = int(render_ms)
                parts = [rec.get('llm_ms'), rec.get('tts_ms'), rec['render_ms']]
                if all(isinstance(p, (int, float)) for p in parts):
                    rec['total_ms'] = int(sum(parts))
                _save_json('chat_logs.json', logs)
                return True
        return False


def count_chat_logs(days: int = 7, *, date_range=None):
    """获取最近 N 天的聊天记录总数"""
    logs = _load_json('chat_logs.json')
    if date_range is not None:
        from src.utils.time_dimension import filter_dates
        logs = filter_dates(logs, *date_range, field='timestamp')
    else:
        cutoff = str(date.today() - timedelta(days=days)) if days > 0 else None
        if cutoff:
            logs = [l for l in logs if l.get('date', '') >= cutoff]
    return len(logs)


def get_chat_logs(days: int = 7, offset: int = 0, count: int = 15, *, date_range=None):
    """获取最近 N 天的聊天记录（分页）"""
    logs = _load_json('chat_logs.json')
    if date_range is not None:
        from src.utils.time_dimension import filter_dates
        logs = filter_dates(logs, *date_range, field='timestamp')
    else:
        cutoff = str(date.today() - timedelta(days=days)) if days > 0 else None
        if cutoff:
            logs = [l for l in logs if l.get('date', '') >= cutoff]
    # 按时间倒序
    logs.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
    return logs[offset:offset + count]


def get_chat_stats():
    """返回聊天统计数据"""
    logs = _load_json('chat_logs.json')
    today_str = str(date.today())

    total = len(logs)
    today = sum(1 for l in logs if l.get('date') == today_str)
    errors = sum(1 for l in logs if l.get('status') != 'ok')
    # 2026-09-25：「带图提问」（游客传了图）与「配图命中」（数字人自动配了景点照片）
    # 两个计数。老记录没有这两个字段，用 .get 兜底，不会因为历史数据报错。
    with_image = sum(1 for l in logs if l.get('image_count'))
    with_illustration = sum(1 for l in logs if l.get('spot'))

    # 耗时均值。**只统计「有这个字段」的记录**，不把缺字段的当 0 ——
    # 老记录的 duration_ms 口径不同（= 现在的 llm_ms，且没有渲染那段），
    # 混进来会把均值压低，得到一个谁也不信的漂亮数字。
    # render_ms / total_ms 只对「按过生成视频」的回答有值，所以它的样本数远小于
    # total，界面上必须把样本数一起显示出来，否则「平均 12 秒」会被误读成全站平均。
    def _avg(key):
        vals = [l[key] for l in logs if isinstance(l.get(key), (int, float))]
        return round(sum(vals) / len(vals)) if vals else 0

    llm_n = sum(1 for l in logs if isinstance(l.get('llm_ms'), (int, float)))
    render_n = sum(1 for l in logs if isinstance(l.get('render_ms'), (int, float)))
    total_n = sum(1 for l in logs if isinstance(l.get('total_ms'), (int, float)))

    # 每日趋势 (最近 30 天)
    by_date = {}
    for l in logs:
        d = l.get('date', '')
        by_date[d] = by_date.get(d, 0) + 1
    trend = [{'date': d, 'count': c} for d, c in
             sorted(by_date.items(), reverse=True)[:30]]
    trend.reverse()

    # 热门提问 (top 10)
    from collections import Counter
    questions = Counter(l.get('user_message', '')[:30] for l in logs if l.get('user_message'))
    top_questions = [{'q': q, 'n': n} for q, n in questions.most_common(10)]

    return {
        'total': total, 'today': today, 'errors': errors,
        'with_image': with_image, 'with_illustration': with_illustration,
        'avg_llm_ms': _avg('llm_ms'), 'llm_samples': llm_n,
        'avg_render_ms': _avg('render_ms'), 'render_samples': render_n,
        'avg_total_ms': _avg('total_ms'), 'total_samples': total_n,
        'daily_trend': trend, 'top_questions': top_questions,
    }


# ------------------------------------------------------------------
# 游客反馈
# ------------------------------------------------------------------

def save_feedback(chat_log_id: str, rating: float, comment: str = '',
                  username: str = '', public: bool = False, *, spot: str = '', user_id: str = '', scenic_name: str = '',
                  review_id: str = '', moderation_id: str = '', has_image: bool = False):
    """保存一条反馈。spot 是这条评论针对的景点名，空串表示全站。

    设成 keyword-only（那个 *）是为了不动现有三个调用点的位置参数：
    后台使用反馈、public_reviews.publish_review、以及测试。
    这是内部持久化函数；在线发布统一经过 review_moderation.submit_comment。
    review_id/moderation_id 由审核服务传入，支持人工复核失败重试时幂等发布。
    """
    rating = normalize_rating(rating)
    comment = (comment or '').strip()
    if public and (not username or not comment or len(comment) > 500):
        raise ValueError('请登录并填写 1～500 字的评论')
    record = {
        'id': review_id or uuid.uuid4().hex[:8],
        'chat_log_id': chat_log_id,
        'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'rating': rating,
        'comment': comment[:500],
        'username': username,
        'user_id': user_id,
        'scenic_name': scenic_name,
        'scenic_id': active_id(),
        'public': public,
        'spot': (spot or '').strip(),
    }
    if public:
        record.update(source='visitor_comment_area', kind='spot' if record['spot'] else 'scenic')
        if moderation_id:
            record['moderation_id'] = moderation_id
        if has_image:
            record['has_image'] = True
    else:
        record.update(source='guide_usage_suggestion', public=False)
    _append_json('visitor_reviews.json' if public else 'feedback.json', record)
    return record['id']


def get_public_feedback(spot: str = ''):
    """独立评论库：空 spot 只返回景区评价，非空只返回该景点的评论。

    产品建议保存在 feedback.json，永不通过这里公开。
    """
    items = [item for item in _load_json('visitor_reviews.json')
             if item.get('public') and item.get('source') == 'visitor_comment_area'
             and (item.get('spot') or '') == (spot or '')]
    return sorted(items, key=lambda row: (row.get('timestamp', ''), row.get('id', '')), reverse=True)


def get_feedback_detail(feedback_id):
    return next((f for f in _load_json('visitor_reviews.json') if f['id'] == feedback_id
                 and f.get('public') and f.get('source') == 'visitor_comment_area'), None)


def get_spot_feedback_summary(spot):
    """仅汇总游客在该景点评论区发布的评分，产品建议不参与计算。"""
    spot = (spot or '').strip()
    if not spot:
        return None

    def _rating(rec):
        r = rec.get('rating')
        return r if valid_rating(r) else None

    reviews = get_public_feedback(spot)
    ratings = [r for r in (_rating(f) for f in reviews) if r is not None]
    return {
        'spot': spot,
        'total': len(ratings),
        'avg': round(sum(ratings) / len(ratings), 2) if ratings else 0.0,
        'review_count': len(reviews),
        'rating_count': 0,  # 保留返回契约；产品建议永不计入景点评分。
        'distribution': rating_distribution(ratings),
    }


def vote_feedback(feedback_id, username, vote):
    """每人一票；重复点击取消，选择另一方向则切换。"""
    if not username:
        raise ValueError('请先登录后再评价')
    if vote not in ('up', 'down'):
        raise ValueError('无效的评价')
    with _w_lock:
        items = _load_json('visitor_reviews.json')
        record = next((f for f in items if f['id'] == feedback_id and f.get('public')
                       and f.get('source') == 'visitor_comment_area'), None)
        if record is None:
            raise ValueError('该评论已不存在，请刷新')
        votes = record.setdefault('votes', {})
        if votes.get(username) == vote:
            del votes[username]
        else:
            votes[username] = vote
        _save_json('visitor_reviews.json', items)
        return record


def reply_feedback(feedback_id, username, comment):
    if not username:
        raise ValueError('请先登录后再回复')
    comment = (comment or '').strip()
    if not comment or len(comment) > 500:
        raise ValueError('回复请输入 1～500 个字符')
    with _w_lock:
        items = _load_json('visitor_reviews.json')
        record = next((f for f in items if f['id'] == feedback_id and f.get('public')
                       and f.get('source') == 'visitor_comment_area'), None)
        if record is None:
            raise ValueError('该评论已不存在，请刷新')
        record.setdefault('replies', []).append({
            'id': uuid.uuid4().hex, 'username': username, 'comment': comment,
            'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        })
        _save_json('visitor_reviews.json', items)
        return record


def count_feedback(days: int = 30, *, date_range=None):
    """获取最近 N 天的反馈总数"""
    items = _load_json('feedback.json')
    if date_range is not None:
        from src.utils.time_dimension import filter_dates
        items = filter_dates(items, *date_range, field='timestamp')
    else:
        cutoff = str(date.today() - timedelta(days=days)) if days > 0 else None
        if cutoff:
            items = [f for f in items if f.get('timestamp', '')[:10] >= cutoff]
    return len(items)


def get_feedback(days: int = 30, offset: int = 0, count: int = 12, *, date_range=None):
    """获取最近 N 天的反馈（分页）"""
    items = _load_json('feedback.json')
    if date_range is not None:
        from src.utils.time_dimension import filter_dates
        items = filter_dates(items, *date_range, field='timestamp')
    else:
        cutoff = str(date.today() - timedelta(days=days)) if days > 0 else None
        if cutoff:
            items = [f for f in items if f.get('timestamp', '')[:10] >= cutoff]
    items.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
    return items[offset:offset + count]


def get_feedback_stats(*, date_range=None):
    """反馈统计"""
    items = _load_json('feedback.json')
    if date_range is not None:
        from src.utils.time_dimension import filter_dates
        items = filter_dates(items, *date_range, field='timestamp')
    if not items:
        return {'count': 0, 'avg_rating': 0, 'distribution': {}}

    ratings = [f['rating'] for f in items]
    avg = sum(ratings) / len(ratings)
    dist = rating_distribution(ratings)

    return {
        'count': len(items),
        'avg_rating': round(avg, 2),
        'distribution': dist,
    }


# ------------------------------------------------------------------
# 每日统计 (聚合)
# ------------------------------------------------------------------

def log_daily_stat():
    """记录当日聚合统计（建议每天调用一次）"""
    stats = get_chat_stats()
    record = {
        'date': str(date.today()),
        'chat_count': stats['today'],
        'total_chats': stats['total'],
        'error_count': stats['errors'],
        # kb_usage 2026-09-27 删：RAG 移除后它恒为 0（见 log_chat 的说明）
        'avg_llm_ms': stats['avg_llm_ms'],
        'avg_total_ms': stats['avg_total_ms'],
        'feedback_count': get_feedback_stats()['count'],
    }
    existing = _load_json('daily_stats.json')
    # replace today if exists
    existing = [e for e in existing if e.get('date') != record['date']]
    existing.append(record)
    existing.sort(key=lambda x: x.get('date', ''), reverse=True)
    _save_json('daily_stats.json', existing)


def get_daily_stats(days: int = 30):
    """获取每日统计"""
    stats = _load_json('daily_stats.json')
    return stats[:days]


# ------------------------------------------------------------------
# 清理
# ------------------------------------------------------------------

def clear_all():
    """清空所有数据"""
    for f in ['chat_logs.json', 'feedback.json', 'daily_stats.json']:
        path = str(scoped_path(os.path.join(DATA_DIR, f)))
        if os.path.exists(path):
            os.remove(path)


# ------------------------------------------------------------------
# 游客画像分析（全体游客、按天聚合）
#
# 关键词表在 recommendation.py，这里只负责按维度统计。
# 曾经这里有一张自己的 _VISITOR_PROFILE_DICT，与 recommendation.INTEREST_KEYWORDS
# 高度重叠却换了套标签（同一个「建筑艺术」两边词表还不一样），导致同一个游客在
# 「对话日志 → 多维度游客画像」和「用户画像」两个面板里看到的类别名对不上、
# 数字也对不上，而且没人能说清哪个对。现已合并为同一份表。
# ------------------------------------------------------------------

def get_visitor_profile(days: int = 30, *, date_range=None):
    """根据对话记录分析游客画像，区间包含首尾日；保留旧调用兼容。"""
    logs = _load_json('chat_logs.json')
    if date_range is not None:
        from src.utils.time_dimension import filter_dates
        # 兼容仅保存 date 字段的旧日志，统计内容仍使用原始记录。
        logs = filter_dates([dict(row, _profile_date=row.get('timestamp') or row.get('date'))
                             for row in logs], *date_range, field='_profile_date')
    else:
        cutoff = str(date.today() - timedelta(days=days)) if days > 0 else None
        if cutoff:
            logs = [l for l in logs if l.get('date', '') >= cutoff]

    total_users = len(set(l.get('username') for l in logs if l.get('username')))  # 去重估算

    results = {}
    from src.utils.scenic_sites import is_legacy, managed_content
    from src.utils.recommendation import current_attraction_keywords
    dimensions = [(label, current_attraction_keywords() if label == '景点偏好' and (not is_legacy() or managed_content()) else table)
                  for label, table in VISITOR_PROFILE_DIMS]
    for dim_name, table in dimensions:
        counts = {}
        for log in logs:
            # match_keywords 返回的是「命中了哪些标签」，所以一条日志里
            # 同一标签最多计 1 次 —— 与长期画像「一题一类只计一次」口径一致
            for label in match_keywords(log.get('user_message', ''), table):
                counts[label] = counts.get(label, 0) + 1
        # 未命中的标签也保留（计数 0），后台照旧把它们画成空热度条 ——
        # 「这一类一条都没有」本身就是信息
        dim_result = [{"label": label, "count": counts.get(label, 0)} for label in table]
        dim_result.sort(key=lambda x: x['count'], reverse=True)
        results[dim_name] = dim_result

    return {
        "total_analyzed": len(logs),
        "estimated_users": total_users,
        "profile": results,
    }


# ------------------------------------------------------------------
# 反馈汇聚分析
# ------------------------------------------------------------------

# 反馈情绪/诉求关键词
_FEEDBACK_TOPICS = {
    "讲解质量": ["讲解", "回答", "回复", "答案", "准确", "详细", "简单", "清楚", "含糊", "听不懂"],
    "响应速度": ["慢", "快", "速度", "等待", "等太久", "响应", "卡", "流畅", "加载"],
    "界面体验": ["界面", "页面", "按钮", "操作", "好用", "难用", "复杂", "方便", "设计"],
    "数字人形象": ["形象", "画面", "视频", "动画", "人脸", "口型", "声音", "表情", "好看", "丑"],
    "语音音色": ["声音", "语音", "音色", "语速", "读", "念", "发音", "音量", "不清晰"],
    "知识内容": ["内容", "知识", "信息", "景点", "介绍", "历史", "详细", "丰富", "太少", "不全"],
    "功能建议": ["建议", "希望", "增加", "添加", "功能", "能不能", "要是", "优化"],
    "投诉抱怨": ["差", "不好", "失望", "没用", "骗人", "垃圾", "投诉", "退", "坑"],
    "赞美表扬": ["好", "棒", "赞", "不错", "喜欢", "厉害", "方便", "感谢", "加油"],
}

# ⚠️★ 这是全项目**第三份**景点关键词表，与 recommendation.ATTRACTION_KEYWORDS
# 和 scenic_map.html 里那份副本三足鼎立。它不 import、不注入、不参与
# VISITOR_PROFILE_DIMS —— **没有任何机制会让它跟着另外两份走**。改景点名时
# 漏掉这一张，后台「反馈分析 → 景点关联」会一直显示旧景点名，而且是永久性的，
# 没有任何报错。历史上它就掉过一次队（上一座景区时期，键名还写着「佛手广场」，
# 而权威源早已改名「天下第一掌」，同一批评论在两个后台面板里显示成两个景点）。
# 换景区时请把这里和 recommendation.py 的 ATTRACTION_KEYWORDS 一起改。
#
# ⚠️ 本表**不受 recommendation.MIN_KEYWORD_LEN 保护** —— 见 get_feedback_analysis
# 里的 `if kw in comment`，裸子串匹配，没有长度检查。上一版这里写着单字 "佛"，
# 而万佛寺的评论几乎条条含「佛」字，那样会让「大雄宝殿」永远赢过别的景点。
# 所以：**本表一律不得出现单字词，也不得出现「万佛」「万佛寺」「佛寺」「寺」**，
# 否则寺名本身就会命中，归类彻底失真。
#
# 本表比 ATTRACTION_KEYWORDS 多两条**非景点**标签（门票价格 / 餐饮服务）——
# 这是它与权威源刻意的差异，不是遗漏。它统计的是「评论在抱怨什么」，
# 服务和票价也是要被统计的一类，别为了「对齐」把这两条抹掉。
_FEEDBACK_ATTRACTIONS = {
    "山门": ["山门", "入口"],
    "放生池·观音岛": ["放生池", "观音岛", "锦鲤", "喂鱼"],
    "天王殿": ["天王殿", "弥勒", "红墙", "拱桥"],
    "大雄宝殿": ["大雄宝殿", "七如来", "龙柱", "清明上河图"],
    # 顺序同样照抄素材文档 4.2 的路线顺序（与 recommendation / 地图一致）。
    # 词条内容与本表刻意保留的差异无关，见上方说明；这里只说键名顺序 ——
    # 顺序只影响同票数时的展示先后，跟着权威表走能省掉一次「怎么不一样」的排查。
    "五观堂·万缘斋": ["五观堂", "万缘斋", "素斋", "自助餐"],
    # 万佛殿 2026-09-23 从本表删除（已不在景点表里，留着会在后台显示一个不存在的
    # 景点名 —— 正是上面说的「掉队」的病征，只是这次是主动改的）。
    "石松古寺": ["石松寺", "法真松碑", "天石和尚", "龙爪松"],
    "入不二门牌坊": ["入不二门", "牌坊", "不二法门"],
    # ↓ 8 个 2026-09-23 新增景点。词条与权威源一样取窄（多数就一个名字）：
    #   本表是裸子串匹配，"素食"、"客堂"、"讲堂" 这类泛词会让一条泛泛的评论
    #   同时落进好几个景点，后台的「景点关联」排行就没了区分度。
    #   ⚠️ 上客堂 / 尊客堂 刻意**不共用**「客堂」，理由同 recommendation.py。
    "罗汉园": ["罗汉园"],
    "弘法楼": ["弘法楼"],
    "上客堂": ["上客堂"],
    "尊客堂": ["尊客堂"],
    "迎宾楼": ["迎宾楼"],
    "万福讲堂": ["万福讲堂"],
    "中医慈善堂": ["中医慈善堂", "慈善堂"],
    "素食餐厅": ["素食餐厅", "素食"],
    # ⚠️ 这里原本写作 "贵" —— 单字，且不受 MIN_KEYWORD_LEN 保护（见上方说明）。
    # 它会把「宝贵」「贵州」「贵重」全部算成在抱怨票价。改成两字词。
    "门票价格": ["门票", "价格", "票价", "收费", "太贵", "好贵", "值不值", "划算", "便宜"],
    "餐饮服务": ["素斋", "吃饭", "餐厅", "好吃", "餐饮", "食物", "饮料"],
}


def get_feedback_analysis(days: int = 30, *, date_range=None):
    """汇聚分析反馈数据：趋势 + 评分维度 + 关键词归类"""
    items = _load_json('feedback.json')
    if date_range is not None:
        from src.utils.time_dimension import filter_dates
        items = filter_dates(items, *date_range, field='timestamp')
    else:
        cutoff = str(date.today() - timedelta(days=days)) if days > 0 else None
        if cutoff:
            items = [f for f in items if f.get('timestamp', '')[:10] >= cutoff]

    if not items:
        return {
            "total": 0,
            "avg_rating": 0,
            "trend": [],
            "rating_breakdown": {},
            "top_topics": [],
            "top_attractions": [],
            "keywords": [],
            "pain_points": [],
        }

    items.sort(key=lambda x: x.get('timestamp', ''))

    # 评分统计
    ratings = [f['rating'] for f in items]
    avg = round(sum(ratings) / len(ratings), 2)
    dist = rating_distribution(ratings)

    # 每日趋势
    by_date = {}
    for f in items:
        d = f.get('timestamp', '')[:10]
        if d not in by_date:
            by_date[d] = {"ratings": [], "count": 0}
        by_date[d]["ratings"].append(f['rating'])
        by_date[d]["count"] += 1
    trend = []
    for d, v in sorted(by_date.items()):
        trend.append({
            "date": d,
            "count": v["count"],
            "avg_rating": round(sum(v["ratings"]) / len(v["ratings"]), 2),
        })

    # 话题归类
    topic_hits = {}
    for topic, keywords in _FEEDBACK_TOPICS.items():
        count = 0
        for f in items:
            comment = f.get('comment', '')
            for kw in keywords:
                if kw in comment:
                    count += 1
                    break
        topic_hits[topic] = count
    top_topics = sorted(
        [{"label": k, "count": v} for k, v in topic_hits.items() if v > 0],
        key=lambda x: x["count"], reverse=True
    )

    # 景点关联
    attr_hits = {}
    from src.utils.scenic_sites import is_legacy, managed_content
    from src.utils.recommendation import current_attraction_keywords
    attractions = _FEEDBACK_ATTRACTIONS if is_legacy() and not managed_content() else current_attraction_keywords()
    for attr, keywords in attractions.items():
        count = 0
        for f in items:
            comment = f.get('comment', '')
            for kw in keywords:
                if kw in comment:
                    count += 1
                    break
        attr_hits[attr] = count
    top_attractions = sorted(
        [{"label": k, "count": v} for k, v in attr_hits.items() if v > 0],
        key=lambda x: x["count"], reverse=True
    )

    # 提取高频关键词（所有评论中出现 ≥2 次的 2字+ 中文词）
    import re
    word_freq = {}
    for f in items:
        comment = f.get('comment', '')
        words = re.findall(r'[一-鿿]{2,}', comment)
        for w in words:
            word_freq[w] = word_freq.get(w, 0) + 1
    keywords = sorted(
        [{"word": w, "count": c} for w, c in word_freq.items() if c >= 2],
        key=lambda x: x["count"], reverse=True
    )[:20]

    # 痛点提取（低分评论的评论汇总）
    low_rating_items = [f for f in items if f['rating'] <= 2]
    pain_points = []
    for f in low_rating_items:
        comment = f.get('comment', '').strip()
        if comment:
            pain_points.append({
                "rating": f['rating'],
                "date": f.get('timestamp', '')[:10],
                "comment": comment[:100],
            })
    pain_points.sort(key=lambda x: x['rating'])

    return {
        "total": len(items),
        "avg_rating": avg,
        "trend": trend,
        "rating_breakdown": dist,
        "top_topics": top_topics,
        "top_attractions": top_attractions,
        "keywords": keywords,
        "pain_points": pain_points,
    }
