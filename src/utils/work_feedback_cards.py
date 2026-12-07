"""工作反馈卡片：纯显示与授权后的分页，不改反馈存储和处理流程。"""
from html import escape

PAGE_SIZE = 10


def card_html(record, selected=False):
    e = lambda value: escape(str(value or ''), quote=True)
    status = record.get('status', '未接收')
    status_class = {'未接收': 'waiting', '处理中': 'processing', '已处理': 'resolved'}.get(status, 'waiting')
    sender = str(record.get('sender_username') or '未记录发送者')
    messages = record.get('messages') or []
    latest = ''
    if messages:
        last = messages[-1]
        latest = (f'<div class="work-card-latest"><b>最新对话 · {e(last.get("username"))}</b>'
                  f'<span>{e(str(last.get("content") or "")[:120])}</span></div>')
    return (f'<article class="work-card-content{" is-selected" if selected else ""}" data-feedback-id="{e(record.get("id"))}">'
            f'<header><span class="work-card-avatar" aria-hidden="true">{e(sender[:1])}</span>'
            f'<div class="work-card-heading"><h3>{e(record.get("title"))}</h3>'
            f'<div class="work-card-meta"><span>{e(sender)}</span>'
            f'<span>提交时间：{e(record.get("created_at"))}</span></div></div>'
            f'<span class="work-status {status_class}">{e(status)}</span></header>'
            f'<div class="work-card-tags"><span>{e(record.get("category"))}</span>'
            f'<span>接收者：{e(record.get("recipient_username") or "产品开发者")}</span></div>'
            f'<div class="work-card-body">{e(record.get("content"))}</div>{latest}'
            f'<footer><span>{len(messages)} 条对话 · 最近更新：{e(record.get("updated_at"))}</span>'
            f'<span class="work-card-id">编号：{e(record.get("id"))}</span></footer></article>')


def authorized_page(user, records, page_state=None):
    # 每次渲染都重新校验账号与记录归属；不信任旧页面残留的记录内容。
    from src.utils.work_feedback import list_tickets
    allowed = {record['id']: record for record in list_tickets(user)}
    rows = [allowed[r['id']] for r in (records or []) if r.get('id') in allowed]
    total = len(rows)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(1, min(int((page_state or {}).get('page', 1)), pages))
    return rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE], total, page, pages
