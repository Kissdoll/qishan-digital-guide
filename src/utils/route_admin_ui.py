"""Shared route editor for the active-area console and the complete site center."""
import re

import gradio as gr

from src.utils import route_store, visit_planner
from src.utils.user_auth import require_section


# Gradio 4 keeps its selected cell at the same row number after replacing data.
# Remember the station before moving, then reselect that station after rendering.
_CAPTURE_MOVE_SELECTION = """(value, index) => {
    const root = document.getElementById('route-admin-stops');
    const rows = value?.data || value || [];
    const cell = root?.querySelector('tbody td.focus');
    const name = cell?.parentElement?.cells[0]?.textContent.trim();
    const selected = name ? rows.findIndex(row => String(row[0]).trim() === name) : -1;
    index = selected >= 0 ? selected : Number(index || 0);
    if (root) {
        root.dataset.moveStation = String(rows[index]?.[0] || '').trim();
        root.dataset.moveColumn = String(cell?.cellIndex || 0);
    }
    return [value, index];
}"""

_RESTORE_MOVE_SELECTION = """async (value) => {
    const root = document.getElementById('route-admin-stops');
    const name = root?.dataset.moveStation;
    if (!name) return [];
    const rows = value?.data || value || [];
    const index = rows.findIndex(row => String(row[0]).trim() === name);
    if (index < 0) return [];
    // Two frames let Gradio and the virtual table apply the reordered rows.
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    for (let attempt = 0; attempt < 12; attempt++) {
        const row = Array.from(root.querySelectorAll('svelte-virtual-table-viewport tbody tr'))
            .find(row => row.cells[0]?.textContent.trim() === name);
        if (row) {
            const column = Number(root.dataset.moveColumn || 0);
            const cell = row.cells[Math.min(column, row.cells.length - 1)];
            cell.click();
            cell.scrollIntoView({block: 'nearest', inline: 'nearest'});
            return [];
        }
        const table = root.querySelector('svelte-virtual-table-viewport table');
        if (table) {
            const height = parseFloat(table.style.getPropertyValue('--bw-svt-avg-row-height'));
            if (height > 0) table.scrollTop = index * height;
        }
        await new Promise(resolve => requestAnimationFrame(resolve));
    }
    return [];
}"""


def route_choices(keyword=''):
    query = (keyword or '').strip().casefold()
    return [(visit_planner.route_display_name(r), r['id']) for r in route_store.list_routes()
            if query in ' '.join((r['name'], r['target'], r['intro'])).casefold()]


def station_rows(route):
    return [[s['spot'], s['tip']] for s in route.get('stops', [])]


def parse_stations(rows, existing=()):
    display_names = {s['spot']: s['as'] for s in existing if s.get('as')}
    result = []
    for row in rows or []:
        cells = list(row) + ['', '']
        name, tip = [str(v).strip() if v is not None else '' for v in cells[:2]]
        if not any((name, tip)):
            continue
        item = dict(spot=name, tip=tip)
        if name in display_names:
            item['as'] = display_names[name]
        result.append(item)
    return result


def move_station(rows, index, delta):
    rows = [list(row) for row in (rows or [])]
    index = int(index or 0)
    target = index + delta
    if 0 <= index < len(rows) and 0 <= target < len(rows):
        rows[index], rows[target] = rows[target], rows[index]
        index = target
    return rows, index


def build_route_admin(user_state, sync_front=None, sync_inputs=(), sync_outputs=(), site_state=None):
    centered = site_state is not None
    prefix = 'center-route-admin' if centered else 'route-admin'
    action_layout = dict(scale=0, min_width=0, elem_classes='route-admin-action') if not centered else {}
    def element(suffix):
        return prefix + '-' + suffix

    def bind(function):
        if not centered:
            return function
        def scoped(*args):
            from src.utils import scenic_sites as sites
            try:
                with sites.edit_scope(args[0], args[-1]) as account:
                    return function(account, *args[1:-1])
            except (PermissionError, ValueError, RuntimeError) as exc:
                return failure(exc)
        scoped.__name__ = 'center_' + function.__name__
        return scoped

    def inputs(*items):
        return [*items, site_state] if centered else list(items)

    with gr.TabItem('游览路线', elem_id=element('tab')) if centered else gr.TabItem('游览路线管理', elem_id=element('tab')) as tab:
        gr.Markdown('### 游览路线管理\n管理前台「游览偏好」的路线内容。保存后同步用于路线展示、数字人讲解和地图站点高亮。')
        with gr.Row():
            if centered:
                query = gr.Textbox(label='查询路线', placeholder='输入路线名称、适合人群或简介关键词', elem_id=element('query'))
                search = gr.Button('查询 / 刷新')
            create = gr.Button('新增路线', variant='primary', scale=0, min_width=0, elem_id=element('create'),
                               elem_classes='route-admin-action' if not centered else None)
        with gr.Row(elem_id=element('picker-row')):
            picker = gr.Dropdown(route_choices(), label='选择已有路线', interactive=True, elem_id=element('picker'))
        route_id, version = gr.State(''), gr.State(None)
        with gr.Row():
            name = gr.Textbox(label='路线名称', elem_id=element('name'))
            hours = gr.Number(value=2, label='预计时长（小时）', minimum=0.1, maximum=72)
            target = gr.Textbox(label='适合人群')
        headline = gr.Textbox(label='路线主题', placeholder='一句话概括游览主题')
        intro = gr.Textbox(label='路线简介', lines=3, elem_id=element('intro'))
        advice = gr.Textbox(label='游览建议', lines=3)
        with gr.Accordion('偏好展示与路线识别', open=False):
            pref_title = gr.Textbox(label='偏好名称', placeholder='例如：亲子出行；留空时使用路线名称')
            pref_subtitle = gr.Textbox(label='偏好说明', placeholder='例如：轻松节奏 · 亲子友好；留空时使用适合人群')
            aliases = gr.Textbox(label='路线别名（每行一个）', lines=3,
                                 placeholder='游客提到这些名称时，也能识别这条路线')
        gr.Markdown('#### 沿途景点与顺序\n表格从上到下就是游览顺序。可编辑本路线讲解要点；点击某行，再用按钮调整顺序或移除景点。')
        with gr.Row(elem_id=element('add-row')):
            station = gr.Dropdown([s['name'] for s in visit_planner.load_attractions()], label='添加沿途景点', interactive=True,
                                  elem_id=element('station'))
            add = gr.Button('加入路线', variant='primary', elem_id=element('add'), **action_layout)
        stops = gr.Dataframe(value=[], headers=['景点名称', '本路线讲解要点'],
                             datatype=['str', 'str'], type='array', row_count=(0, 'dynamic'),
                             col_count=(2, 'fixed'), interactive=True, wrap=True, height=360,
                             elem_id=element('stops'))
        row_index = gr.Number(value=0, precision=0, visible=False)
        with gr.Row(elem_id=element('station-actions')):
            up = gr.Button('所选景点上移', **action_layout)
            down = gr.Button('所选景点下移', **action_layout)
            remove = gr.Button('移除所选景点', **action_layout)
        with gr.Row():
            save = gr.Button('保存路线', variant='primary', elem_id=element('save'), **action_layout)
            delete = gr.Button('删除路线', variant='primary', elem_id=element('delete'), **action_layout)
            confirm = gr.Checkbox(label='确认删除当前路线', value=False)
        message = gr.Markdown('', elem_id=element('message'))
        with gr.Accordion('已保存路线预览', open=False):
            preview = gr.Markdown('请选择已有路线，或新增路线。')

        outputs = [route_id, version, name, hours, target, headline, intro, advice, aliases,
                   pref_title, pref_subtitle, stops, row_index, confirm, preview, message, picker]

        if centered:
            outputs.append(station)

        def form(route=None, notice='', keyword=''):
            route = route or {}
            rid = route.get('id', '')
            result = (rid, route.get('version'), route.get('name', ''), route.get('hours', 2),
                    route.get('target', ''), route.get('headline', ''), route.get('intro', ''),
                    route.get('advice', ''), '\n'.join(route.get('aliases', [])),
                    route.get('preference_title', ''), route.get('preference_subtitle', ''),
                    station_rows(route), 0, False,
                    visit_planner.details(rid) if rid else '填写路线资料，保存后可在这里预览。', notice,
                    gr.update(choices=route_choices(keyword), value=rid or None))
            if centered:
                from src.utils.scenic_map_data import load_all_spots
                return result + (gr.update(choices=[s['name'] for s in load_all_spots()], value=None),)
            return result

        def failure(exc):
            gr.Warning(str(exc))
            return tuple(gr.update() if component is not message else str(exc) for component in outputs)

        def load_route(user, rid):
            try:
                require_section(user, 'console')
                route = next((r for r in route_store.list_routes() if r['id'] == rid), None)
                return form(route, '已加载路线。' if route else '')
            except (PermissionError, ValueError, RuntimeError) as exc:
                return failure(exc)

        def search_routes(user, keyword, rid):
            try:
                require_section(user, 'console')
                choices = route_choices(keyword)
                selected = rid if rid in [value for _, value in choices] else (choices[0][1] if choices else '')
                route = next((r for r in route_store.list_routes() if r['id'] == selected), None)
                return form(route, f'共找到 {len(choices)} 条路线。', keyword)
            except (PermissionError, ValueError, RuntimeError) as exc:
                return failure(exc)

        def refresh_routes(user, rid):
            try:
                require_section(user, 'console')
                routes = route_store.list_routes()
                route = next((r for r in routes if r['id'] == rid), routes[0] if routes else None)
                return form(route)
            except (PermissionError, ValueError, RuntimeError) as exc:
                return failure(exc)

        def new_route(user):
            try:
                require_section(user, 'console')
                return form(notice='正在新增路线，填写资料并添加至少两个景点后保存。')
            except (PermissionError, ValueError, RuntimeError) as exc:
                return failure(exc)

        def save_route(user, rid, revision, route_name, duration, audience, theme, description,
                       suggestions, alias_text, preference_title, preference_subtitle, rows):
            try:
                require_section(user, 'console')
                original = next((r for r in route_store.list_routes() if r['id'] == rid), {})
                fields = dict(name=route_name, hours=duration, target=audience, headline=theme,
                              intro=description, advice=suggestions,
                              aliases=[a.strip() for a in re.split(r'[\n，,；;]+', alias_text or '') if a.strip()],
                              preference_title=preference_title or route_name,
                              preference_subtitle=preference_subtitle or audience,
                              stops=parse_stations(rows, original.get('stops', [])))
                route = route_store.save_route(user, rid, fields, revision)
                return form(route, '已保存，前台路线内容已同步更新。')
            except (PermissionError, ValueError, RuntimeError) as exc:
                return failure(exc)

        def delete_route(user, rid, revision, confirmed):
            try:
                if not confirmed:
                    raise ValueError('请先勾选「确认删除当前路线」。')
                route_store.delete_route(user, rid, revision)
                return form(notice='已删除路线，前台将不再提供这条路线。')
            except (PermissionError, ValueError, RuntimeError) as exc:
                return failure(exc)

        def add_station(rows, spot):
            rows = [list(row) for row in (rows or [])]
            record = next((s for s in visit_planner.load_attractions() if s['name'] == spot), None)
            if record is None:
                gr.Warning('请先选择景点。')
            elif any(row and row[0] == spot for row in rows):
                gr.Warning('该景点已经在路线中。')
            else:
                rows.append([spot, record.get('facts') or record.get('desc') or spot])
            return rows, max(0, len(rows) - 1)

        def select_station(evt: gr.SelectData):
            return int(evt.index[0])

        def remove_station(rows, index):
            rows = [list(row) for row in (rows or [])]
            index = int(index or 0)
            if 0 <= index < len(rows):
                rows.pop(index)
            return rows, max(0, min(index, len(rows) - 1))

        picker.input(bind(load_route), inputs(user_state, picker), outputs, show_progress='hidden')
        if centered:
            for event in (search.click, query.submit, tab.select):
                event(bind(search_routes), inputs(user_state, query, route_id), outputs, show_progress='hidden')
            def center_route_selection(user):
                return form()
            site_state.change(bind(center_route_selection), inputs(user_state), outputs, show_progress='hidden')
        else:
            tab.select(refresh_routes, [user_state, picker], outputs, show_progress='hidden')
        create.click(bind(new_route), inputs(user_state), outputs, show_progress='hidden')
        stops.select(select_station, outputs=row_index, show_progress='hidden')
        if centered:
            def center_add_station(user, rows, spot, selected):
                from src.utils import scenic_sites as sites
                try:
                    with sites.edit_scope(user, selected):
                        return add_station(rows, spot)
                except (PermissionError, ValueError, RuntimeError) as exc:
                    gr.Warning(str(exc))
                    return gr.update(), gr.update()
            add.click(center_add_station, [user_state, stops, station, site_state], [stops, row_index], show_progress='hidden')
        else:
            add.click(add_station, [stops, station], [stops, row_index], show_progress='hidden')
        for button, delta in ((up, -1), (down, 1)):
            button.click(lambda rows, index, delta=delta: move_station(rows, index, delta),
                         [stops, row_index], [stops, row_index], js=_CAPTURE_MOVE_SELECTION.replace('route-admin-stops', element('stops')),
                         show_progress='hidden').then(
                fn=None, inputs=[stops], outputs=[], js=_RESTORE_MOVE_SELECTION.replace('route-admin-stops', element('stops')),
                show_progress='hidden')
        remove.click(remove_station, [stops, row_index], [stops, row_index], show_progress='hidden')
        saved = save.click(bind(save_route), inputs(user_state, route_id, version, name, hours, target, headline, intro, advice,
                               aliases, pref_title, pref_subtitle, stops), outputs)
        deleted = delete.click(bind(delete_route), inputs(user_state, route_id, version, confirm), outputs)
        if sync_front is not None:
            for event in (saved, deleted):
                event.then(sync_front, sync_inputs, sync_outputs, show_progress='hidden')
    return saved, deleted
