"""游客公开评价，桌面与移动端共用。"""
import html as _html
import gradio as gr
from src.utils.data_store import get_public_feedback
from src.utils.review_moderation import submit_comment, UNAVAILABLE_MESSAGE
from src.utils.ratings import stars_html

def public_feedback_page(page=1):
    items = get_public_feedback()
    pages = max(1, (len(items) + 9) // 10)
    page = max(1, min(int(page), pages))
    average = sum(item['rating'] for item in items) / len(items) if items else 0
    parts = [f'<p>共 {len(items)} 条评论 · 平均评分 {average:.1f} / 5</p>']
    for item in items[(page - 1) * 10:page * 10]:
        name = item.get('username', '游客')
        # 公开展示昵称，避免旧账号使用手机号或邮箱时暴露联系方式。
        name = name[:1] + '***' + name[-1:] if len(name) > 1 else '游客'
        parts.append(
            '<article class="review-card"><strong>' + _html.escape(name)
            + '</strong> · ' + stars_html(item['rating'])
            + ' <small>' + _html.escape(item['timestamp']) + '</small>'
            + '<p style="white-space:pre-wrap">' + _html.escape(item['comment']) + '</p></article>')
    if not items:
        parts.append('<p>暂无评论，欢迎分享您的游览体验。</p>')
    return ''.join(parts), page, f'第 {page} / {pages} 页'

def publish_review(user, rating, comment, spot='', *, request=None, llm=None):
    """仅评论区入口：空 spot 为景区评价，非空为独立景点评论。"""
    if not user:
        return ('请先登录后发表评论', gr.update()) + public_feedback_page()
    try:
        result = submit_comment(user, rating, comment, spot, request=request, llm=llm)
    except (ValueError, PermissionError) as error:
        return (str(error), gr.update()) + public_feedback_page()
    except (OSError, RuntimeError, KeyError, TypeError):
        return (UNAVAILABLE_MESSAGE, gr.update()) + public_feedback_page()
    return (result['message'], '' if result['clear'] else gr.update()) + public_feedback_page()
