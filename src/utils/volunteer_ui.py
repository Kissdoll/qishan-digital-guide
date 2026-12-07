"""志愿者专区与个人志愿记录；组件沿用当前 Gradio 版本。"""
from html import escape
from types import SimpleNamespace
import time
from src.utils.asr_engine import transcribe

import gradio as gr
from src.utils import volunteer_service as service, user_auth as auth


def e(value):
    return escape(str(value or ''), quote=True)


def position_html(position):
    from src.utils.scenic_map_data import load_attractions
    from src.utils.visit_planner import distance
    lat, lon = position['latitude'], position['longitude']
    spots = [s for s in load_attractions() if s.get('geo')]
    nearest = min(spots, key=lambda s: distance((lat, lon), s['geo'])) if spots else None
    nearby = (f'距{e(nearest["name"])}直线约 {round(distance((lat, lon), nearest["geo"]))} 米' if nearest else '')
    return (f'<span class="vol-position">📍 纬度 {lat:.6f}，经度 {lon:.6f} · 定位精度约 {position["accuracy"]:.0f} 米'
            f'<small>{nearby} · 定位时间：{e(position["captured_at"])}</small></span>')


def position_map(position):
    """本地坐标示意，复用项目景点经纬度；手绘导览图不可用来精确投影 GPS。"""
    from src.utils.scenic_map_data import load_attractions
    points = [(s['name'], s['geo'][0], s['geo'][1]) for s in load_attractions() if s.get('geo')]
    lat, lon = position['latitude'], position['longitude']
    points.append(('签到位置', lat, lon))
    lat0, lat1 = min(p[1] for p in points) - .0005, max(p[1] for p in points) + .0005
    lon0, lon1 = min(p[2] for p in points) - .0005, max(p[2] for p in points) + .0005
    def xy(a, b):
        return 45 + (b-lon0)/(lon1-lon0)*610, 290 - (a-lat0)/(lat1-lat0)*245
    parts = ['<figure class="vol-map"><svg viewBox="0 0 700 330" role="img" aria-label="签到位置与景点坐标示意图">',
             '<rect width="700" height="330" rx="14" fill="#f5f7fc"/>',
             '<text x="18" y="24" fill="#7d8197" font-size="12">北 ↑ · 景点坐标示意</text>']
    for name, a, b in points[:-1]:
        x, y = xy(a, b)
        parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="#9ba7bc"><title>{e(name)}</title></circle>')
    x, y = xy(lat, lon)
    parts += [f'<circle cx="{x:.2f}" cy="{y:.2f}" r="13" fill="#7264d6" opacity=".18"/>',
              f'<circle cx="{x:.2f}" cy="{y:.2f}" r="6" fill="#7264d6"><title>签到位置</title></circle>',
              f'<text x="{x-28:.2f}" y="{y-18:.2f}" fill="#5b4dba" font-size="14">签到位置</text>',
              '</svg><figcaption>蓝点为本次签到位置，灰点为景区景点。坐标示意，不代表道路或导航路线。</figcaption></figure>']
    return ''.join(parts)


def clock_html(record):
    return (f'<strong class="vol-clock" data-volunteer-clock data-session="{e(record["id"])}" '
            f'data-seconds="{service.elapsed(record)}">{service.duration(service.elapsed(record))}</strong>')


def status_html(user):
    account = auth.current_account(user, ('staff', 'volunteer'))
    if account['role'] != 'volunteer':
        return '<article class="vol-status"><h3>志愿调度工作台</h3><p>查看在岗志愿者的签到位置、服务时间，选择联系人安排工作。</p></article>', False, False
    active = next((r for r in service.own_sessions(user) if r['ended_at'] is None), None)
    if not active:
        return (f'<article class="vol-status" data-vol-account="{e(account["id"])}"><h3>尚未签到</h3>'
                '<p>点击签到后申请定位权限，取得当前位置后开始记录志愿服务。签退后可在个人中心查看记录。</p></article>', True, False)
    return (f'<article class="vol-status" data-vol-account="{e(account["id"])}"><h3>志愿服务进行中</h3>'
            f'<p>签到时间：{e(active["check_in"])}（北京时间）</p>{clock_html(active)}'
            f'{position_html(active["location"])}{position_map(active["location"])}'
            '<p class="vol-muted">显示签到时的位置；不进行后台持续定位。刷新页面或重新登录会继续计时。</p></article>', False, True)


def duty_html(user):
    account = auth.current_account(user, ('staff', 'volunteer'))
    if account['role'] == 'volunteer':
        return ''
    rows = service.on_duty(user)
    parts = [f'<h3>在岗志愿者 · {len(rows)} 人</h3><p class="vol-muted">位置为签到时采集的位置，非持续实时追踪。</p>']
    for row in rows:
        parts.append(f'<article class="vol-duty"><header><b>{e(row["username"])}</b>{clock_html(row)}</header>'
                     f'<p>签到：{e(row["check_in"])}</p>{position_html(row["location"])}</article>')
    if not rows:
        parts.append('<p>暂无在岗志愿者。</p>')
    return ''.join(parts)


def attendance_html(user):
    if auth.current_account(user, ('staff', 'volunteer'))['role'] == 'volunteer':
        return ''
    rows = service.attendance_records(user)
    parts = [f'<section id="volunteer-attendance-history" class="vol-attendance"><h3>签到签退记录 · {len(rows)} 条</h3>',
             '<p class="vol-muted">显示当前景区的历史志愿服务记录，签到、签退后即时更新。</p>']
    if not rows:
        return ''.join(parts) + '<p class="vol-empty">暂无签到签退记录。</p></section>'
    parts.append('<div class="vol-attendance-scroll" tabindex="0" aria-label="签到签退记录"><table><thead><tr>'
                 '<th>志愿者</th><th>签到时间</th><th>签退时间</th><th>服务时长</th><th>状态</th></tr></thead><tbody>')
    for row in rows:
        active = row.get('ended_at') is None
        duration = clock_html(row) if active else service.duration(service.elapsed(row))
        parts.append(f'<tr data-attendance-id="{e(row["id"])}"><td>{e(row["username"])}</td>'
                     f'<td>{e(row.get("check_in"))}</td><td>{e(row.get("check_out")) if not active else "尚未签退"}</td>'
                     f'<td>{duration}</td><td>{"服务中" if active else "已签退"}</td></tr>')
    parts.append('</tbody></table></div></section>')
    return ''.join(parts)


def messages_html(user, target, limit=100):
    if not target:
        return '<p class="vol-empty">选择联系人后查看调度对话。</p>'
    account, contact = service.peer(user, target)
    rows = service.conversation(user, target)
    limit = max(100, min(int(limit or 100), 100000))
    parts = [f'<h3>与 {e(contact["username"])} 的调度对话</h3>', f'<p class="vol-muted">已显示 {min(limit, len(rows))} / {len(rows)} 条 · 新消息即时同步</p>']
    for row in rows[-limit:]:
        own = row['sender_id'] == account['id']
        parts.append(f'<article class="vol-message {"own" if own else ""}"><header><b>{e(row["sender_username"])}'
                     f' · {e(auth.role_label(row["sender_role"]))}</b><small>{e(row["timestamp"])}</small></header>'
                     f'<p>{e(row["content"])}</p>')
        from src.utils.volunteer_media import data_uri
        for image in row.get('images') or []:
            uri = data_uri(image)
            parts.append(f'<img class="vol-message-image" src="{uri}" alt="调度消息图片" />' if uri else '<p class="vol-muted">图片暂不可用</p>')
        parts.append('</article>')
    return ''.join(parts) if rows else ''.join(parts) + '<p class="vol-empty">暂无消息，可发送工作安排或主动联系工作人员。</p>'


def build_volunteer_panel(user_state):
    gr.Markdown('# 志愿者专区\n志愿服务签到与签退 · 景区工作调度')
    sandbox = gr.HTML('', visible=False, elem_id='volunteer-sandbox-host')
    live_config = gr.HTML('', elem_id='volunteer-live-config')
    live_token = gr.State('')
    activity_signal = gr.Textbox('', visible=False, elem_id='volunteer-activity-signal')
    with gr.Column(visible=False, elem_id='volunteer-real-panel') as real_panel:
        gr.HTML('<p id="volunteer-live-status" class="vol-muted" role="status" aria-live="polite"></p>')
        notice = gr.Markdown('', elem_id='volunteer-notice')
        status = gr.HTML('', elem_id='volunteer-status')
        with gr.Row():
            checkin = gr.Button('签到 · 获取当前位置', variant='primary', interactive=False, elem_id='volunteer-check-in')
            checkout = gr.Button('签退 · 保存志愿记录', interactive=False, elem_id='volunteer-check-out')
            refresh = gr.Button('刷新专区', elem_id='volunteer-refresh')
        gr.HTML('<p id="volunteer-location-message" role="status" aria-live="polite"></p>')
        signal = gr.Textbox('', show_label=False, elem_id='volunteer-location-signal')
        duty = gr.HTML('', elem_id='volunteer-on-duty')
        gr.Markdown('### 志愿者对话通道')
        target = gr.Dropdown([], value=None, label='调度联系人', interactive=True, elem_id='volunteer-contact')
        messages = gr.HTML('', elem_id='volunteer-messages')
        limit = gr.State(100)
        older = gr.Button('查看更早消息', size='sm')
        pending_images = gr.State([])
        preview = gr.Gallery([], label='待发送图片', height=120, columns=4, object_fit='contain', interactive=False,
                             visible=False, elem_id='volunteer-image-preview')
        clear_images = gr.Button('清除待发送图片', size='sm', visible=False, elem_id='volunteer-clear-images')
        with gr.Row(elem_id='volunteer-composer', elem_classes='vol-composer'):
            attachment = gr.UploadButton('+', file_types=['image'], file_count='multiple', type='filepath',
                                         scale=0, min_width=48, elem_id='volunteer-attach')
            draft = gr.Textbox(label='消息 / 志愿工作安排', show_label=False, container=False, lines=1, max_lines=6,
                              placeholder='与所选联系人沟通工作安排（最多 2000 字）', elem_id='volunteer-draft')
            audio = gr.Audio(label='语音输入', type='filepath', sources=['microphone'], show_label=False,
                             scale=0, min_width=48, elem_id='volunteer-voice')
            send = gr.Button('发送调度消息', variant='primary', scale=0, min_width=48, elem_id='volunteer-send')
        attendance = gr.HTML('', elem_id='volunteer-staff-attendance')
    outputs = [status, checkin, checkout, duty, target, messages, attendance]

    def volunteer_refresh(user, selected=None, count=100):
        try:
            body, can_in, can_out = status_html(user)
            choices = [(r['username'] + ' · ' + auth.role_label(r['role']), r['id']) for r in service.contacts(user)]
            chosen = selected if selected in {key for _, key in choices} else None
            return (body, gr.update(visible=auth.current_account(user)['role'] == 'volunteer', interactive=can_in),
                    gr.update(visible=auth.current_account(user)['role'] == 'volunteer', interactive=can_out),
                    duty_html(user), gr.update(choices=choices, value=chosen), messages_html(user, chosen, count),
                    attendance_html(user))
        except (PermissionError, ValueError, RuntimeError) as exc:
            return (f'<p>{e(exc)}</p>', gr.update(interactive=False), gr.update(interactive=False), '',
                    gr.update(choices=[], value=None), '', '')

    inputs = [user_state, target, limit]
    def volunteer_upload(user, paths, pending):
        try:
            auth.current_account(user, ('staff', 'volunteer'))
            images = list(dict.fromkeys([*(pending or []), *(paths or [])]))
            from src.utils.volunteer_media import prepare
            prepare(images)
            return images, gr.update(value=images, visible=bool(images)), gr.update(visible=bool(images)), ''
        except (PermissionError, ValueError, OSError) as exc:
            return gr.update(), gr.update(), gr.update(), str(exc)
    attachment.upload(volunteer_upload, [user_state, attachment, pending_images],
                      [pending_images, preview, clear_images, notice], show_progress='hidden')

    def clear_volunteer_composer():
        return [], gr.update(value=[], visible=False), None, None, gr.update(visible=False)
    media_outputs = [pending_images, preview, attachment, audio, clear_images]
    clear_images.click(clear_volunteer_composer, [], media_outputs, show_progress='hidden')
    user_state.change(clear_volunteer_composer, [], media_outputs, show_progress='hidden')

    def volunteer_voice_to_text(user, path, text):
        try:
            auth.current_account(user, ('staff', 'volunteer'))
            recognized = transcribe(path) if path else ''
            if not recognized:
                return gr.update(), '未识别到语音，请重试或输入文字。', None
            combined = ((text or '').strip() + ' ' + recognized.strip()).strip()
            if len(combined) > 2000:
                raise ValueError('消息最多 2000 字，请先精简文字。')
            return combined, '', None
        except (PermissionError, ValueError, RuntimeError, OSError) as exc:
            return gr.update(), str(exc), None
    audio.stop_recording(volunteer_voice_to_text, [user_state, audio, draft], [draft, notice, audio], show_progress='hidden')
    refresh.click(volunteer_refresh, inputs, outputs, show_progress='hidden')
    activity_signal.input(volunteer_refresh, inputs, outputs, show_progress='hidden', trigger_mode='always_last')

    def volunteer_select(user, selected):
        result = volunteer_refresh(user, selected, 100)
        return (*result, '', 100, '')
    target.input(volunteer_select, [user_state, target], [*outputs, draft, limit, notice], show_progress='hidden').then(
        clear_volunteer_composer, [], media_outputs, show_progress='hidden')

    def volunteer_more(user, selected, count):
        count = min(100000, int(count or 100) + 100)
        try:
            return messages_html(user, selected, count), count
        except (PermissionError, ValueError, RuntimeError) as exc:
            return f'<p>{e(exc)}</p>', 100
    older.click(volunteer_more, inputs, [messages, limit], show_progress='hidden')

    def volunteer_check_in(user, raw, selected, count):
        try:
            service.check_in(user, raw)
            message = '✅ 已签到，志愿服务开始计时。'
        except (PermissionError, ValueError, RuntimeError) as exc:
            message = str(exc)
        return (message, '', *volunteer_refresh(user, selected, count))
    signal.input(volunteer_check_in, [user_state, signal, target, limit], [notice, signal, *outputs], show_progress='hidden')

    def volunteer_check_out(user, selected, count):
        try:
            row = service.check_out(user)
            message = '✅ 已签退，本次志愿时长 ' + service.duration(row['duration_seconds']) + '，记录已保存至个人中心。'
        except (PermissionError, ValueError, RuntimeError) as exc:
            message = str(exc)
        return (message, *volunteer_refresh(user, selected, count))
    checkout.click(volunteer_check_out, inputs, [notice, *outputs], show_progress='hidden')

    def volunteer_send(user, selected, text, count, images=None):
        try:
            service.send_message(user, selected, text, images=images)
            message, text = '✅ 调度消息已发送。', ''
            media = clear_volunteer_composer()
        except (PermissionError, ValueError, RuntimeError, OSError) as exc:
            message = str(exc)
            media = tuple(gr.update() for _ in media_outputs)
        return (message, text, *volunteer_refresh(user, selected, count), *media)
    send.click(volunteer_send, [user_state, target, draft, limit, pending_images], [notice, draft, *outputs, *media_outputs], show_progress='hidden')
    draft.submit(volunteer_send, [user_state, target, draft, limit, pending_images], [notice, draft, *outputs, *media_outputs], show_progress='hidden')

    def volunteer_reset(user):
        return (*volunteer_refresh(user), '', '', '', 100)
    user_state.change(volunteer_reset, [user_state], [*outputs, notice, draft, signal, limit], show_progress='hidden')

    from src.utils.volunteer_events import HUB
    from src.utils.volunteer_sandbox import sandbox_html

    def volunteer_live_access(user, previous):
        HUB.revoke(previous)
        try:
            account = auth.require_section(user, 'volunteer')
            if account['role'] == 'developer':
                return gr.update(visible=False), gr.update(visible=True, value=sandbox_html()), '', ''
            token = HUB.issue(user)
            return (gr.update(visible=True), gr.update(visible=False, value=''),
                    '<span hidden data-volunteer-live-token="' + e(token) + '"></span>', token)
        except PermissionError:
            return gr.update(visible=False), gr.update(visible=False, value=''), '', ''
    user_state.change(volunteer_live_access, [user_state, live_token], [real_panel, sandbox, live_config, live_token], queue=False, show_progress='hidden')
    return SimpleNamespace(refresh=volunteer_refresh, inputs=inputs, outputs=outputs)


def history_page(user, page=0):
    account = auth.current_account(user)
    rows = service.own_sessions(user)
    page = max(0, min(int(page or 0), max(0, (len(rows)-1)//10)))
    choices = [(f'{r["check_in"]} · {"服务中" if r["ended_at"] is None else "已完成"} · {service.duration(service.elapsed(r))}', r['id'])
               for r in rows[page*10:page*10+10]]
    complete = [r for r in rows if r['ended_at'] is not None]
    total = sum(r['duration_seconds'] for r in complete)
    active = any(r['ended_at'] is None for r in rows)
    return (gr.update(visible=account['role'] == 'volunteer' or bool(rows)),
            f'已完成 {len(complete)} 次 · 累计时长 {service.duration(total)} · 共 {len(rows)} 条 · 第 {page+1}/{max(1,(len(rows)+9)//10)} 页',
            gr.update(choices=choices, value=None), page, '', gr.update(visible=active))


def build_personal_volunteer(user_state):
    with gr.Accordion('我的志愿记录', open=False, visible=False, elem_id='personal-volunteer', elem_classes='personal-drawer') as panel:
        summary = gr.Markdown('')
        records = gr.Radio([], label='志愿服务记录', interactive=True, elem_id='personal-volunteer-records')
        page = gr.State(0)
        with gr.Row():
            previous = gr.Button('上一页', size='sm')
            following = gr.Button('下一页', size='sm')
            refresh = gr.Button('刷新志愿记录', size='sm')
        detail = gr.HTML('', elem_id='personal-volunteer-detail')
        finish = gr.Button('签退当前服务', visible=False)
        notice = gr.Markdown('')
    entry = gr.Button('进入志愿者专区', visible=False, elem_id='personal-volunteer-entry')
    outputs = [panel, summary, records, page, detail, finish]

    def load_history(user, index=0):
        try:
            return history_page(user, index)
        except (PermissionError, ValueError, RuntimeError):
            return gr.update(visible=False), '', gr.update(choices=[], value=None), 0, '', gr.update(visible=False)
    previous.click(lambda u, p: load_history(u, p-1), [user_state, page], outputs, show_progress='hidden')
    following.click(lambda u, p: load_history(u, p+1), [user_state, page], outputs, show_progress='hidden')
    refresh.click(load_history, [user_state], outputs, show_progress='hidden')

    def volunteer_history_detail(user, key):
        try:
            row = next((r for r in service.own_sessions(user) if r['id'] == key), None)
            if not row:
                return ''
            return (f'<article class="vol-status"><h3>志愿服务记录</h3><p>签到：{e(row["check_in"])}</p>'
                    f'<p>签退：{e(row["check_out"] or "服务进行中")}（北京时间）</p>'
                    f'<p>服务时长：{service.duration(service.elapsed(row))}</p>'
                    f'{position_html(row["location"])}{position_map(row["location"])}</article>')
        except (PermissionError, ValueError, RuntimeError) as exc:
            return f'<p>{e(exc)}</p>'
    records.input(volunteer_history_detail, [user_state, records], detail, show_progress='hidden')

    def volunteer_history_finish(user):
        try:
            service.check_out(user)
            message = '✅ 已签退，志愿记录已保存。'
        except (PermissionError, ValueError, RuntimeError) as exc:
            message = str(exc)
        return (message, *load_history(user))
    finish.click(volunteer_history_finish, [user_state], [notice, *outputs], show_progress='hidden')

    def volunteer_personal_reset(user):
        try:
            allowed = auth.can_open(auth.current_account(user)['role'], 'volunteer')
        except PermissionError:
            allowed = False
        return (*load_history(user), gr.update(visible=allowed), '')
    user_state.change(volunteer_personal_reset, [user_state], [*outputs, entry, notice], show_progress='hidden')
    return SimpleNamespace(load=load_history, outputs=outputs, entry=entry)
