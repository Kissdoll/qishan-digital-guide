"""按“个人主页.html”的主体设计渲染真实个人数据；不创建或替换侧边栏。"""
import json
from functools import lru_cache
from html import escape
from pathlib import Path

@lru_cache(maxsize=1)
def _icons():
    return json.loads((Path(__file__).resolve().parents[2]/'assets/personal_dashboard_icons.json').read_text(encoding='utf-8'))

def icon(name,size=18):
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            + _icons().get(name,'')+'</svg>')

def _action(label,target,*,symbol='',panel=False,classes='btn'):
    key='data-personal-panel' if panel else 'data-personal-action'
    return f'<button type="button" class="{classes}" {key}="{escape(target,quote=True)}">'+(icon(symbol,15) if symbol else '')+escape(label)+'</button>'

def _row(title,description,symbol,panel,tint='purple',value=''):
    return (f'<button type="button" class="srow" data-personal-panel="{escape(panel,quote=True)}">'
            f'<span class="ic-box tint-{tint}">{icon(symbol,17)}</span>'
            f'<span class="tx"><b>{escape(title)}</b><span>{escape(description)}</span></span>'
            +(f'<span class="val">{escape(str(value))}</span>' if value else '')
            +f'<span class="chev">{icon("chev",16)}</span></button>')

def dashboard_html(user):
    from src.utils import personal_home as home
    account=home.auth.current_account(user)
    e=lambda v:escape(str(v or ''),quote=True)
    history=len(home.chat_history.records(user))
    feedback=len(home.feedback_records(user))
    photo=home.avatar_data(account)
    avatar=f'<img src="{photo}" alt="我的头像">' if photo else icon('mtn',38)
    nickname=account.get('nickname') or home.mask_contact(account['username'])
    role=home.auth.role_label(account['role'])
    contacts=''
    for key,symbol,label in [('username','user','账号 '),('phone','phone',''),('email','mail','')]:
        if account.get(key):
            contacts+=f'<span class="meta-chip">{icon(symbol,13)}{e(label+home.mask_contact(account[key]))}</span>'
    result=(f'<div class="personal-redesign"><div class="container"><section class="hero">'
        f'<div class="hero-top"><span class="hero-av" style="background:linear-gradient(135deg,#8C7CFF,#5B48D9)">{avatar}</span>'
        f'<div class="hero-id"><h2>{e(nickname)}<span class="pill violet">{e(role)}</span></h2>'
        '<div class="sub">旗山万佛寺 · AI 数字人导游</div>'
        f'<div class="hero-meta">{contacts}</div></div><div class="hero-acts">'
        +_action('编辑资料','edit',symbol='user',panel=True,classes='btn pri')+'</div></div>'
        '<div class="hero-stats">'
        f'<button type="button" class="hs" data-personal-panel="history"><div class="k">我的讲解</div><div class="v">{history}<i>条</i></div><div class="s">当前账号的讲解与问答记录</div></button>'
        f'<button type="button" class="hs" data-personal-panel="feedback"><div class="k">我的反馈</div><div class="v">{feedback}<i>条</i></div><div class="s">本人提交的产品建议与游客评论</div></button>'
        '</div></section><div class="grid"><section class="card">'
        f'<div class="card-hd"><span class="hi">{icon("head",15)}</span><h3>个人记录</h3><span class="sub">按登录账号查询</span></div>'
        f'<div class="rec-note">{e(home.SCOPE)}</div><div class="card-bd">'
        +_row('我的讲解记录','语音与文字问答历史','head','history',value=str(history)+' 条')
        +_row('我的反馈','产品建议与游客评论，分别标注','msg','feedback','blue',str(feedback)+' 条'))
    if home.auth.can_open(account['role'],'volunteer'):
        result+=_row('我的志愿记录','签到、签退与服务时长','users','volunteer','green')
        result+='</div><div class="card-ft">'+_action('进入志愿者专区','volunteer',symbol='users',classes='btn block')+'</div>'
    else:
        result+='</div>'
    result+='</section>'
    if home.auth.can_open(account['role'],'work'):
        from src.utils.work_feedback import list_tickets
        tickets=list_tickets(user)
        title='工作反馈收件' if account['role']=='developer' else '我的工作反馈'
        counts={s:sum(t['status']==s for t in tickets) for s in ('未接收','处理中','已处理')}
        result+=(f'<section class="card accent"><div class="card-hd"><span class="hi">{icon("bell",15)}</span><h3>{title}</h3></div><div class="fb-stats">'
             +''.join(f'<div class="st {color}"><b>{counts[status]}</b><span>{status}</span></div>' for status,color in [('未接收','amber'),('处理中','blue'),('已处理','green')])
             +'</div><div class="card-ft">'+_action('进入工作反馈','work',symbol='chev',classes='btn pri block')+'</div></section>')
    else:
        result+=(f'<section class="card accent"><div class="card-hd"><span class="hi">{icon("sliders",15)}</span><h3>我的导览偏好</h3></div>'
             '<div class="preference-note">选择喜欢的数字人形象、讲解语言、语音音色和游览路线，让下一次讲解更适合您。</div>'
             '<div class="card-ft">'+_action('管理我的偏好','prefs',symbol='sliders',panel=True,classes='btn pri block')+'</div></section>')
    result+=('</div><section class="card">'
        f'<div class="card-hd"><span class="hi">{icon("sliders",15)}</span><h3>设置</h3><span class="sub">按当前账号生效</span></div><div class="card-bd">'
        +_row('偏好设置','数字人形象、讲解语言、音色与游览偏好','sliders','prefs')
        +_row('账号与隐私说明','账号信息与记录存储','shield','privacy','blue')
        +_row('产品建议','告诉我们哪里可以更好','spark','suggest','amber')
        +'</div></section><section class="card acct-bar">'
        +_action('修改密码','password',symbol='lock')+_action('切换用户','switch',symbol='swap')
        +'</section></div></div>')
    return result

