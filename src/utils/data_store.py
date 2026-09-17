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
from datetime import datetime, date, timedelta
from threading import Lock

# 关键词表全项目只有 recommendation.py 那一份，这里不另建
from src.utils.recommendation import VISITOR_PROFILE_DIMS, match_keywords


DATA_DIR = os.path.join(os.path.dirname(__file__), '..', '..', 'data')

_w_lock = Lock()

# ------------------------------------------------------------------
# 基础读写
# ------------------------------------------------------------------

def _ensure_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def _load_json(filename):
    path = os.path.join(DATA_DIR, filename)
    if not os.path.exists(path):
        return []
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return []


def _save_json(filename, data):
    _ensure_dir()
    path = os.path.join(DATA_DIR, filename)
    with _w_lock:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)


def _append_json(filename, record):
    data = _load_json(filename)
    data.append(record)
    _save_json(filename, data)


# ------------------------------------------------------------------
# 会话日志
# ------------------------------------------------------------------

def log_chat(user_message: str, assistant_reply: str,
             model: str = '', voice: str = '', kb_used: bool = False,
             status: str = 'ok', error: str = '',
             duration_ms: int = 0, username: str = '') -> str:
    """记录一次对话，返回 log_id。

    username 为空串表示无法归属（未登录，或服务端被绕过调用）。
    """
    log_id = uuid.uuid4().hex[:12]
    record = {
        'id': log_id,
        'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'date': str(date.today()),
        'username': username or '',
        'user_message': user_message[:500],
        'assistant_reply': assistant_reply[:500],
        'model': model,
        'voice': voice,
        'kb_used': kb_used,
        'status': status,
        'error': error[:200],
        'duration_ms': duration_ms,
    }
    _append_json('chat_logs.json', record)
    return log_id


def count_chat_logs(days: int = 7):
    """获取最近 N 天的聊天记录总数"""
    logs = _load_json('chat_logs.json')
    cutoff = str(date.today() - timedelta(days=days)) if days > 0 else None
    if cutoff:
        logs = [l for l in logs if l.get('date', '') >= cutoff]
    return len(logs)


def get_chat_logs(days: int = 7, offset: int = 0, count: int = 15):
    """获取最近 N 天的聊天记录（分页）"""
    logs = _load_json('chat_logs.json')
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
    with_kb = sum(1 for l in logs if l.get('kb_used'))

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
        'total': total, 'today': today, 'errors': errors, 'with_kb': with_kb,
        'daily_trend': trend, 'top_questions': top_questions,
    }


# ------------------------------------------------------------------
# 游客反馈
# ------------------------------------------------------------------

def save_feedback(chat_log_id: str, rating: int, comment: str = ''):
    """保存一条反馈"""
    record = {
        'id': uuid.uuid4().hex[:8],
        'chat_log_id': chat_log_id,
        'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'rating': rating,
        'comment': comment[:500],
    }
    _append_json('feedback.json', record)
    return record['id']


def count_feedback(days: int = 30):
    """获取最近 N 天的反馈总数"""
    items = _load_json('feedback.json')
    cutoff = str(date.today() - timedelta(days=days)) if days > 0 else None
    if cutoff:
        items = [f for f in items if f.get('timestamp', '')[:10] >= cutoff]
    return len(items)


def get_feedback(days: int = 30, offset: int = 0, count: int = 12):
    """获取最近 N 天的反馈（分页）"""
    items = _load_json('feedback.json')
    cutoff = str(date.today() - timedelta(days=days)) if days > 0 else None
    if cutoff:
        items = [f for f in items if f.get('timestamp', '')[:10] >= cutoff]
    items.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
    return items[offset:offset + count]


def get_feedback_stats():
    """反馈统计"""
    items = _load_json('feedback.json')
    if not items:
        return {'count': 0, 'avg_rating': 0, 'distribution': {}}

    ratings = [f['rating'] for f in items]
    avg = sum(ratings) / len(ratings)
    dist = {}
    for r in range(1, 6):
        dist[str(r)] = ratings.count(r)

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
        'kb_usage': stats['with_kb'],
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
        path = os.path.join(DATA_DIR, f)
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

def get_visitor_profile(days: int = 30):
    """根据对话记录分析游客画像，返回多维度偏好统计"""
    logs = _load_json('chat_logs.json')
    cutoff = str(date.today() - timedelta(days=days)) if days > 0 else None
    if cutoff:
        logs = [l for l in logs if l.get('date', '') >= cutoff]

    total_users = len(set(l.get('username') for l in logs if l.get('username')))  # 去重估算

    results = {}
    for dim_name, table in VISITOR_PROFILE_DIMS:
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

_FEEDBACK_ATTRACTIONS = {
    "灵山大佛": ["大佛", "佛", "青铜", "佛像", "抱佛脚"],
    "灵山梵宫": ["梵宫", "艺术", "吉祥颂", "琉璃", "木雕"],
    "九龙灌浴": ["九龙", "灌浴", "喷泉", "诞生"],
    "五印坛城": ["坛城", "藏传", "转经", "经筒"],
    "祥符禅寺": ["禅寺", "古刹", "玄奘", "撞钟", "银杏", "古井"],
    "佛手广场": ["佛手", "天下第一掌", "弥勒"],
    "门票价格": ["门票", "价格", "票价", "贵", "便宜", "值不值"],
    "餐饮服务": ["素斋", "吃饭", "餐厅", "好吃", "餐饮", "食物", "饮料"],
}


def get_feedback_analysis(days: int = 30):
    """汇聚分析反馈数据：趋势 + 评分维度 + 关键词归类"""
    items = _load_json('feedback.json')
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
    dist = {}
    for r in range(1, 6):
        dist[str(r)] = ratings.count(r)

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
    for attr, keywords in _FEEDBACK_ATTRACTIONS.items():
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
