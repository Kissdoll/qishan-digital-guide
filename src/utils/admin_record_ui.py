"""后台记录维护表单：从当前页选择完整记录，按 ID 编辑、删除并刷新分页。"""
from html import escape
import gradio as gr
from src.utils import admin_records as records
from src.utils.user_auth import require_section
from src.utils.ratings import build_star_rating


def build_record_editor(user_state, kind, page_state, table, refresh_fn, refresh_outputs):
    is_chat = kind == 'chat'
    prefix = 'admin-chat' if is_chat else 'admin-suggestion'
    title = '对话记录' if is_chat else '产品建议'
    gr.Markdown('点击表格行或从当前页列表选择记录，可查看完整内容、编辑和删除。')
    selection = gr.Dropdown([('请选择记录', '')], value='', label='选择当前页的' + title, interactive=True, elem_id=prefix + '-select')
    version = gr.State('')
    with gr.Column(visible=False, elem_id=prefix + '-editor') as editor:
        meta = gr.HTML('')
        if is_chat:
            question = gr.Textbox(label='游客提问（完整内容）', lines=3, elem_id=prefix + '-question')
            answer = gr.Textbox(label='数字导游回复（完整内容）', lines=6, elem_id=prefix + '-answer')
            with gr.Row():
                status = gr.Dropdown([('成功', 'ok'), ('部分完成', 'partial'), ('失败', 'error')], label='对话状态', interactive=True, elem_id=prefix + '-status')
                error = gr.Textbox(label='错误信息', max_lines=3, elem_id=prefix + '-error')
            fields = [question, answer, status, error]
        else:
            rating = build_star_rating('使用评分', elem_id=prefix + '-rating')
            comment = gr.Textbox(label='游客产品建议（完整内容）', lines=6, elem_id=prefix + '-comment')
            fields = [rating, comment]
        with gr.Row():
            save = gr.Button('保存修改', variant='primary', elem_id=prefix + '-save')
            remove = gr.Button('删除这条' + title, variant='stop', elem_id=prefix + '-delete')
    notice = gr.Markdown('', elem_id=prefix + '-notice')
    blank_fields = ['', '', 'ok', ''] if is_chat else [None, '']
    editor_outputs = [editor, meta, version, *fields]
    reset_values = lambda: (gr.update(visible=False), '', '', *blank_fields)

    def refresh_choices(user, state, selected):
        try:
            require_section(user, 'console')
            rows = (state or {}).get('logs' if is_chat else 'items', [])
            choices = [(f"{r.get('timestamp', '')} · {r.get('username') or '未记录用户'} · "
                        f"{str(r.get('user_message' if is_chat else 'comment') or '')[:35]}", r['id']) for r in rows]
            picked = selected if selected in {r['id'] for r in rows} else ''
            values = open_record(user, picked)[:-1] if picked else reset_values()
            return (gr.update(choices=[('请选择记录', ''), *choices], value=picked), *values)
        except PermissionError:
            return (gr.update(choices=[('请选择记录', '')], value=''), *reset_values())

    page_state.change(refresh_choices, [user_state, page_state, selection], [selection, *editor_outputs], queue=False)
    user_state.change(lambda: (gr.update(choices=[('请选择记录', '')], value=''), *reset_values(), ''),
                      outputs=[selection, *editor_outputs, notice], queue=False)

    def open_record(user, record_id):
        if not record_id:
            return (*reset_values(), gr.update())
        try:
            row = records.get_record(user, kind, record_id)
            e = lambda value: escape(str(value or ''))
            metadata = (f"<div class='admin-record-meta'><b>{e(title)} · {e(row['id'])}</b>"
                        f"<p>发送者：{e(row.get('username') or '未记录用户')} · 时间：{e(row.get('timestamp'))}"
                        f" · 景点：{e(row.get('spot') or '全站')}</p>")
            if row.get('is_demo'):
                metadata += '<p>示例数据</p>'
            if row.get('last_edited_at'):
                metadata += f"<p>最近修改：{e(row['last_edited_by'])} · {e(row['last_edited_at'])}</p>"
            metadata += '</div>'
            values = [row.get('user_message', ''), row.get('assistant_reply', ''), row.get('status', 'ok'), row.get('error', '')] if is_chat else [row['rating'], row.get('comment', '')]
            return (gr.update(visible=True), metadata, records.revision(row), *values, '')
        except (PermissionError, ValueError, RuntimeError) as exc:
            return (*reset_values(), str(exc))

    selection.change(open_record, [user_state, selection], [*editor_outputs, notice], queue=False)

    def pick_record(user, state, event: gr.SelectData):
        require_section(user, 'console')
        rows = (state or {}).get('logs' if is_chat else 'items', [])
        index = event.index[0] if isinstance(event.index, (list, tuple)) else event.index
        row_value = getattr(event, 'row_value', None)
        if row_value:
            try:
                index = int(row_value[0]) - int((state or {}).get('offset', 0)) - 1
            except (TypeError, ValueError):
                return gr.update(value='')
        if not isinstance(index, int) or not 0 <= index < len(rows):
            return gr.update(value='')
        return gr.update(value=rows[index]['id'])

    table.select(pick_record, [user_state, page_state], selection)

    def maintain(user, selected, expected, state, action, values=()):
        try:
            if not selected:
                raise ValueError('请先选择一条记录。')
            if action == 'edit':
                keys = ['user_message', 'assistant_reply', 'status', 'error'] if is_chat else ['rating', 'comment']
                records.edit_record(user, kind, selected, expected, **dict(zip(keys, values)))
            else:
                records.delete_record(user, kind, selected, expected)
            result = refresh_fn(state, user)
            return (f'{title}已' + ('保存修改。' if action == 'edit' else '删除。'), *result)
        except (PermissionError, ValueError, RuntimeError, OSError) as exc:
            return (str(exc), *[gr.update() for _ in refresh_outputs])

    def save_chat(user, selected, expected, state, question, answer, status, error):
        return maintain(user, selected, expected, state, 'edit', (question, answer, status, error))

    def save_suggestion(user, selected, expected, state, rating, comment):
        return maintain(user, selected, expected, state, 'edit', (rating, comment))

    def delete_chat(user, selected, expected, state):
        return maintain(user, selected, expected, state, 'delete')

    def delete_suggestion(user, selected, expected, state):
        return maintain(user, selected, expected, state, 'delete')

    save.click(save_chat if is_chat else save_suggestion, [user_state, selection, version, page_state, *fields], [notice, *refresh_outputs])
    remove.click(delete_chat if is_chat else delete_suggestion, [user_state, selection, version, page_state], [notice, *refresh_outputs])
    return selection
