"""Developer-only service-area profiles, map marking and activation."""
import re
import uuid
from html import escape
from pathlib import Path

import gradio as gr
from PIL import Image, ImageOps

from src.utils import scenic_sites as sites

FIELDS = ('name', 'intro', 'address', 'opening', 'tickets', 'transport', 'contact', 'knowledge')
PRESENTATION = ('login_title', 'login_subtitle', 'login_tagline', 'sidebar_note', 'footer_text', 'welcome_title', 'welcome_text')


def choices():
    current = sites.active_id()
    return [(s['name'] + ('（当前启用）' if s['id'] == current else ''), s['id']) for s in sites.list_sites()]


def _asset(path):
    return str(sites.ROOT / 'assets' / path) if path else None


def _upload(path, existing, guide=False):
    if not path:
        return '', []
    if existing and Path(path).resolve() == Path(_asset(existing)).resolve():
        return existing, None
    path = Path(path)
    if path.stat().st_size > 15 * 1024 * 1024:
        raise ValueError('图片不能超过15 MB。')
    with Image.open(path) as original:
        image = ImageOps.exif_transpose(original).convert('RGB')
        if guide and max(image.size) > 8000:
            raise ValueError('导览图的宽高不能超过8000像素。')
        if not guide:
            image.thumbnail((1800, 1800))
        target = sites.ROOT / 'assets' / 'scenics' / 'managed' / (uuid.uuid4().hex + '.jpg')
        target.parent.mkdir(parents=True, exist_ok=True)
        image.save(target, 'JPEG', quality=92)
        return target.relative_to(sites.ROOT / 'assets').as_posix(), list(image.size)


def build_site_admin(user_state):
    from src.utils.route_admin_ui import build_route_admin
    from src.utils.scenic_point_editor import editor_html, save_point, CAPTURE_DRAFT
    with gr.TabItem('景区管理中心', visible=False, elem_id='scenic-sites-tab') as tab:
        gr.Markdown('### 景区管理中心\n选择景区后维护信息、景点图文、地图标点和游览路线。未启用景区也可编辑，保存不会切换当前服务景区。')
        active = gr.Markdown('')
        with gr.Row(elem_id='scenic-site-selector-row'):
            picker = gr.Dropdown(choices(), label='选择景区资料', interactive=True, elem_id='scenic-site-picker')
        sid, revision = gr.State(''), gr.State(None)
        with gr.Row(elem_id='scenic-site-profile-actions'):
            create = gr.Button('新增景区', variant='primary', scale=0, min_width=0, elem_id='scenic-site-create')
            save = gr.Button('保存景区信息、封面与页面文案', variant='primary', scale=0, min_width=0, elem_id='scenic-site-save')
            activate = gr.Button('启用所选景区', variant='primary', scale=0, min_width=0, elem_id='scenic-site-activate')
            confirmed = gr.Checkbox(label='确认将应用切换到所选景区', value=False)
        with gr.Tabs(elem_id='scenic-site-content-tabs'):
            with gr.TabItem('景区信息'):
                components = [gr.Textbox(label=label, lines=lines, elem_id='scenic-site-' + key)
                              for key, label, lines in (
                                  ('name', '景区名称', 1), ('intro', '景区简介', 3), ('address', '地址', 1),
                                  ('opening', '开放与预约说明', 2), ('tickets', '票务说明', 2), ('transport', '交通说明', 2),
                                  ('contact', '联系方式', 1), ('knowledge', '补充讲解资料', 8))]
                rules = gr.Textbox(label='参观须知', lines=4, elem_id='scenic-site-rules')
            with gr.TabItem('景点与地图'):
                with gr.Row(equal_height=True, elem_id='scenic-site-image-uploads'):
                    cover = gr.Image(type='filepath', label='景区封面（上传后自动保存）', height=384,
                                     interactive=True, sources=['upload'], elem_id='scenic-site-cover', elem_classes='scenic-site-upload')
                    guide = gr.Image(type='filepath', label='导览图（上传后点击上方保存）', height=384,
                                     interactive=True, sources=['upload'], elem_id='scenic-site-guide', elem_classes='scenic-site-upload')
                gr.Markdown('从下拉框选择景点，在下方编辑资料；选择“＋ 新增景点”可添加景点。被路线使用的景点需先从路线移除，才能删除或更名。')
                with gr.Row(elem_id='scenic-site-point-picker-row'):
                    point = gr.Dropdown([], label='选择景点', interactive=True, scale=0, min_width=180,
                                        elem_id='scenic-site-photo-spot')
                    marker_open = gr.Button('打开地图 · 开发人员手动标点', variant='primary', elem_id='scenic-site-marker-entry')
                with gr.Accordion('景点名称', open=False, elem_id='scenic-site-spot-name-section', elem_classes='scenic-spot-field'):
                    spot_name = gr.Textbox(label='景点名称', show_label=False, elem_id='scenic-site-spot-name')
                with gr.Accordion('景点介绍', open=False, elem_id='scenic-site-spot-description-section', elem_classes='scenic-spot-field'):
                    spot_description = gr.Textbox(label='景点介绍', show_label=False, lines=4, elem_id='scenic-site-spot-description')
                with gr.Accordion('景点别名', open=False, elem_id='scenic-site-spot-aliases-section', elem_classes='scenic-spot-field'):
                    spot_aliases = gr.Textbox(label='景点别名（分号分隔）', show_label=False, placeholder='多个别名请用分号分隔', elem_id='scenic-site-spot-aliases')
                with gr.Accordion('景点讲解资料', open=False, elem_id='scenic-site-spot-facts-section', elem_classes='scenic-spot-field'):
                    spot_facts = gr.Textbox(label='景点讲解资料', show_label=False, lines=5, elem_id='scenic-site-spot-facts')
                spot_fields = [spot_name, spot_description, spot_aliases, spot_facts]
                with gr.Accordion('景点图片', open=False, elem_id='scenic-site-photo-section', elem_classes='scenic-spot-field'):
                    gr.Markdown('第一张作为景点封面。大图保持完整比例，支持切换及全屏查看。')
                    gallery = gr.Gallery(label='当前景点图片', columns=4, height=480, object_fit='contain',
                                         preview=True, selected_index=0, allow_preview=True, show_fullscreen_button=True,
                                         elem_id='scenic-site-photos')
                    image_index = gr.State(0)
                    uploads = gr.File(label='新增景点图片（支持多张，每张不超过15MB）', file_count='multiple', file_types=['image'])
                    with gr.Row():
                        upload_images = gr.Button('保存新增图片', elem_id='scenic-site-photo-add')
                        first_image = gr.Button('将选中图片设为景点封面')
                        delete_image = gr.Button('移除选中图片')
                with gr.Row():
                    save_spot = gr.Button('保存景点资料', variant='primary', scale=0, min_width=0, elem_id='scenic-site-spot-save')
                    delete_spot = gr.Button('删除所选景点', variant='primary', scale=0, min_width=0, elem_id='scenic-site-spot-delete')
                    confirm_delete = gr.Checkbox(label='确认删除所选景点', value=False)
                with gr.Column(visible=False, elem_id='scenic-site-marker-dialog') as marker_dialog:
                    with gr.Row(elem_id='scenic-site-marker-header'):
                        gr.Markdown('### 开发人员手动标点')
                        marker_close = gr.Button('关闭标点窗口', size='sm', scale=0, min_width=110, elem_id='scenic-site-marker-close')
                    gr.Markdown('选择一个已保存的景点，切换真实地图或导览图，点击位置，再保存当前标点。导览图需先上传并保存。地图查找只移动视野，不会自动替景点选点。')
                    with gr.Row(elem_id='scenic-site-marker-picker-row'):
                        marker_point = gr.Dropdown([], label='选择景点', interactive=True, scale=0, min_width=180,
                                                   elem_id='scenic-site-marker-spot')
                    marker_status = gr.Markdown('', elem_id='scenic-site-marker-status')
                    marker = gr.HTML('', elem_id='scenic-site-marker')
                    marker_raw = gr.Textbox(value='', visible=False)
                    with gr.Row(elem_id='scenic-site-marker-actions'):
                        save_marker = gr.Button('保存当前标点', variant='primary', elem_id='scenic-site-marker-save')
                        clear_geo = gr.Button('清除真实地图标点')
                        clear_px = gr.Button('清除导览图标点')
                    marker_notice = gr.Markdown('', elem_id='scenic-site-marker-notice')
                gr.Markdown('景点、图片、标点及路线均使用各自按钮即时保存。移除图片只解除关联，保留磁盘素材。')
            mutation_events = list(build_route_admin(user_state, site_state=sid))
            with gr.TabItem('页面文案'):
                presentations = [gr.Textbox(label=label, lines=2, elem_id='scenic-site-' + key)
                                 for key, label in zip(PRESENTATION, ('登录页标题', '登录页副标题', '登录页标语', '侧边栏说明', '页脚文字', '导游欢迎标题', '导游欢迎说明'))]
        message = gr.Markdown('', elem_id='scenic-site-message')
        outputs = [sid, revision, *components, cover, guide, point, message, picker, active, confirmed,
                   rules, *presentations, gallery, image_index, uploads, *spot_fields, confirm_delete, marker_status, marker, marker_notice, marker_point]
        base_components = [*components, cover, guide, rules, *presentations]
        cover_outputs = [revision, cover, message, marker]

        def resolve_spot(site, key):
            return next((s for s in site.get('spots', []) if s.get('id') == key or s['name'] == key), {})

        def photos(site, key):
            return [_asset(p) for p in resolve_spot(site, key).get('images', []) if Path(_asset(p)).is_file()]

        def marker_choices(site, key):
            return gr.update(choices=[(s['name'], s['id']) for s in site.get('spots', [])],
                             value=resolve_spot(site, key).get('id'))

        def spot_values(site, key):
            spot = resolve_spot(site, key)
            status = ('真实地图：' + ('已标点' if spot.get('geo') else '待标点') + '；导览图：' +
                      ('已标点' if spot.get('px') else '待标点')) if spot else '请先选择或保存一个景点。'
            return (spot.get('name', ''), spot.get('desc', ''), '；'.join(spot.get('aliases', [])), spot.get('facts', ''),
                    False, status, editor_html(site, spot.get('id')))

        def form(site=None, notice='', selected_point=None, preserve_base=False, blank_spot=False):
            site = site or {}
            spots = site.get('spots', [])
            chosen = resolve_spot(site, selected_point)
            key = None if blank_spot else chosen.get('id') or (spots[0]['id'] if spots else None)
            values = (site.get('id', ''), site.get('version'), *(site.get(k, '') for k in FIELDS),
                      _asset(site.get('cover')), _asset(site.get('guide_image')),
                      gr.update(choices=[(s['name'], s['id']) for s in spots] + [('＋ 新增景点', '__new__')], value=key), notice,
                      gr.update(choices=choices(), value=site.get('id')), '**当前服务景区：** ' + escape(sites.active_name()),
                      False, site.get('rules', ''), *(site.get(k, '') for k in PRESENTATION), gr.update(value=photos(site, key), selected_index=0), 0, None,
                      *spot_values(site, key), notice, marker_choices(site, key))
            if preserve_base:
                values = tuple(gr.update() if component in base_components else value for component, value in zip(outputs, values))
            return values

        def failed(exc):
            gr.Warning(str(exc))
            return tuple(str(exc) if component in (message, marker_notice) else gr.update() for component in outputs)

        def load_site(user, selected):
            try:
                sites.require_developer(user)
                return form(sites.editable_site(selected or sites.active_id()))
            except (PermissionError, ValueError, RuntimeError) as exc:
                return failed(exc)

        def new_site(user):
            try:
                sites.require_developer(user)
                return form(notice='填写景区名称后保存，再添加景点、图片和路线。')
            except (PermissionError, ValueError, RuntimeError) as exc:
                return failed(exc)

        def save_site(user, selected, version, *values):
            try:
                sites.require_developer(user)
                fields = dict(zip(FIELDS, values[:len(FIELDS)]))
                old = sites.editable_site(selected) if selected else {}
                picture, map_image, rule_text, *extras = values[len(FIELDS):]
                fields['spots'] = old.get('spots', [])
                fields['cover'], _ = _upload(picture, old.get('cover', ''))
                fields['guide_image'], dimensions = _upload(map_image, old.get('guide_image', ''), True)
                fields['guide_size'] = dimensions if dimensions is not None else old.get('guide_size', [])
                fields.update(zip(PRESENTATION, extras))
                fields.update(rules=rule_text, content_managed=True)
                site = sites.save_site(user, selected, fields, version)
                return form(site, '景区信息、封面和页面文案已保存。景点、图片、标点与路线使用各自按钮保存。')
            except (PermissionError, ValueError, RuntimeError, OSError) as exc:
                return failed(exc)

        def activate_site(user, selected, confirm):
            try:
                sites.require_developer(user)
                if not confirm:
                    raise ValueError('请先勾选切换确认。')
                site = sites.activate_site(user, selected)
                return form(sites.editable_site(site['id']), '已启用「' + site['name'] + '」，服务景区已切换，页面正在重新载入。')
            except (PermissionError, ValueError, RuntimeError) as exc:
                return failed(exc)

        def save_center_cover(user, selected, version, picture, key=None):
            try:
                sites.require_developer(user)
                if not selected:
                    raise ValueError('请先填写景区名称并保存，再上传封面。')
                site = sites.editable_site(selected)
                if site['version'] != version:
                    raise ValueError('资料已更新，请重新加载后再上传封面。')
                if not picture:
                    raise ValueError('请先选择封面图片。')
                stored, _ = _upload(picture, site.get('cover', ''))
                saved = sites.save_site(user, selected, dict(site, cover=stored, content_managed=True), version)
                return (saved['version'], gr.update(value=_asset(saved['cover']), interactive=True),
                        '景区封面已自动保存，前台页面已同步更新。', editor_html(saved, key))
            except (PermissionError, ValueError, RuntimeError, OSError) as exc:
                gr.Warning(str(exc))
                return gr.update(), gr.update(), str(exc), gr.update()

        def open_center_marker(user, selected, key):
            try:
                sites.require_developer(user)
                if not resolve_spot(sites.editable_site(selected), key):
                    raise ValueError('请先保存并选择一个景点，再进入手动标点。')
                return gr.update(visible=True), ''
            except (PermissionError, ValueError, RuntimeError) as exc:
                gr.Warning(str(exc))
                return gr.update(visible=False), str(exc)

        def load_center_spot(user, selected, key):
            try:
                sites.require_developer(user)
                site = sites.editable_site(selected)
                return (*spot_values(site, key), gr.update(value=photos(site, key), selected_index=0), 0,
                        marker_choices(site, key), '')
            except (PermissionError, ValueError, RuntimeError) as exc:
                gr.Warning(str(exc))
                return ('', '', '', '', False, '', '', [], 0, gr.update(choices=[], value=None), '')

        def choose_center_marker_spot(user, selected, key):
            try:
                sites.require_developer(user)
                spot = resolve_spot(sites.editable_site(selected), key)
                if not spot:
                    raise ValueError('请选择一个已保存的景点。')
                return gr.update(value=spot['id'])
            except (PermissionError, ValueError, RuntimeError) as exc:
                gr.Warning(str(exc))
                return gr.update()

        def save_center_spot(user, selected, version, key, name, description, aliases, facts):
            try:
                sites.require_developer(user)
                site = sites.editable_site(selected)
                record = resolve_spot(site, key)
                item = dict(record, name=name, desc=description, aliases=[s.strip() for s in re.split(r'[；;，,\n]', aliases or '') if s.strip()], facts=facts or description)
                if record:
                    site['spots'] = [item if s['id'] == record['id'] else s for s in site['spots']]
                else:
                    site['spots'].append(item)
                site['content_managed'] = True
                saved = sites.save_site(user, selected, site, version)
                spot = next(s for s in saved['spots'] if s['name'] == name.strip())
                return form(saved, '景点资料已保存，前后台同步更新。', spot['id'], preserve_base=True)
            except (PermissionError, ValueError, RuntimeError, OSError) as exc:
                return failed(exc)

        def delete_center_spot(user, selected, version, key, confirm):
            try:
                sites.require_developer(user)
                if not confirm:
                    raise ValueError('请先勾选删除景点确认。')
                site = sites.editable_site(selected)
                record = resolve_spot(site, key)
                if not record:
                    raise ValueError('请选择已有景点。')
                site['spots'] = [s for s in site['spots'] if s['id'] != record['id']]
                site['content_managed'] = True
                return form(sites.save_site(user, selected, site, version), '景点已删除。', preserve_base=True)
            except (PermissionError, ValueError, RuntimeError, OSError) as exc:
                return failed(exc)

        def save_center_point(user, selected, version, key, draft, modal_key=None):
            try:
                if modal_key is not None and modal_key != key:
                    raise ValueError('景点切换中，请等待地图更新后再保存或清除标点。')
                site = save_point(user, selected, version, key, draft)
                return form(site, '标点已保存，前台景区地图已同步更新。', key, preserve_base=True)
            except (PermissionError, ValueError, RuntimeError, OSError) as exc:
                return failed(exc)

        def clear_point(user, selected, version, key, kind, modal_key=None):
            return save_center_point(user, selected, version, key,
                                     dict(site_id=selected, spot_id=key, version=version, kind=kind, value=None), modal_key)
        def clear_center_geo(user, selected, version, key, modal_key=None):
            return clear_point(user, selected, version, key, 'geo', modal_key)
        def clear_center_px(user, selected, version, key, modal_key=None):
            return clear_point(user, selected, version, key, 'px', modal_key)

        def change_center_photos(user, selected, version, key, files, index, action):
            try:
                sites.require_developer(user)
                site = sites.editable_site(selected)
                if site.get('version') != version:
                    raise ValueError('资料已更新，请先重新加载后操作图片。')
                record = resolve_spot(site, key)
                if not record:
                    raise ValueError('请先保存并选择景点。')
                pictures = list(record.get('images', []))
                if action == 'add':
                    from src.utils.scenic_admin import _store_image
                    if not files:
                        raise ValueError('请先上传图片。')
                    pictures.extend(_store_image(path) for path in files)
                elif pictures:
                    picture = pictures.pop(max(0, min(int(index or 0), len(pictures) - 1)))
                    if action == 'first':
                        pictures.insert(0, picture)
                else:
                    raise ValueError('当前景点没有可操作的图片。')
                record['images'] = pictures
                site['content_managed'] = True
                saved = sites.save_site(user, selected, site, version)
                return form(saved, '景点图片已保存，前后台已同步。', record['id'], preserve_base=True)
            except (PermissionError, ValueError, RuntimeError, OSError) as exc:
                return failed(exc)

        def add_center_photos(user, selected, version, key, files, index):
            return change_center_photos(user, selected, version, key, files, index, 'add')
        def remove_center_photo(user, selected, version, key, files, index):
            return change_center_photos(user, selected, version, key, files, index, 'remove')
        def first_center_photo(user, selected, version, key, files, index):
            return change_center_photos(user, selected, version, key, files, index, 'first')
        def select_center_photo(evt: gr.SelectData):
            return evt.index

        picker.input(load_site, [user_state, picker], outputs, show_progress='hidden')
        tab.select(load_site, [user_state, picker], outputs, show_progress='hidden')
        create.click(new_site, [user_state], outputs, show_progress='hidden')
        mutation_events.extend([
            save.click(save_site, [user_state, sid, revision, *components, cover, guide, rules, *presentations], outputs),
            cover.upload(save_center_cover, [user_state, sid, revision, cover, point], cover_outputs, show_progress='hidden'),
            activate.click(activate_site, [user_state, sid, confirmed], outputs),
        ])
        # Only human input in the modal writes the canonical outside selection.
        # Programmatic modal updates therefore cannot form a change-event loop.
        point.change(load_center_spot, [user_state, sid, point],
                     [*spot_fields, confirm_delete, marker_status, marker, gallery, image_index, marker_point, marker_notice], show_progress='hidden')
        marker_point.input(choose_center_marker_spot, [user_state, sid, marker_point], [point], show_progress='hidden')
        marker_open.click(open_center_marker, [user_state, sid, point], [marker_dialog, marker_notice], show_progress='hidden')
        marker_close.click(lambda: gr.update(visible=False), outputs=[marker_dialog], show_progress='hidden')
        mutation_events.extend([
            save_spot.click(save_center_spot, [user_state, sid, revision, point, *spot_fields], outputs),
            delete_spot.click(delete_center_spot, [user_state, sid, revision, point, confirm_delete], outputs),
            save_marker.click(save_center_point, [user_state, sid, revision, point, marker_raw, marker_point], outputs, js=CAPTURE_DRAFT),
            clear_geo.click(clear_center_geo, [user_state, sid, revision, point, marker_point], outputs),
            clear_px.click(clear_center_px, [user_state, sid, revision, point, marker_point], outputs),
        ])
        gallery.select(select_center_photo, outputs=image_index, show_progress='hidden')
        for button, function in ((upload_images, add_center_photos), (delete_image, remove_center_photo), (first_image, first_center_photo)):
            mutation_events.append(button.click(function, [user_state, sid, revision, point, uploads, image_index], outputs))

        def access(user):
            try:
                sites.require_developer(user)
                return gr.update(visible=True)
            except PermissionError:
                return gr.update(visible=False)
        user_state.change(access, [user_state], [tab], queue=False, show_progress='hidden')
    return mutation_events
