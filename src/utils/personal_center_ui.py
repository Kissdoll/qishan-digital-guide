"""Gradio 个人中心组件；账号能力由 personal_home 服务校验。"""
from types import SimpleNamespace
import gradio as gr
from src.utils import personal_home as home, chat_history


def record_updates(user, kind, index=0):
    rows, ids, index, label = home.record_page(user, kind, index)
    choices = []
    for row, key in zip(rows, ids):
        if kind == 'history':
            text, time, scenic = row
        else:
            category, text, time, scenic, rating = row
            text = category + ' · ' + rating + '　' + text
        choices.append((text + '\n' + time + ' · ' + scenic, key))
    return gr.update(choices=choices, value=None), ids, index, label


def choose_avatar(avatar, language, voice):
    languages = home.language_choices(avatar)
    language = language if language in {v for _, v in languages} else (languages[0][1] if languages else None)
    voices = home.voice_choices(avatar, language)
    _, voice = home.avatar_voices.selection(avatar, voice, language=language)
    return gr.update(choices=languages, value=language), gr.update(choices=voices, value=voice)


def choose_language(avatar, language, voice):
    voices = home.voice_choices(avatar, language)
    _, voice = home.avatar_voices.selection(avatar, voice, language=language)
    return gr.update(choices=voices, value=voice)


def build_personal_center(user_state):
    content = gr.HTML('', elem_id='personal-content')
    edit_button = gr.Button('编辑资料', size='sm', elem_id='personal-edit')
    with gr.Accordion('编辑头像与昵称', open=False, elem_id='personal-edit-form', elem_classes='personal-drawer') as edit_form:
        nickname = gr.Textbox(label='昵称', max_lines=1, info='1～20 个字符，登录账号保持原样。')
        image = gr.File(label='上传头像（PNG / JPG / WEBP，最多 5 MB）', file_types=['image'], type='filepath')
        reset_avatar = gr.Checkbox(label='恢复默认头像', value=False)
        save_profile = gr.Button('保存资料', variant='primary')
        profile_message = gr.Markdown('')
    gr.Markdown('### 个人记录', elem_classes='personal-transport')
    gr.Markdown(home.SCOPE, elem_classes=['personal-scope', 'personal-transport'])
    record_panels = []
    for kind, title, headers in [
        ('history', '我的讲解记录', ['问题摘要', '时间', '景区 / 景点']),
        ('feedback', '我的反馈', ['类型', '内容摘要', '提交时间', '景区 / 景点', '评分']),
    ]:
        with gr.Accordion(title, open=False, elem_id='personal-' + kind, elem_classes='personal-drawer'):
            gr.Markdown('点击列表中的一条记录查看详情。' + ('产品建议与游客评论分开标注，仅展示本人提交内容。' if kind == 'feedback' else ''))
            table = gr.Radio(choices=[], value=None, label=title, show_label=False,
                             elem_id='personal-' + kind + '-list', elem_classes='personal-record-list')
            ids = gr.State([])
            page_index = gr.State(0)
            with gr.Row():
                previous = gr.Button('上一页', size='sm')
                page_label = gr.Markdown('')
                following = gr.Button('下一页', size='sm')
                refresh = gr.Button('刷新记录', size='sm')
            detail = gr.HTML('')
        record_panels.append((kind, table, ids, page_index, page_label, detail))

        def bind_records(kind, table, ids, page_index, page_label, detail, previous, following, refresh):
            outputs = [table, ids, page_index, page_label, detail]
            def load_records(user, index, delta):
                try:
                    return record_updates(user, kind, index + delta) + ('',)
                except PermissionError as exc:
                    gr.Warning(str(exc))
                    return gr.update(choices=[], value=None), [], 0, '', ''
            previous.click(lambda u, i: load_records(u, i, -1), [user_state, page_index], outputs)
            following.click(lambda u, i: load_records(u, i, 1), [user_state, page_index], outputs)
            refresh.click(lambda u: load_records(u, 0, 0), [user_state], outputs)
            def select_record(user, key):
                if not key:
                    return ''
                try:
                    return chat_history.detail(user, key) if kind == 'history' else home.feedback_detail(user, key)
                except PermissionError as exc:
                    gr.Warning(str(exc))
                    return ''
            table.input(select_record, [user_state, table], detail)
        bind_records(kind, table, ids, page_index, page_label, detail, previous, following, refresh)

    from src.utils.volunteer_ui import build_personal_volunteer
    volunteer = build_personal_volunteer(user_state)

    role_content = gr.HTML('', elem_classes='personal-transport')
    with gr.Row(visible=False, elem_classes='personal-transport') as role_row:
        work_button = gr.Button('进入工作反馈', size='sm', elem_id='personal-work-entry')
    gr.Markdown('### 设置入口', elem_classes='personal-transport')
    with gr.Accordion('偏好设置', open=False, elem_id='personal-preferences', elem_classes='personal-drawer'):
        gr.Markdown('保存后立即用于后续讲解，下次登录自动恢复。可选语言由当前形象的音色库决定，部分形象仅支持普通话；切换语言时请确认对应音色。')
        defaults = home.default_preferences()
        pref_avatar = gr.Dropdown(home.avatar_names(), value=defaults['avatar'], label='数字人形象')
        pref_language = gr.Dropdown(home.language_choices(defaults['avatar']), value=defaults['language'], label='讲解语言（文字与语音）')
        pref_voice = gr.Dropdown(home.voice_choices(defaults['avatar'], defaults['language']), value=defaults['voice'], label='语音音色')
        pref_route = gr.Dropdown([('暂不设置游览偏好', home.NO_ROUTE)] + [(p['title'], p['route_id']) for p in home.current_preferences()],
                                 value=home.NO_ROUTE, label='游览偏好')
        save_preferences = gr.Button('保存并应用偏好', variant='primary')
        pref_message = gr.Markdown('')
    pref_avatar.input(choose_avatar, [pref_avatar, pref_language, pref_voice], [pref_language, pref_voice])
    pref_language.input(choose_language, [pref_avatar, pref_language, pref_voice], pref_voice)
    with gr.Accordion('账号与隐私说明', open=False, elem_id='personal-privacy', elem_classes='personal-drawer'):
        gr.Markdown('可在下方修改密码或切换账号。当前账号沿用现有账号、手机号或邮箱登录方式。'
                    '\n\n当前没有面向个人的历史清除和账号注销流程，因此暂不提供这两个操作；管理员删除登录账号不会同步删除讲解及反馈记录。')

    load_outputs = [nickname, image, reset_avatar, profile_message, edit_form, role_content, role_row]
    for _, table, ids, index, label, detail in record_panels:
        load_outputs.extend([table, ids, index, label, detail])
    load_outputs += [pref_avatar, pref_language, pref_voice, pref_route, pref_message]

    load_outputs += volunteer.outputs

    def load_center(user, avatar, voice, language, route):
        try:
            account = home.auth.current_account(user)
            role_text, visible = home.role_html(user)
            result = [account.get('nickname') or home.mask_contact(account['username']), None, False, '',
                      gr.update(open=False), role_text, gr.update(visible=visible)]
            for kind, *_ in record_panels:
                result.extend(record_updates(user, kind) + ('',))
            result += [gr.update(choices=home.avatar_names(), value=avatar),
                       gr.update(choices=home.language_choices(avatar), value=language),
                       gr.update(choices=home.voice_choices(avatar, language), value=voice),
                       gr.update(choices=[('暂不设置游览偏好', home.NO_ROUTE)] + [(p['title'], p['route_id']) for p in home.current_preferences()],
                                 value=route if route in [home.NO_ROUTE] + [p['route_id'] for p in home.current_preferences()] else home.NO_ROUTE), '']
            result.extend(volunteer.load(user))
            return tuple(result)
        except (PermissionError, ValueError) as exc:
            gr.Warning(str(exc))
            return tuple(gr.update() for _ in load_outputs)

    def clear_center():
        result = ['', None, False, '', gr.update(open=False), '', gr.update(visible=False)]
        for _ in record_panels:
            result += [gr.update(choices=[], value=None), [], 0, '', '']
        result += [gr.update(), gr.update(), gr.update(), home.NO_ROUTE, '']
        result.extend(volunteer.load(None))
        return tuple(result)
    user_state.change(clear_center, outputs=load_outputs, show_progress='hidden')
    edit_button.click(lambda: gr.update(open=True), outputs=edit_form, show_progress='hidden')
    # 提交产品建议后只刷新本人反馈与计数，不重置偏好或编辑资料。
    _, feedback_table, feedback_ids, feedback_page, feedback_label, feedback_detail = next(
        panel for panel in record_panels if panel[0] == 'feedback')
    feedback_outputs = [feedback_table, feedback_ids, feedback_page, feedback_label, feedback_detail, content]

    def refresh_product_suggestions(user):
        try:
            return record_updates(user, 'feedback') + ('', home.home_html(user))
        except PermissionError:
            return gr.update(choices=[], value=None), [], 0, '', '', ''

    return SimpleNamespace(content=content, load=load_center, load_outputs=load_outputs,
                           refresh_feedback=refresh_product_suggestions, feedback_outputs=feedback_outputs,
                           save_profile=save_profile, profile_inputs=[user_state, nickname, image, reset_avatar],
                           profile_outputs=[profile_message, content, image, reset_avatar],
                           save_preferences=save_preferences, preference_inputs=[user_state, pref_avatar, pref_language, pref_voice, pref_route],
                           pref_message=pref_message, work_button=work_button, volunteer_button=volunteer.entry)


def update_profile(user, nickname, image, reset):
    try:
        home.save_profile(user, nickname, image, reset)
        return '✅ 资料已保存。', home.home_html(user), None, False, home.entry_html(user)
    except (PermissionError, ValueError) as exc:
        return str(exc), gr.update(), gr.update(), gr.update(), gr.update()
