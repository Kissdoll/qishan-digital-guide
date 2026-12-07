"""按讲解语言配置形象音色库和编辑语音音色。"""
import gradio as gr
from src.utils import avatar_voices as voices, personal_home as home


def build_voice_admin(user_state, names, selected_avatar, frontend_language, frontend_voice,
                      admin_tab, avatar_events):
    languages = [(label, key) for key, label in voices.LANGUAGES.items()]
    initial_gender = voices.config(home.LIVE)['gender']
    choices, ids, default = voices.language_config(home.LIVE, 'zh-CN')
    with gr.Row(elem_id='admin-voice-management'):
        with gr.Column(min_width=300, elem_id='admin-avatar-voices'):
            gr.Markdown('### 形象音色库\n先选择讲解语言，再配置该语言下可用的语音音色和默认音色。保存时保留其他语言的配置。')
            avatar = gr.Dropdown(names(), value=home.LIVE, label='配置音色的形象', elem_id='admin-voice-avatar')
            gender = gr.Radio(['男声', '女声'], value=initial_gender, label='形象声音类型',
                              info='修改声音类型后，仅保留匹配类型的音色。')
            language = gr.Dropdown(languages, value='zh-CN', label='讲解语言', elem_id='admin-voice-language')
            allowed = gr.Dropdown(choices, value=ids, multiselect=True, label='语音音色', elem_id='admin-voice-allowed')
            primary = gr.Dropdown([(label, key) for label, key in choices if key in ids], value=default,
                                  label='该语言默认音色', elem_id='admin-voice-default')
            save_config = gr.Button('保存当前语言音色配置', variant='primary', scale=0, min_width=0,
                                    elem_classes='avatar-admin-action')
            config_status = gr.Markdown()
        with gr.Column(min_width=300, elem_id='admin-voice-catalogue'):
            gr.Markdown('### 语音音色管理\n按讲解语言查询、编辑和新增音色；留空“语音音色”可新增。')
            edit_language = gr.Dropdown(languages, value='zh-CN', label='讲解语言', elem_id='admin-catalogue-language')
            edit = gr.Dropdown(voices.catalogue('zh-CN'), value=None, label='语音音色',
                               interactive=True, elem_id='admin-catalogue-voice')
            engine = gr.Textbox(label='Edge TTS 音色标识', placeholder='例如 zh-CN-XiaoxiaoNeural')
            label = gr.Textbox(label='显示名称')
            voice_type = gr.Radio(['男声', '女声'], value='女声', label='音色声音类型')
            save_entry = gr.Button('保存语音音色', variant='primary', scale=0, min_width=0,
                                   elem_classes='avatar-admin-action')
            catalogue_status = gr.Markdown()

    def _load_voice_language(name, lang, kind):
        choices, ids, default = voices.language_config(name, lang, kind)
        return (gr.update(choices=choices, value=ids),
                gr.update(choices=[(label, key) for label, key in choices if key in ids], value=default))

    def _load_voice_config(name, lang):
        kind = voices.config(name)['gender']
        kind = kind if kind in ('男声', '女声') else None
        return (gr.update(value=kind),) + _load_voice_language(name, lang, kind)

    def _voice_default_options(ids, current):
        choices = [(label, key) for label, key in voices.catalogue() if key in (ids or [])]
        return gr.update(choices=choices, value=current if current in (ids or []) else (choices[0][1] if choices else None))

    def _refresh_frontend(name, lang, voice):
        languages = home.language_choices(name)
        lang = lang if lang in {key for _, key in languages} else None
        choices = home.voice_choices(name, lang)
        return (gr.update(choices=languages, value=lang),
                gr.update(choices=choices, value=voice if voice in {key for _, key in choices} else None))

    def _save_voice_config(user, name, kind, lang, ids, default, selected, current_language, current_voice):
        try:
            voices.save_language_config(user, name, kind, lang, ids, default)
            return (voices.LANGUAGES[lang] + '音色配置已保存。',) + _refresh_frontend(selected, current_language, current_voice)
        except (ValueError, PermissionError, OSError) as exc:
            return str(exc), gr.update(), gr.update()

    def _load_voice_entry(key):
        record = voices.read()['voices'].get(key, {})
        return key or '', record.get('label', ''), record.get('gender', '女声')

    def _load_voice_catalogue(lang):
        catalogue = voices.catalogue(lang)
        example = catalogue[0][1] if catalogue else str(lang) + '-...Neural'
        return (gr.update(choices=catalogue, value=None), gr.update(value='', placeholder='例如 ' + example),
                '', '女声', '')

    def _save_voice_entry(user, lang, old, key, display, kind, selected, current_language, current_voice):
        try:
            voices.save_voice(user, old, key, display, kind, language=lang)
            return ('语音音色已保存。', gr.update(choices=voices.catalogue(lang), value=key.strip())) + _refresh_frontend(selected, current_language, current_voice)
        except (ValueError, PermissionError, OSError) as exc:
            return str(exc), gr.update(), gr.update(), gr.update()

    avatar.change(_load_voice_config, [avatar, language], [gender, allowed, primary], show_progress='hidden')
    language.input(_load_voice_language, [avatar, language, gender], [allowed, primary], show_progress='hidden')
    gender.input(_load_voice_language, [avatar, language, gender], [allowed, primary], show_progress='hidden')
    allowed.input(_voice_default_options, [allowed, primary], [primary], show_progress='hidden')
    save_config.click(_save_voice_config,
                      [user_state, avatar, gender, language, allowed, primary, selected_avatar, frontend_language, frontend_voice],
                      [config_status, frontend_language, frontend_voice], show_progress='hidden')
    edit_language.input(_load_voice_catalogue, [edit_language], [edit, engine, label, voice_type, catalogue_status], show_progress='hidden')
    edit.input(_load_voice_entry, [edit], [engine, label, voice_type], show_progress='hidden')
    save_entry.click(_save_voice_entry,
                     [user_state, edit_language, edit, engine, label, voice_type, selected_avatar, frontend_language, frontend_voice],
                     [catalogue_status, edit, frontend_language, frontend_voice], show_progress='hidden').then(
        _load_voice_config, [avatar, language], [gender, allowed, primary], show_progress='hidden')
    def _refresh_voice_avatar(name):
        available = names()
        return gr.update(choices=available, value=name if name in available else home.LIVE)
    for event in avatar_events:
        event.then(_refresh_voice_avatar, [avatar], [avatar], show_progress='hidden')
    admin_tab.select(_load_voice_config, [avatar, language], [gender, allowed, primary], show_progress='hidden')
