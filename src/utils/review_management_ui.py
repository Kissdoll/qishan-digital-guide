"""后台独立评论管理页签：历史评论、审核记录及管理员增删改查。"""
from base64 import b64encode
from html import escape
import gradio as gr
from src.utils.ratings import build_star_rating
from src.utils import review_management as management
from src.utils import review_moderation as moderation
from src.utils.scenic_map_data import load_all_spots
from src.utils.user_auth import require_section

STAGE_LABELS = {'rules': '规则过滤', 'semantic': '大模型语义审核', 'manual': '人工维护', 'legacy': '历史评论'}


def detail_html(row):
    if row is None:
        return ''
    e = lambda value: escape(str(value))
    result = ('<section><h3>评论详情</h3>'
              f'<p>编号：{e(row["id"])}<br>用户：{e(row["username"])} / {e(row["user_id"])}'
              f'<br>IP：{e(row.get("ip") or "未获取")}<br>景点：{e(row["spot"] or "景区整体")}'
              f'<br>评分：{e(row.get("rating", ""))}<br>分类：{e(row["classification"] or "审核中")}'
              f'<br>状态：{e(moderation.STATUS_LABELS[row["status"]])}'
              f'<br>提交时间：{e(row["timestamp"])}<br>拦截时间：{e(row.get("intercepted_at") or "无")}'
              f'<br>更新时间：{e(row["updated_at"])}'
              f'<br>审核层：{e(STAGE_LABELS.get(row["stage"], row["stage"]))}</p>'
              f'<p style="white-space:pre-wrap;overflow-wrap:anywhere">{e(row["comment"])}</p>')
    if row.get('has_image'):
        path = moderation.review_image_path(row['id'])
        try:
            photo = b64encode(path.read_bytes()).decode('ascii')
        except OSError:
            result += '<p>评论配图暂不可用</p>'
        else:
            result += (f'<img src="data:image/jpeg;base64,{photo}" alt="待审评价配图" '
                       'style="max-width:100%;max-height:420px;border-radius:8px">')
    result += '<h4>操作历史</h4><ul>'
    for event in row.get('history', []):
        action = {'edit': '编辑', 'ban': '封禁用户'}.get(event['action'], moderation.STATUS_LABELS.get(event['action'], event['action']))
        result += f'<li>{e(event["timestamp"])} · {e(event["actor"])} · {e(action)}</li>'
    return result + '</ul></section>'


def build_review_moderation_panel(user_state, host_tab, parent_tab=None):
    page_size = 20
    spots = [r['name'] for r in load_all_spots()]

    def action_button(text, **options):
        # Retain each action's original share of its row while only the button
        # itself shrinks around its centered label.
        classes = ['comment-moderation-action-slot']
        if options.get('size') == 'sm':
            classes.append('comment-moderation-small-slot')
        with gr.Column(scale=1, min_width=160, elem_classes=classes):
            return gr.Button(text, scale=0, min_width=0, elem_classes='comment-moderation-action', **options)

    with gr.Column(visible=False, elem_id='comment-moderation-panel') as panel:
        gr.Markdown('### 游客评论审核\n查看全部景区评价、景点评论及自动审核记录，支持新增、编辑、删除和人工复核。')
        with gr.Row():
            new_open = gr.Button('新增评论', scale=0, min_width=0, variant='primary',
                                 elem_classes='comment-moderation-action', elem_id='comment-new-open')
        with gr.Row():
            kind_filter = gr.Dropdown(list(management.KINDS), value='全部', label='评论类型', elem_id='comment-kind-filter')
            status_filter = gr.Dropdown(list(management.STATUSES), value='全部', label='评论状态', elem_id='comment-moderation-filter')
            spot_filter = gr.Textbox(label='景点名称（可选，精确匹配）', max_lines=1, elem_id='comment-spot-filter')
        with gr.Row(elem_id='comment-moderation-query-row'):
            keyword = gr.Textbox(label='搜索内容、作者或评论编号', max_lines=1, elem_id='comment-keyword')
            refresh = action_button('查询 / 刷新评论', elem_id='comment-moderation-refresh')
        summary = gr.Markdown('')
        table = gr.Dataframe(headers=['记录编号', '类型', '景点', '评分', '评论内容', '分类', '状态', '时间', '作者'],
                             datatype=['str'] * 9, value=[], interactive=False, wrap=True, height=360,
                             elem_classes='stable-dataframe', elem_id='comment-moderation-table')
        page = gr.State(1)
        with gr.Row(elem_id='comment-moderation-pagination'):
            previous = gr.Button('上一页', size='sm', scale=0, min_width=0,
                                 elem_classes='comment-moderation-action', elem_id='comment-moderation-previous')
            page_label = gr.Markdown('第 1 / 1 页', elem_id='comment-moderation-page-label')
            following = gr.Button('下一页', size='sm', scale=0, min_width=0,
                                  elem_classes='comment-moderation-action', elem_id='comment-moderation-next')
        selected = gr.Dropdown([], value=None, label='选择评论查看详情或维护', interactive=True, elem_id='comment-moderation-selection')
        with gr.Column(visible=False, elem_id='comment-editor') as editor:
            detail = gr.HTML('', elem_id='comment-moderation-detail')
            version = gr.State('')
            with gr.Row():
                edit_kind = gr.Dropdown(list(management.KINDS[1:]), value='景区评价', label='评论类型', elem_id='comment-edit-kind')
                edit_spot = gr.Dropdown(spots, value=None, label='所属景点（景区评价不填写）', allow_custom_value=True,
                                        interactive=True, elem_id='comment-edit-spot')
                edit_rating = build_star_rating('评分', elem_id='comment-edit-rating')
            edit_comment = gr.Textbox(label='完整评论内容（最多 500 字）', lines=4, elem_id='comment-edit-content')
            gr.Markdown('修改保留原作者及点赞踩、回复。待审或拦截记录修改后仍需点击“通过”才能公开。')
            with gr.Row(elem_id='comment-editor-actions'):
                save = action_button('保存修改', variant='primary', elem_id='comment-edit-save')
                approve = action_button('通过', variant='primary', elem_id='comment-moderation-approve')
                delete = action_button('删除', variant='primary', elem_id='comment-moderation-delete')
                ban = action_button('封禁用户', variant='primary', elem_id='comment-moderation-ban')
        with gr.Column(visible=False, elem_id='comment-new-overlay') as new_modal:
            with gr.Column(elem_id='comment-new-dialog'):
                gr.Markdown('### 新增评论\n新增评论以当前管理员账号发布，并保留人工操作日志。')
                with gr.Row():
                    new_kind = gr.Dropdown(list(management.KINDS[1:]), value='景区评价', label='评论类型', elem_id='comment-new-kind')
                    new_spot = gr.Dropdown(spots, value=None, label='所属景点（景区评价不填写）', interactive=True, elem_id='comment-new-spot')
                    new_rating = build_star_rating('评分', elem_id='comment-new-rating')
                new_comment = gr.Textbox(label='评论内容（最多 500 字）', lines=3, elem_id='comment-new-content')
                with gr.Row():
                    create = gr.Button('新增并发布', variant='primary', scale=0, min_width=0,
                                       elem_classes='comment-moderation-action', elem_id='comment-new-submit')
                    new_cancel = gr.Button('取消', scale=0, min_width=0,
                                           elem_classes='comment-moderation-action', elem_id='comment-new-cancel')
                new_message = gr.Markdown('', elem_id='comment-new-message')
        notice = gr.Markdown('', elem_id='comment-moderation-notice')

    outputs = [panel, summary, table, selected, detail, page, page_label]
    filters = [kind_filter, spot_filter, keyword]
    editor_outputs = [editor, detail, version, edit_rating, edit_kind, edit_spot, edit_comment]

    def empty(visible=False):
        return (gr.update(visible=visible), '', [], gr.update(choices=[], value=None), '', 1, '第 1 / 1 页')

    def moderation_load(user, status='全部', index=1, selection=None, kind='全部', spot='', query=''):
        try:
            records = management.list_reviews(user, status, kind, spot, query)
            pages = max(1, (len(records) + page_size - 1) // page_size)
            index = max(1, min(int(index or 1), pages))
            visible = records[(index - 1) * page_size:index * page_size]
            picked = next((r for r in visible if r['id'] == selection), None)
            rows = [[r['id'], r['kind_label'], r['spot'] or '景区整体', str(r['rating']), r['comment'],
                     r['classification'] or '审核中', moderation.STATUS_LABELS[r['status']],
                     r.get('intercepted_at') or r['timestamp'], r['username']] for r in visible]
            choices = [(f"{r['kind_label']} · {r['comment'][:25]} · {r['id']}", r['id']) for r in visible]
            return (gr.update(visible=True), f'共 {len(records)} 条评论', rows,
                    gr.update(choices=choices, value=picked['id'] if picked else None),
                    detail_html(picked), index, f'第 {index} / {pages} 页')
        except PermissionError:
            return empty()
        except (ValueError, RuntimeError, OSError) as exc:
            return (gr.update(visible=True), str(exc), [], gr.update(choices=[], value=None), '', 1, '第 1 / 1 页')

    def moderation_first(user, status, kind='全部', spot='', query=''):
        return moderation_load(user, status, 1, None, kind, spot, query)

    def moderation_previous(user, status, index, kind='全部', spot='', query=''):
        return moderation_load(user, status, int(index or 1) - 1, None, kind, spot, query)

    def moderation_next(user, status, index, kind='全部', spot='', query=''):
        return moderation_load(user, status, int(index or 1) + 1, None, kind, spot, query)

    def moderation_open(user, selection):
        try:
            row = management.get_review(user, selection)
            if row:
                return (gr.update(visible=True), detail_html(row), row['revision'], row['rating'], row['kind_label'],
                        gr.update(value=row['spot'] or None), row['comment'])
        except (PermissionError, ValueError, RuntimeError, OSError):
            pass
        return gr.update(visible=False), '', '', None, '景区评价', gr.update(value=None), ''

    def process(user, selection, status, index, action, kind='全部', spot='', query='', expected=None):
        try:
            message = management.act_review(user, selection, action, expected)
        except (PermissionError, ValueError, RuntimeError, OSError) as exc:
            message = str(exc)
        return (message, *moderation_load(user, status, index, None, kind, spot, query))

    def moderation_approve(user, selection, status, index, kind='全部', spot='', query='', expected=None):
        return process(user, selection, status, index, 'approve', kind, spot, query, expected)

    def moderation_delete(user, selection, status, index, kind='全部', spot='', query='', expected=None):
        return process(user, selection, status, index, 'delete', kind, spot, query, expected)

    def moderation_ban(user, selection, status, index, kind='全部', spot='', query='', expected=None):
        return process(user, selection, status, index, 'ban', kind, spot, query, expected)

    def management_save(user, selection, expected, rating, text, comment_kind, comment_spot, status, index,
                        kind='全部', spot='', query=''):
        try:
            management.edit_review(user, selection, expected, rating, text, comment_kind, comment_spot)
            message = '评论已保存，原有互动数据已保留。'
        except (PermissionError, ValueError, RuntimeError, OSError) as exc:
            message = str(exc)
        return (message, *moderation_load(user, status, index, None, kind, spot, query))

    def management_create(user, rating, text, comment_kind, comment_spot, status='全部', kind='全部', spot='', query=''):
        try:
            management.create_review(user, rating, text, comment_kind, comment_spot)
            return ('评论已新增并发布。', '', *moderation_load(user, status, 1, None, kind, spot, query),
                    gr.update(visible=False), '', None)
        except (PermissionError, ValueError, RuntimeError, OSError) as exc:
            return (gr.update(), gr.update(), *(gr.update() for _ in outputs), gr.update(), str(exc), gr.update())

    def moderation_pick(user, event: gr.SelectData):
        require_section(user, 'console')
        row = getattr(event, 'row_value', None)
        return gr.update(value=row[0]) if row else gr.update()

    def moderation_reset(user):
        try:
            require_section(user, 'console')
            permitted = True
        except PermissionError:
            permitted = False
        return (*empty(permitted), '', '全部')

    load_inputs = [user_state, status_filter, page, selected, *filters]
    host_tab.select(moderation_load, load_inputs, outputs, show_progress='hidden')
    if parent_tab is not None:
        parent_tab.select(moderation_load, load_inputs, outputs, show_progress='hidden')
    refresh.click(moderation_first, [user_state, status_filter, *filters], outputs)
    keyword.submit(moderation_first, [user_state, status_filter, *filters], outputs)
    for component in (status_filter, kind_filter, spot_filter):
        component.change(moderation_first, [user_state, status_filter, *filters], outputs)
    previous.click(moderation_previous, [user_state, status_filter, page, *filters], outputs)
    following.click(moderation_next, [user_state, status_filter, page, *filters], outputs)
    selected.change(moderation_open, [user_state, selected], editor_outputs)
    table.select(moderation_pick, [user_state], selected)
    for button, fn in ((approve, moderation_approve), (delete, moderation_delete), (ban, moderation_ban)):
        button.click(fn, [user_state, selected, status_filter, page, *filters, version], [notice, *outputs])
    save.click(management_save, [user_state, selected, version, edit_rating, edit_comment, edit_kind, edit_spot,
                                status_filter, page, *filters], [notice, *outputs])
    new_open.click(lambda: (gr.update(visible=True), '', None), outputs=[new_modal, new_message, new_rating],
                   queue=False, show_progress='hidden')
    new_cancel.click(lambda: gr.update(visible=False), outputs=[new_modal],
                     queue=False, show_progress='hidden')
    create.click(management_create, [user_state, new_rating, new_comment, new_kind, new_spot,
                                    status_filter, *filters], [notice, new_comment, *outputs, new_modal, new_message, new_rating])
    user_state.change(lambda: (gr.update(visible=False), ''), outputs=[new_modal, new_message],
                      show_progress='hidden')
    user_state.change(moderation_reset, [user_state], [*outputs, notice, status_filter], show_progress='hidden')
    user_state.change(lambda: (gr.update(visible=False), '', '', None, '景区评价', gr.update(value=None), '',
                                '全部', '', '', None, '景区评价', None, ''),
                      outputs=[*editor_outputs, kind_filter, spot_filter, keyword, new_rating, new_kind, new_spot, new_comment],
                      show_progress='hidden')
