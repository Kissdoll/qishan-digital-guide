"""公开评论变更通知，复用已验证的活动连接及会话撤销机制。"""
import logging
from html import escape

import gradio as gr
from src.utils.volunteer_events import ActivityHub

HUB = ActivityHub(roles=None, event_filter=lambda kind: kind == 'reviews_changed')


def published_data_changed():
    try:
        HUB.publish('reviews_changed')
    except (OSError, RuntimeError, ValueError):
        # 通知异常不改变已经成功持久化的评论发布结果。
        logging.getLogger(__name__).warning('Public review activity notification unavailable')


def build_review_activity(user_state):
    config = gr.HTML('', elem_id='review-live-config')
    token_state = gr.State('')
    signal = gr.Textbox('', visible=False, elem_id='review-activity-signal')
    gr.HTML('<p id="review-live-status" role="status" aria-live="polite"></p>', elem_id='review-live-notice')

    def review_live_access(user, previous):
        HUB.revoke(previous)
        try:
            token = HUB.issue(user)
            return '<span hidden data-review-live-token="' + escape(token, quote=True) + '"></span>', token
        except PermissionError:
            return '', ''
    user_state.change(review_live_access, [user_state, token_state], [config, token_state], queue=False, show_progress='hidden')
    return signal
