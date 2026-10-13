"""工作人员/管理员与开发者共享的工作反馈、处理状态和私有对话。"""
import json
import uuid
from datetime import datetime
from html import escape
from pathlib import Path

import gradio as gr

from src.utils import data_store as store
from src.utils.user_auth import current_account, role_label

STATUSES = ('未接收', '处理中', '已处理')
CATEGORIES = ('问题报错', '使用体验', '功能建议', '其他')
WORK_ROLES = ('staff', 'admin', 'developer')


def _now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _load():
    path = Path(store.DATA_DIR) / 'work_feedback.json'
    if not path.exists():
        return []
    try:
        records = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(records, list):
            raise ValueError('记录格式错误')
        return records
    except (ValueError, OSError) as exc:
        raise RuntimeError('工作反馈记录暂时无法读取，请联系开发者；未覆盖已有数据。') from exc


def _owned(account, record):
    return (account['role'] == 'developer' or
            (record.get('sender_id') == account['id']
             and record.get('sender_username') == account['username']))


def _find(records, account, ticket_id):
    row = next((r for r in records if r['id'] == ticket_id), None)
    if row is None or not _owned(account, row):
        raise PermissionError('该反馈不存在或不属于当前账号。')
    return row


def list_tickets(user, status='全部'):
    account = current_account(user, WORK_ROLES)
    if status not in ('全部', *STATUSES):
        raise ValueError('请选择有效的处理状态。')
    records = [r for r in _load() if _owned(account, r)]
    if status != '全部':
        records = [r for r in records if r['status'] == status]
    return sorted(records, key=lambda r: (r['updated_at'], r['id']), reverse=True)


def get_ticket(user, ticket_id):
    account = current_account(user, WORK_ROLES)
    return _find(_load(), account, ticket_id)


def create_ticket(user, title, category, content):
    account = current_account(user, ('staff', 'admin'))
    title, content = (title or '').strip(), (content or '').strip()
    if not 1 <= len(title) <= 80 or not 1 <= len(content) <= 2000:
        raise ValueError('标题请输入 1～80 字，反馈内容请输入 1～2000 字。')
    if category not in CATEGORIES:
        raise ValueError('请选择反馈类型。')
    now = _now()
    record = dict(id=uuid.uuid4().hex[:16], title=title, category=category,
                  content=content, sender_username=account['username'], sender_id=account['id'],
                  sender_role=account['role'], recipient_role='developer',
                  status='未接收', created_at=now, updated_at=now, accepted_by='', messages=[],
                  status_history=[dict(status='未接收', username=account['username'], timestamp=now)])
    with store._w_lock:
        records = _load()
        records.append(record)
        store._save_json('work_feedback.json', records)
    return record['id']


def _set_status(record, account, status):
    record['status'] = status
    record['updated_at'] = _now()
    if status == '处理中' and not record.get('accepted_by'):
        record['accepted_by'] = account['username']
    record.setdefault('status_history', []).append(
        dict(status=status, username=account['username'], timestamp=record['updated_at']))


def change_status(user, ticket_id, status):
    account = current_account(user, ('developer',))
    if status not in ('处理中', '已处理'):
        raise ValueError('开发者只能接收反馈或标记处理完成。')
    with store._w_lock:
        records = _load()
        record = _find(records, account, ticket_id)
        if record['status'] == status:
            return record
        expected = '未接收' if status == '处理中' else '处理中'
        if record['status'] != expected:
            raise ValueError('请先接收反馈再标记已处理；已处理的记录不能退回未接收。')
        _set_status(record, account, status)
        store._save_json('work_feedback.json', records)
        return record


def send_message(user, ticket_id, content):
    account = current_account(user, WORK_ROLES)
    content = (content or '').strip()
    if not 1 <= len(content) <= 2000:
        raise ValueError('对话内容请输入 1～2000 字。')
    with store._w_lock:
        records = _load()
        record = _find(records, account, ticket_id)
        # 开发者开始回复代表已接收，发送者补充信息不改变处理状态。
        if account['role'] == 'developer' and record['status'] == '未接收':
            _set_status(record, account, '处理中')
        now = _now()
        record['messages'].append(dict(id=uuid.uuid4().hex, username=account['username'],
                                       role=account['role'], content=content, timestamp=now))
        record['updated_at'] = now
        store._save_json('work_feedback.json', records)
        return record


def detail_html(record):
    if not record:
        return '<p>请选择一条工作反馈。</p>'
    e = lambda value: escape(str(value or ''))
    status_class = {'未接收': 'waiting', '处理中': 'processing', '已处理': 'resolved'}[record['status']]
    parts = [f"<article class='work-ticket'><header><h3>{e(record['title'])}</h3>"
             f"<span class='work-status {status_class}'>{e(record['status'])}</span></header>"
             f"<p class='work-meta'>反馈编号 {e(record['id'])} · {e(record['category'])}<br>"
             f"发送者 {e(record['sender_username'])}（{e(role_label(record['sender_role']))}） · "
             f"{e(record['created_at'])}</p><div class='work-text'>{e(record['content'])}</div>"
             "<h4>处理记录</h4>"]
    for event in record.get('status_history', []):
        parts.append(f"<p class='work-meta'>{e(event['timestamp'])} · {e(event['username'])} · {e(event['status'])}</p>")
    parts.append('<h4>与反馈发送者的对话</h4>')
    for message in record.get('messages', []):
        parts.append(f"<div class='work-message'><b>{e(message['username'])} · {e(role_label(message['role']))}</b>"
                     f"<small>{e(message['timestamp'])}</small><div class='work-text'>{e(message['content'])}</div></div>")
    if not record.get('messages'):
        parts.append('<p>暂无对话，可在下方补充信息或回复。</p>')
    return ''.join(parts) + '</article>'


def build_work_feedback_panel(user_state):
    heading = gr.Markdown('登录后查看工作反馈。')
    with gr.Column(visible=False) as compose:
        gr.Markdown('### 向产品开发者提交建议')
        title = gr.Textbox(label='反馈标题', max_lines=1, elem_id='work-title')
        category = gr.Dropdown(list(CATEGORIES), value=CATEGORIES[0], label='反馈类型')
        body = gr.Textbox(label='问题描述或改进建议', lines=4, placeholder='说明出现的问题、操作步骤和期望效果（最多 2000 字）', elem_id='work-body')
        submit = gr.Button('提交工作反馈', variant='primary', elem_id='work-submit')
    notice = gr.Markdown('', elem_id='work-notice')
    with gr.Row():
        status_filter = gr.Dropdown(['全部', *STATUSES], value='全部', label='处理状态', elem_id='work-status-filter')
        refresh = gr.Button('刷新工作反馈', size='sm')
    summary = gr.Markdown('')
    table = gr.Dataframe(headers=['反馈编号', '标题', '类型', '状态', '发送者', '更新时间'],
                         datatype=['str'] * 6, value=[], interactive=False, wrap=True, elem_id='work-table')
    selection = gr.Dropdown([], value=None, label='选择一条反馈查看详情与对话', interactive=True, elem_id='work-ticket-select')
    with gr.Column(visible=False) as detail:
        content = gr.HTML('', elem_id='work-detail')
        with gr.Row(visible=False) as developer_actions:
            accept = gr.Button('接收并开始处理', variant='primary', elem_id='work-accept')
            resolve = gr.Button('标记已处理', elem_id='work-resolve')
        reply = gr.Textbox(label='对话内容', lines=3, placeholder='向开发者补充信息，或向反馈发送者回复（最多 2000 字）', elem_id='work-reply')
        send = gr.Button('发送消息', variant='primary', elem_id='work-send')

    outputs = [heading, compose, summary, table, selection, detail, content, developer_actions]

    def workspace(user, status='全部', selected=None):
        try:
            account = current_account(user, WORK_ROLES)
            all_records = list_tickets(user)
            records = [r for r in all_records if status == '全部' or r['status'] == status]
            developer = account['role'] == 'developer'
            choices = [(f"{r['status']} · {r['title']} · {r['id']}", r['id']) for r in records]
            picked = next((r for r in records if r['id'] == selected), None)
            counts = ' · '.join(f"{s} {sum(r['status'] == s for r in all_records)} 条" for s in STATUSES)
            rows = [[r['id'], r['title'], r['category'], r['status'], r['sender_username'], r['updated_at']] for r in records]
            return ('# 工作反馈\n' + ('接收景区工作人员及后台管理员的建议，在每条反馈下沟通并更新处理状态。' if developer
                                      else '向产品开发者提出问题和建议，查看处理进度，并在反馈下继续沟通。'),
                    gr.update(visible=not developer), counts, rows,
                    gr.update(choices=choices, value=picked['id'] if picked else None),
                    gr.update(visible=bool(picked)), detail_html(picked) if picked else '',
                    gr.update(visible=developer and bool(picked)))
        except (PermissionError, ValueError, RuntimeError) as exc:
            return (str(exc) if user else '登录后查看工作反馈。', gr.update(visible=False), '', [],
                    gr.update(choices=[], value=None), gr.update(visible=False), '', gr.update(visible=False))

    refresh.click(workspace, [user_state, status_filter, selection], outputs)
    status_filter.change(workspace, [user_state, status_filter, selection], outputs)

    def open_ticket(user, ticket_id):
        try:
            record = get_ticket(user, ticket_id) if ticket_id else None
            developer = bool(record) and current_account(user, WORK_ROLES)['role'] == 'developer'
            return gr.update(visible=bool(record)), detail_html(record) if record else '', gr.update(visible=developer), '', ''
        except (PermissionError, ValueError, RuntimeError) as exc:
            return gr.update(visible=False), '', gr.update(visible=False), '', str(exc)

    selection.input(open_ticket, [user_state, selection], [detail, content, developer_actions, reply, notice])

    def submit_ticket(user, text, kind, description, status):
        try:
            ticket_id = create_ticket(user, text, kind, description)
            return ('工作反馈已提交，等待开发者接收。', '', '', *workspace(user, '全部', ticket_id), '全部')
        except (PermissionError, ValueError, RuntimeError) as exc:
            return (str(exc), gr.update(), gr.update(), *workspace(user, status), gr.update())

    submit.click(submit_ticket, [user_state, title, category, body, status_filter],
                 [notice, title, body, *outputs, status_filter])

    def reply_ticket(user, ticket_id, text, status):
        try:
            send_message(user, ticket_id, text)
            return ('消息已发送，双方均可在本条反馈中查看。', '', *workspace(user, status, ticket_id))
        except (PermissionError, ValueError, RuntimeError) as exc:
            return (str(exc), gr.update(), *workspace(user, status, ticket_id))

    send.click(reply_ticket, [user_state, selection, reply, status_filter], [notice, reply, *outputs])

    def process(user, ticket_id, status_filter_value, target):
        try:
            change_status(user, ticket_id, target)
            return (f'处理状态已更新为“{target}”。', *workspace(user, status_filter_value, ticket_id))
        except (PermissionError, ValueError, RuntimeError) as exc:
            return (str(exc), *workspace(user, status_filter_value, ticket_id))

    def accept_ticket(user, ticket_id, status):
        return process(user, ticket_id, status, '处理中')

    def resolve_ticket(user, ticket_id, status):
        return process(user, ticket_id, status, '已处理')

    accept.click(accept_ticket, [user_state, selection, status_filter], [notice, *outputs])
    resolve.click(resolve_ticket, [user_state, selection, status_filter], [notice, *outputs])

    def reset_workspace(user):
        return (*workspace(user), '', CATEGORIES[0], '', '', '', '全部')

    user_state.change(reset_workspace, [user_state], [*outputs, title, category, body, reply, notice, status_filter])
    return workspace, outputs, status_filter, selection
