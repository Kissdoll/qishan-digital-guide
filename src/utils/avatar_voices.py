"""Editable voice catalogue and per-avatar allowlists, checked again at synthesis."""
import json
import os
import re
import threading
from pathlib import Path
from src.utils import live2d_avatars
FILE = Path(__file__).resolve().parents[2] / 'data/avatar_voices.json'
LOCK = threading.RLock()
LANGUAGES = {'zh-CN': '普通话', 'zh-HK': '粤语', 'zh-TW': '台湾普通话'}
DEFAULTS = [
    ('zh-CN-XiaoxiaoNeural', '晓晓', '女声'),
    ('zh-CN-YunxiNeural', '云希', '男声'),
    ('zh-CN-XiaoyiNeural', '晓伊', '女声'),
    ('zh-CN-YunjianNeural', '云健', '男声'),
    ('zh-HK-HiuMaanNeural', '晓曼（粤语）', '女声'),
    ('zh-TW-HsiaoChenNeural', '小辰（台湾）', '女声'),
]

def read():
    if FILE.exists():
        return json.loads(FILE.read_text(encoding='utf-8'))
    return {'voices': {k: {'label': label, 'gender': gender} for k,label,gender in DEFAULTS}, 'avatars': {}}

def write(data):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp=FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    os.replace(tmp,FILE)

def language_of(voice):
    return next((key for key in LANGUAGES if str(voice or '').startswith(key + '-')), None)


def catalogue(language=None, gender=None):
    return [(f"{v['label']} · {v['gender']}", k) for k, v in read()['voices'].items()
            if (language is None or language_of(k) == language) and (gender is None or v['gender'] == gender)]

def config(name):
    name = live2d_avatars.canonical_name(name)
    data=read()
    if name in data['avatars']:
        return data['avatars'][name]
    if name == live2d_avatars.CHITOSE and live2d_avatars.LEGACY_JIN in data['avatars']:
        return data['avatars'][live2d_avatars.LEGACY_JIN]
    gender = live2d_avatars.AVATARS.get(name, {}).get('gender')
    if not gender:
        gender = {'导游小翌': '男声', '导游小艾': '女声'}.get(name, '未设置')
    ids=[k for k,v in data['voices'].items() if v['gender']==gender]
    default=('zh-CN-YunxiNeural' if gender=='男声' else 'zh-CN-XiaoxiaoNeural')
    return dict(gender=gender,voices=ids,default=default if default in ids else (ids[0] if ids else None))

def selection(name, requested=None, language=None):
    c=config(name); data=read()['voices']
    ids=[k for k in c['voices'] if k in data and data[k]['gender']==c['gender']]
    if language is not None:
        ids = [key for key in ids if language_of(key) == language]
    default = (c.get('defaults') or {}).get(language, c.get('default'))
    chosen=requested if requested in ids else default
    if chosen not in ids: chosen=ids[0] if ids else None
    return [(f"{data[k]['label']} · {data[k]['gender']}",k) for k in ids],chosen

def save_config(user,name,gender,ids,default, *, defaults=None):
    from src.utils.scenic_admin import require_admin
    from src.utils.avatar_manager import list_avatars
    require_admin(user)
    name = live2d_avatars.canonical_name(name)
    if name not in live2d_avatars.names()+[n for n,_ in list_avatars()]: raise ValueError('请选择现有形象。')
    with LOCK:
        data=read(); ids=list(dict.fromkeys(ids or []))
        if not ids or default not in ids: raise ValueError('至少选择一个音色，默认音色必须在该形象音色库内。')
        if any(k not in data['voices'] or data['voices'][k]['gender']!=gender for k in ids):
            raise ValueError('音色类型必须与形象的声音类型一致。')
        previous = data['avatars'].get(name, {}).get('defaults', {}) if defaults is None else defaults
        grouped = {lang: key for lang, key in previous.items() if key in ids and language_of(key) == lang}
        if language_of(default): grouped[language_of(default)] = default
        data['avatars'][name]=dict(gender=gender,voices=ids,default=default,defaults=grouped)
        write(data)


def language_config(name, language, gender=None):
    c = config(name)
    gender = gender or c['gender']
    choices = catalogue(language, gender)
    allowed = {key for _, key in choices}
    ids = [key for key in c['voices'] if key in allowed]
    default = (c.get('defaults') or {}).get(language, c.get('default'))
    return choices, ids, default if default in ids else (ids[0] if ids else None)


def save_language_config(user, name, gender, language, ids, default):
    """保存当前语言，保留该形象在其他语言下的配置。"""
    from src.utils.scenic_admin import require_admin
    require_admin(user)
    name = live2d_avatars.canonical_name(name)
    if language not in LANGUAGES:
        raise ValueError('请选择有效的讲解语言。')
    if any(language_of(key) != language for key in (ids or [])):
        raise ValueError('语音音色必须属于当前选择的讲解语言。')
    with LOCK:
        c = config(name)
        voices = read()['voices']
        kept = [key for key in c['voices'] if language_of(key) != language
                and key in voices and voices[key]['gender'] == gender]
        merged = kept + list(ids or [])
        if not ids or default not in ids:
            raise ValueError('请至少选择一个当前语言的语音音色，并在其中选择默认音色。')
        primary = c.get('default')
        if primary not in merged or language_of(primary) == language:
            primary = default
        defaults = dict(c.get('defaults') or {})
        defaults[language] = default
        save_config(user, name, gender, merged, primary, defaults=defaults)

def save_voice(user,old_id,voice_id,label,gender, *, language=None):
    from src.utils.scenic_admin import require_admin
    require_admin(user)
    voice_id=(voice_id or '').strip(); label=(label or '').strip()
    if not re.fullmatch(r'[a-z]{2}-[A-Z]{2}-[A-Za-z0-9]+Neural',voice_id): raise ValueError('请输入有效的 Edge TTS 音色标识，例如 zh-CN-YunxiNeural。')
    if language is not None and (language not in LANGUAGES or language_of(voice_id) != language):
        raise ValueError('Edge TTS 音色标识必须与所选讲解语言一致。')
    if language is not None and old_id and language_of(old_id) != language:
        raise ValueError('请选择当前讲解语言下要编辑的语音音色。')
    if not label or len(label)>40 or gender not in ('男声','女声'): raise ValueError('请填写 1—40 字名称并选择声音类型。')
    with LOCK:
        data=read()
        if voice_id != old_id and voice_id in data['voices']: raise ValueError('这个音色标识已存在，请选择对应条目编辑。')
        if old_id and old_id in data['voices']:
            old_gender=data['voices'][old_id]['gender']
            if old_gender!=gender and any(old_id in c['voices'] for c in data['avatars'].values()):
                raise ValueError('该音色已绑定形象，请先解除绑定再修改声音类型。')
            del data['voices'][old_id]
            for c in data['avatars'].values():
                c['voices']=[voice_id if k==old_id else k for k in c['voices']]
                c['defaults'] = {lang: voice_id if key == old_id else key
                                 for lang, key in (c.get('defaults') or {}).items()
                                 if key != old_id or language_of(voice_id) == lang}
                if c.get('default')==old_id:
                    c['default']=voice_id
                    if language_of(voice_id): c['defaults'][language_of(voice_id)] = voice_id
        data['voices'][voice_id]=dict(label=label,gender=gender)
        write(data)

def rename_config(old,new):
    with LOCK:
        data=read()
        data['avatars'][new]=data['avatars'].pop(old,config(old))
        write(data)

def ensure_defaults():
    from src.utils.avatar_manager import list_avatars
    with LOCK:
        data=read()
        changed=not FILE.exists()
        previous = data['avatars'].pop(live2d_avatars.LEGACY_JIN, None)
        if previous is not None:
            data['avatars'].setdefault(live2d_avatars.CHITOSE, previous)
            changed = True
        for name in live2d_avatars.names()+[n for n,_ in list_avatars()]:
            if name not in data['avatars']:
                data['avatars'][name]=config(name)
                changed=True
        if changed: write(data)
