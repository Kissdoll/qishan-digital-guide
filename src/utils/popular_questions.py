"""Rank actual logged question text by frequency; no fabricated fallback."""
import re
from collections import Counter
from src.utils.data_store import _load_json


def top_questions(limit=3):
    counts, labels = Counter(), {}
    for row in _load_json('chat_logs.json'):
        text = re.sub(r'\s+', ' ', str(row.get('user_message') or '')).strip()
        if not text or text.startswith(('[图片', '【图片', '（图片', '[游客上传')):
            continue
        key = text.casefold()
        counts[key] += 1
        labels.setdefault(key, text)
    return [(labels[k], count) for k, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]
