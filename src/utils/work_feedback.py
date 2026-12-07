"""工作人员/管理员与开发者共享的工作反馈、处理状态和私有对话。"""
import json
import uuid
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

import gradio as gr

from src.utils import data_store as store, user_auth as auth
from src.utils.user_auth import current_account, role_label

STATUSES = ('未接收', '处理中', '已处理')
CATEGORIES = ('问题报错', '使用体验', '功能建议', '其他')
WORK_ROLES = ('staff', 'admin', 'developer')


def _now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _load():
    from src.utils.scenic_sites import scoped_path
    path = scoped_path(Path(store.DATA_DIR) / 'work_feedback.json')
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
    return ((account['role'] == 'developer' and not record.get('recipient_id')) or
            (record.get('sender_id') == account['id']
             and record.get('sender_username') == account['username']) or
            (record.get('recipient_id') == account['id']
             and record.get('recipient_username') == account['username']))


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


def filter_tickets(records, status='全部', category='全部', period='全部时间',
                   sender='全部', start='', end=''):
    """仅筛选调用方已获授权的记录；提交时间范围以这些记录的最新提交日为锚点。"""
    from src.utils.time_dimension import resolve_rows, filter_dates
    if status not in ('全部', *STATUSES) or category not in ('全部', *CATEGORIES):
        raise ValueError('请选择有效的处理状态和反馈类型。')
    if period != '全部时间':
        selected = resolve_rows(period, records, 'created_at', start=start, end=end)
        records = filter_dates(records, selected['start'], selected['end'], field='created_at')
    return [record for record in records
            if (status == '全部' or record['status'] == status)
            and (category == '全部' or record['category'] == category)
            and (sender == '全部' or record['sender_username'] == sender)]


def contact_choices(user):
    account = current_account(user, WORK_ROLES)
    with auth._auth_lock:
        return [(f"{name}（{role_label(row['role'])}）", row['id'])
                for name, row in auth._load().items()
                if row.get('role') in WORK_ROLES and row.get('status', 'active') == 'active'
                and row.get('id') and row['id'] != account['id']]


def _recipient(user, recipient_id):
    with auth._auth_lock:
        if recipient_id not in {value for _, value in contact_choices(user)}:
            raise ValueError('请选择有效的工作联系人。')
        name, row = next((name, row) for name, row in auth._load().items() if row.get('id') == recipient_id)
    return dict(recipient_id=row['id'], recipient_username=name, recipient_role=row['role'])


def can_process(account, record):
    return ((account['role'] == 'developer' and not record.get('recipient_id')) or
            (record.get('recipient_id') == account['id'] and
             record.get('recipient_username') == account['username']))


def create_ticket(user, title, category, content, recipient_id=None):
    account = current_account(user, WORK_ROLES if recipient_id else ('staff', 'admin'))
    recipient = _recipient(user, recipient_id) if recipient_id else {}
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
    record.update(recipient)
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
    account = current_account(user, WORK_ROLES)
    if status not in ('处理中', '已处理'):
        raise ValueError('只能接收反馈或标记处理完成。')
    with store._w_lock:
        records = _load()
        record = _find(records, account, ticket_id)
        if not can_process(account, record):
            raise PermissionError('只有接收方可以处理这条反馈。')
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
        # 接收方开始回复代表已接收，发送者补充信息不改变处理状态。
        if can_process(account, record) and record['status'] == '未接收':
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
             f"<dl class='work-detail-fields'><dt>反馈编号</dt><dd>{e(record['id'])}</dd>"
             f"<dt>反馈类型</dt><dd>{e(record['category'])}</dd>"
             f"<dt>发送者</dt><dd>{e(record['sender_username'])}（{e(role_label(record['sender_role']))}）</dd>"
             f"<dt>接收者</dt><dd>{e(record.get('recipient_username') or '产品开发者')}</dd>"
             f"<dt>提交时间</dt><dd>{e(record['created_at'])}</dd>"
             f"<dt>更新时间</dt><dd>{e(record['updated_at'])}</dd>"
             f"<dt>处理人</dt><dd>{e(record.get('accepted_by') or '尚未接收')}</dd></dl>"
             f"<h4>反馈内容</h4><div class='work-text'>{e(record['content'])}</div>"
             "<h4>处理记录</h4>"]
    for event in record.get('status_history', []):
        parts.append(f"<p class='work-meta'>{e(event['timestamp'])} · {e(event['username'])} · {e(event['status'])}</p>")
    if record.get('is_demo'):
        parts.append('<p class="work-meta">示例反馈及对话，用于预览效果。</p>')
    parts.append(f"<h4>工作对话 · {e(record['sender_username'])} ↔ {e(record.get('recipient_username') or '产品开发者')}</h4>")
    for message in record.get('messages', []):
        parts.append(f"<div class='work-message'><b>{e(message['username'])} · {e(role_label(message['role']))}</b>"
                     f"<small>{e(message['timestamp'])}</small><div class='work-text'>{e(message['content'])}</div></div>")
    if not record.get('messages'):
        parts.append('<p>暂无对话，可在下方补充信息或回复。</p>')
    return ''.join(parts) + '</article>'


def build_work_feedback_panel(user_state):
    from src.utils.time_dimension import resolve_rows, resolve_selection
    from src.utils.time_dimension_ui import build_time_dimension, picker_html
    heading = gr.Markdown('登录后查看工作反馈。')
    with gr.Row():
        compose = gr.Button('发起反馈 / 对话', visible=False, variant='primary', scale=0, min_width=0,
                            elem_id='work-compose-open')
    with gr.Column(visible=False, elem_id='work-compose-overlay') as compose_modal:
        with gr.Column(elem_id='work-compose-dialog'):
            gr.Markdown('### 发起反馈 / 对话')
            contact = gr.Dropdown([], label='对话联系人', interactive=True, elem_id='work-contact')
            title = gr.Textbox(label='反馈标题', max_lines=1, elem_id='work-title')
            category = gr.Dropdown(list(CATEGORIES), value=CATEGORIES[0], label='反馈类型')
            body = gr.Textbox(label='问题描述或改进建议', lines=4, placeholder='说明出现的问题、操作步骤和期望效果（最多 2000 字）', elem_id='work-body')
            with gr.Row(elem_id='work-compose-actions'):
                submit = gr.Button('提交工作反馈', variant='primary', scale=0, min_width=0, elem_id='work-submit')
                clear = gr.Button('清空反馈内容', scale=0, min_width=0, elem_id='work-clear')
                cancel_compose = gr.Button('取消', scale=0, min_width=0, elem_id='work-compose-cancel')
            compose_notice = gr.Markdown('', elem_id='work-compose-notice')
    notice = gr.Markdown('', elem_id='work-notice')
    def clear_work_feedback():
        return None, '', None, '', ''
    clear.click(clear_work_feedback, [], [contact, title, category, body, compose_notice], show_progress='hidden')

    def open_work_compose(user):
        try:
            current_account(user, WORK_ROLES)
            return gr.update(visible=True), ''
        except (PermissionError, ValueError, RuntimeError) as exc:
            gr.Warning(str(exc))
            return gr.update(visible=False), ''

    compose.click(open_work_compose, [user_state], [compose_modal, compose_notice], show_progress='hidden')
    cancel_compose.click(lambda: gr.update(visible=False), outputs=[compose_modal], queue=False, show_progress='hidden')
    user_state.change(lambda: (gr.update(visible=False), ''), outputs=[compose_modal, compose_notice],
                      show_progress='hidden')
    with gr.Row(elem_id='work-query-bar'):
        with gr.Column(scale=5, min_width=280, elem_id='work-query-fields'):
            # 「提交时间」在最上面（2026-10-20 用户要求），与下面几行同一套
            # 92px 标签列 + 控件列，所以左边缘对齐（见 user_features.css 的
            # .work-time-row）。它原来在开发者专享的 advanced_filters 里；
            # 移出那一列之后**可见性必须自己跟着 developer 走** —— 这不是
            # 纯视觉问题：workspace() 对非开发者会把 period 强行改回「全部时间」，
            # 露在外面就成了一个「选了也不生效」的控件。
            with gr.Row(elem_classes=['work-filter-row', 'work-time-row'], visible=False) as work_time_row:
                work_time = build_time_dimension('work-submit', '提交时间')
                time_filter = work_time.signal
            with gr.Row(elem_classes='work-filter-row'):
                gr.HTML('<span class="work-filter-label">处理状态</span>', elem_classes='work-filter-name')
                status_filter = gr.Dropdown(['全部', *STATUSES], value='全部', label='处理状态', show_label=False, interactive=True, elem_id='work-status-filter')
            with gr.Column(visible=False, elem_id='work-developer-filters') as advanced_filters:
                with gr.Row(elem_classes='work-filter-row'):
                    gr.HTML('<span class="work-filter-label">反馈类型</span>', elem_classes='work-filter-name')
                    kind_filter = gr.Dropdown(['全部', *CATEGORIES], value='全部', label='反馈类型查询', show_label=False, interactive=True, elem_id='work-category-filter')
                with gr.Row(elem_classes='work-filter-row'):
                    gr.HTML('<span class="work-filter-label">发送者</span>', elem_classes='work-filter-name')
                    sender_filter = gr.Dropdown(['全部'], value='全部', label='发送者查询', show_label=False, interactive=True, elem_id='work-sender-filter')
    summary = gr.Markdown('')
    # 卡片与评论区使用同样的原生按钮事件，无额外前端依赖。
    from src.utils.work_feedback_cards import PAGE_SIZE, card_html, authorized_page
    records_state = gr.State([])
    page_state = gr.State({'page': 1})
    visible_ids = gr.State([])
    selection = gr.Dropdown([], value=None, label='当前工作反馈', visible=False, elem_id='work-ticket-select')
    card_controls = []
    inline_controls = []
    with gr.Column(elem_id='work-cards'):
        for index in range(PAGE_SIZE):
            with gr.Column(visible=False, elem_classes='work-feedback-item', elem_id=f'work-card-{index}') as group:
                record_id = gr.State('')
                with gr.Group(elem_classes='work-feedback-card'):
                    rich_content = gr.HTML('', elem_classes='work-card-rich-content')
                    # 这个按钮是一条透明蒙层（见 user_features.css 的 .work-card-open），
                    # 卡片上看不到字；保留文字是给它留个无障碍名称，点击展开仍走它。
                    open_button = gr.Button('查看详情与对话', elem_classes='work-card-open')
                # 原生详情和操作按钮直接属于本条卡片，展开时不会跳到列表底部。
                with gr.Column(visible=False, elem_classes='work-inline-detail', elem_id=f'work-inline-{index}') as inline_panel:
                    inline_content = gr.HTML('')
                    with gr.Row(visible=False) as inline_actions:
                        inline_accept = gr.Button('接收并开始处理', variant='primary')
                        inline_resolve = gr.Button('标记已处理')
                    inline_reply = gr.Textbox(label='对话内容', lines=3,
                                              placeholder='给对方发送消息或补充信息（最多 2000 字）')
                    inline_send = gr.Button('发送消息', variant='primary')
                    inline_notice = gr.Markdown('')
            card_controls.append((group, record_id, rich_content, open_button))
            inline_controls.append((inline_panel, inline_content, inline_actions, inline_accept,
                                    inline_resolve, inline_reply, inline_send, inline_notice))
        empty_cards = gr.HTML('<p class="work-cards-empty">暂无工作反馈。</p>', elem_id='work-cards-empty')
    with gr.Row(elem_id='work-card-pagination'):
        previous_page = gr.Button('上一页', size='sm', interactive=False)
        page_label = gr.Markdown('共 0 条 · 第 0/0 页')
        next_page = gr.Button('下一页', size='sm', interactive=False)
    # 保留既有 workspace 事件的内部输出契约；可见详情由上方逐条卡片承载。
    with gr.Column(visible=False, elem_id='work-detail-panel', elem_classes='work-detail-transport') as detail:
        content = gr.HTML('', elem_id='work-detail')
        with gr.Row(visible=False) as developer_actions:
            accept = gr.Button('接收并开始处理', variant='primary', elem_id='work-accept')
            resolve = gr.Button('标记已处理', elem_id='work-resolve')
        reply = gr.Textbox(label='对话内容', lines=3, placeholder='给对方发送消息或补充信息（最多 2000 字）', elem_id='work-reply')
        send = gr.Button('发送消息', variant='primary', elem_id='work-send')

    # work_time_row 追加在**末尾**：前面这些下标的顺序被 reset_workspace 的
    # values[8] 和既有用例（result[3] 卡片记录、result[9] advanced_filters、
    # result[10] 选择器）钉着，插在中间会整体错位一格而不报错。
    outputs = [heading, compose, summary, records_state, selection, detail, content, developer_actions,
               contact, advanced_filters, work_time.picker, sender_filter, visible_ids, accept, resolve,
               page_state, work_time_row]
    query_inputs = [status_filter, selection, kind_filter, time_filter, sender_filter]

    def workspace(user, status='全部', selected=None, kind='全部', period=None, sender='全部', start='', end=''):
        account = None
        developer = False
        try:
            account = current_account(user, WORK_ROLES)
            developer = account['role'] == 'developer'
            all_records = list_tickets(user)
            # 工作人员和管理员保留状态筛选，切换账号时不沿用开发者的高级条件。
            if not developer:
                kind, period, sender = '全部', '全部时间', '全部'
            date_selection = resolve_rows(period, all_records, 'created_at', start=start, end=end)
            records = filter_tickets(all_records, status, kind, period, sender, start, end)
            choices = [(f"{r['status']} · {r['title']} · {r['sender_username']} · {r['id']}", r['id']) for r in records]
            picked = next((r for r in records if r['id'] == selected), None)
            counts = ' · '.join(f"{s} {sum(r['status'] == s for r in records)} 条" for s in STATUSES)
            senders = ['全部', *sorted({r['sender_username'] for r in all_records})]
            return ('# 工作反馈\n组合查询工作反馈，选择记录后查看详情、处理进度和完整对话。',
                    gr.update(visible=True), f'查询结果 {len(records)} / {len(all_records)} 条 · ' + counts, records,
                    gr.update(choices=choices, value=picked['id'] if picked else None),
                    gr.update(visible=bool(picked)), detail_html(picked) if picked else '',
                    gr.update(visible=bool(picked) and can_process(account, picked)),
                    gr.update(choices=contact_choices(user)), gr.update(visible=developer),
                    picker_html(date_selection, 'work-submit', '提交时间'),
                    gr.update(choices=senders, value=sender), [r['id'] for r in records],
                    gr.update(interactive=bool(picked) and picked['status'] == '未接收'),
                    gr.update(interactive=bool(picked) and picked['status'] == '处理中'),
                    {'page': 1}, gr.update(visible=developer))
        except (PermissionError, ValueError, RuntimeError) as exc:
            # 查询失败也要清掉上一条详情，防止跨账号或错误日期时展示旧内容。
            return ('# 工作反馈' if account else (str(exc) if user else '登录后查看工作反馈。'),
                    gr.update(visible=bool(account)), str(exc) if account else '', [],
                    gr.update(choices=[], value=None), gr.update(visible=False), '', gr.update(visible=False),
                    gr.update(choices=contact_choices(user)) if account else gr.update(choices=[], value=None), gr.update(visible=developer),
                    picker_html(resolve_selection(), 'work-submit', '提交时间'), gr.update(), [],
                    gr.update(interactive=False), gr.update(interactive=False),
                    {'page': 1}, gr.update(visible=False))

    # 用户选定筛选条件后直接更新列表，无需额外点击刷新按钮。
    for control in (status_filter, kind_filter, time_filter, sender_filter):
        control.input(workspace, [user_state, *query_inputs], outputs, trigger_mode='always_last')

    def open_ticket(user, ticket_id):
        try:
            record = get_ticket(user, ticket_id) if ticket_id else None
            processor = bool(record) and can_process(current_account(user, WORK_ROLES), record)
            return (gr.update(visible=bool(record)), detail_html(record) if record else '',
                    gr.update(visible=processor), '', '',
                    gr.update(interactive=processor and record['status'] == '未接收'),
                    gr.update(interactive=processor and record['status'] == '处理中'))
        except (PermissionError, ValueError, RuntimeError) as exc:
            return gr.update(visible=False), '', gr.update(visible=False), '', str(exc), gr.update(interactive=False), gr.update(interactive=False)

    # .change 覆盖卡片选择和程序刷新；隐藏下拉只保存当前记录，不再作为列表入口。
    selection.change(open_ticket, [user_state, selection], [detail, content, developer_actions, reply, notice, accept, resolve])

    card_outputs = []
    for group, record_id, rich_content, open_button in card_controls:
        card_outputs.extend([group, record_id, rich_content, open_button])
    for panel, html, actions, accept_control, resolve_control, reply_control, _, inline_notice in inline_controls:
        card_outputs.extend([panel, html, actions, accept_control, resolve_control, reply_control, inline_notice])
    card_outputs += [empty_cards, page_label, previous_page, next_page]

    def render_work_cards(user, items, page, selected, *previous_ids):
        try:
            current, total, index, pages = authorized_page(user, items, page)
        except (PermissionError, ValueError, RuntimeError):
            current, total, index, pages = [], 0, 1, 1
        result = []
        for number in range(PAGE_SIZE):
            record = current[number] if number < len(current) else None
            result.extend([
                gr.update(visible=bool(record)), record['id'] if record else '',
                card_html(record, record['id'] == selected) if record else '',
                gr.update(value=('查看反馈：' + record['title'] + ' · ' + str(len(record.get('messages') or [])) + ' 条对话') if record else '查看详情与对话')])
        account = current_account(user, WORK_ROLES) if current else None
        for number in range(PAGE_SIZE):
            record = current[number] if number < len(current) else None
            opened = bool(record) and record['id'] == selected
            processor = opened and can_process(account, record)
            same = bool(record) and number < len(previous_ids) and previous_ids[number] == record['id']
            result.extend([gr.update(visible=opened), detail_html(record) if opened else '',
                           gr.update(visible=processor),
                           gr.update(interactive=processor and record['status'] == '未接收'),
                           gr.update(interactive=processor and record['status'] == '处理中'),
                           gr.update() if same else '', gr.update() if same else ''])
        return (*result, gr.update(visible=not total),
                f'共 {total} 条 · 第 {index if total else 0}/{pages if total else 0} 页',
                gr.update(interactive=index > 1), gr.update(interactive=index < pages))

    for source in (records_state, page_state, selection):
        source.change(render_work_cards, [user_state, records_state, page_state, selection,
                                         *[controls[1] for controls in card_controls]],
                      card_outputs, show_progress='hidden', trigger_mode='always_last')
    user_state.change(render_work_cards, [user_state, records_state, page_state, selection],
                      card_outputs, show_progress='hidden', trigger_mode='always_last')

    def work_card_previous(user, items, page):
        _, _, index, _ = authorized_page(user, items, page)
        return {'page': max(1, index - 1)}

    def work_card_next(user, items, page):
        _, _, index, pages = authorized_page(user, items, page)
        return {'page': min(pages, index + 1)}

    previous_page.click(work_card_previous, [user_state, records_state, page_state], page_state, show_progress='hidden')
    next_page.click(work_card_next, [user_state, records_state, page_state], page_state, show_progress='hidden')

    def select_work_card(user, ticket_id, ids, selected=None):
        if not ticket_id or ticket_id not in (ids or []):
            return gr.update(value=None)
        try:
            get_ticket(user, ticket_id)
        except (PermissionError, RuntimeError):
            return gr.update(value=None)
        return gr.update(value=None if ticket_id == selected else ticket_id)

    for _, record_id, _, open_button in card_controls:
        open_button.click(select_work_card, [user_state, record_id, visible_ids, selection], selection,
                          show_progress='hidden')

    def submit_ticket(user, text, kind, description, status, recipient=None, filter_kind='全部', period=None, sender='全部', start='', end=''):
        try:
            if not recipient:
                raise ValueError('请先选择对话联系人。')
            ticket_id = create_ticket(user, text, kind, description, recipient)
            return ('工作反馈已提交，对方可在工作反馈中查看并回复。', '', '', *workspace(user, '全部', ticket_id),
                    '全部', '全部', '{}', gr.update(visible=False), '')
        except (PermissionError, ValueError, RuntimeError) as exc:
            return (str(exc), gr.update(), gr.update(), *workspace(user, status, None, filter_kind, period, sender, start, end),
                    *[gr.update() for _ in range(3)], gr.update(), str(exc))

    submit.click(submit_ticket, [user_state, title, category, body, status_filter, contact, kind_filter, time_filter, sender_filter],
                 [notice, title, body, *outputs, status_filter, kind_filter, time_filter, compose_modal, compose_notice])

    def reply_ticket(user, ticket_id, text, status, kind='全部', period=None, sender='全部', start='', end=''):
        try:
            send_message(user, ticket_id, text)
            return ('消息已发送，双方均可在本条反馈中查看。', '', *workspace(user, status, ticket_id, kind, period, sender, start, end))
        except (PermissionError, ValueError, RuntimeError) as exc:
            return (str(exc), gr.update(), *workspace(user, status, ticket_id, kind, period, sender, start, end))

    filter_tail = [kind_filter, time_filter, sender_filter]
    send.click(reply_ticket, [user_state, selection, reply, status_filter, *filter_tail], [notice, reply, *outputs])

    def process(user, ticket_id, status, target, kind, period, sender, start, end):
        try:
            change_status(user, ticket_id, target)
            return (f'处理状态已更新为“{target}”。', *workspace(user, status, ticket_id, kind, period, sender, start, end))
        except (PermissionError, ValueError, RuntimeError) as exc:
            return (str(exc), *workspace(user, status, ticket_id, kind, period, sender, start, end))

    def accept_ticket(user, ticket_id, status, kind='全部', period=None, sender='全部', start='', end=''):
        return process(user, ticket_id, status, '处理中', kind, period, sender, start, end)

    def resolve_ticket(user, ticket_id, status, kind='全部', period=None, sender='全部', start='', end=''):
        return process(user, ticket_id, status, '已处理', kind, period, sender, start, end)

    accept.click(accept_ticket, [user_state, selection, status_filter, *filter_tail], [notice, *outputs])
    resolve.click(resolve_ticket, [user_state, selection, status_filter, *filter_tail], [notice, *outputs])

    def bind_inline(record_id, controls):
        _, _, _, accept_control, resolve_control, reply_control, send_control, status_control = controls
        # 每条操作携带自身 ID，复用原来的鉴权、写库和筛选逻辑。
        send_control.click(reply_ticket, [user_state, record_id, reply_control, status_filter, *filter_tail],
                           [status_control, reply_control, *outputs], show_progress='hidden')
        accept_control.click(accept_ticket, [user_state, record_id, status_filter, *filter_tail],
                             [status_control, *outputs], show_progress='hidden')
        resolve_control.click(resolve_ticket, [user_state, record_id, status_filter, *filter_tail],
                              [status_control, *outputs], show_progress='hidden')
    for card, controls in zip(card_controls, inline_controls):
        bind_inline(card[1], controls)

    def reset_workspace(user):
        values = list(workspace(user))
        values[8]['value'] = None
        return (*values, '', CATEGORIES[0], '', '', '', '全部', '全部', '{}')

    user_state.change(reset_workspace, [user_state], [*outputs, title, category, body, reply, notice,
                                                    status_filter, kind_filter, time_filter])
    return workspace, outputs, query_inputs, selection
