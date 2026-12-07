"""Shared half-star scores for submission, editing, aggregation and display."""
import math
from html import escape

SCORES = tuple(n / 2 for n in range(1, 11))
SCORE_KEYS = tuple(f'{score:g}' for score in SCORES)
RATING_MESSAGE = '请先选择评分（0.5～5 分，每半星 0.5 分）。'


def normalize_rating(value):
    if isinstance(value, bool) or value is None:
        raise ValueError(RATING_MESSAGE)
    try:
        score = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(RATING_MESSAGE) from exc
    if not math.isfinite(score) or score not in SCORES:
        raise ValueError(RATING_MESSAGE)
    return int(score) if score.is_integer() else score


def valid_rating(value):
    return type(value) in (int, float) and value in SCORES


def rating_distribution(ratings):
    return {key: ratings.count(score) for key, score in zip(SCORE_KEYS, SCORES)}


def stars_html(value):
    """Five read-only stars; averages may fill a fraction of a star."""
    score = max(0, min(5, float(value or 0)))
    stars = ''.join(
        '<span class="rating-star-glyph" aria-hidden="true">☆'
        f'<span style="width:{max(0, min(1, score - index)) * 100:g}%">★</span></span>'
        for index in range(5))
    return f'<span class="rating-stars" role="img" aria-label="{escape(f"{score:g} / 5 分")}">{stars}</span>'


def stars_text(value):
    score = max(0, min(5, float(value or 0)))
    full = int(score)
    half = 1 if score - full >= 0.5 else 0
    return '★' * full + '⯨' * half + '☆' * (5 - full - half) + f' {score:g}/5'


def build_star_rating(label, *, elem_id=None, value=None):
    """Keep Gradio's native numeric Radio as the single form value."""
    import gradio as gr
    return gr.Radio(list(SCORES), value=value, label=label, interactive=True,
                    elem_id=elem_id, elem_classes='star-rating', min_width=260)
