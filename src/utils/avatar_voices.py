"""Editable voice catalogue and per-avatar allowlists, checked again at synthesis."""
import json
import os
import re
import threading
from pathlib import Path
FILE = Path(__file__).resolve().parents[2] / 'data/avatar_voices.json'
LOCK = threading.RLock()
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

def catalogue():
    return [(f"{v['label']} · {v['gender']}",k) for k,v in read()['voices'].items()]

def config(name):
    data=read()
    if name in data['avatars']:
        return data['avatars'][name]
    gender='男声' if name=='导游小翌' else ('女声' if name in ('导游小艾','导游小灵（Live2D 实时）') else '未设置')
    ids=[k for k,v in data['voices'].items() if v['gender']==gender]
    default=('zh-CN-YunxiNeural' if gender=='男声' else 'zh-CN-XiaoxiaoNeural')
    return dict(gender=gender,voices=ids,default=default if default in ids else (ids[0] if ids else None))

def selection(name, requested=None):
    c=config(name); data=read()['voices']
    ids=[k for k in c['voices'] if k in data and data[k]['gender']==c['gender']]
    chosen=requested if requested in ids else c.get('default')
    if chosen not in ids: chosen=ids[0] if ids else None
    return [(f"{data[k]['label']} · {data[k]['gender']}",k) for k in ids],chosen

def save_config(user,name,gender,ids,default):
    from src.utils.scenic_admin import require_admin
    from src.utils.avatar_manager import list_avatars
    require_admin(user)
    if name not in ['导游小灵（Live2D 实时）']+[n for n,_ in list_avatars()]: raise ValueError('请选择现有形象。')
    with LOCK:
        data=read(); ids=list(dict.fromkeys(ids or []))
        if not ids or default not in ids: raise ValueError('至少选择一个音色，默认音色必须在该形象音色库内。')
        if any(k not in data['voices'] or data['voices'][k]['gender']!=gender for k in ids):
            raise ValueError('音色类型必须与形象的声音类型一致。')
        data['avatars'][name]=dict(gender=gender,voices=ids,default=default)
        write(data)

def save_voice(user,old_id,voice_id,label,gender):
    from src.utils.scenic_admin import require_admin
    require_admin(user)
    voice_id=(voice_id or '').strip(); label=(label or '').strip()
    if not re.fullmatch(r'[a-z]{2}-[A-Z]{2}-[A-Za-z0-9]+Neural',voice_id): raise ValueError('请输入有效的 Edge TTS 音色标识，例如 zh-CN-YunxiNeural。')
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
                if c.get('default')==old_id: c['default']=voice_id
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
        for name in ['导游小灵（Live2D 实时）']+[n for n,_ in list_avatars()]:
            if name not in data['avatars']:
                data['avatars'][name]=config(name)
                changed=True
        if changed: write(data)
