"""Read-only, user-scoped chat history. Never trust a record id alone."""
import html
from src.utils.data_store import _load_json
from src.utils.user_auth import current_account
PAGE_SIZE=10

def records(user,keyword=''):
    if not user: return []
    account=current_account(user)
    username=account['username']
    keyword=(keyword or '').strip().casefold()
    rows=[r for r in _load_json('chat_logs.json') if r.get('username')==username
          and (not r.get('user_id') or r['user_id']==account['id'])]
    if keyword: rows=[r for r in rows if keyword in (str(r.get('user_message',''))+' '+str(r.get('assistant_reply',''))).casefold()]
    return sorted(rows,key=lambda r:(r.get('timestamp',''),r.get('id','')),reverse=True)

def page(user,keyword='',index=0):
    rows=records(user,keyword)
    pages=max(1,(len(rows)+PAGE_SIZE-1)//PAGE_SIZE)
    index=max(0,min(int(index or 0),pages-1))
    selected=rows[index*PAGE_SIZE:(index+1)*PAGE_SIZE]
    choices=[(f"{r.get('timestamp','')} · {str(r.get('user_message') or '图片提问')[:45]}",r['id']) for r in selected]
    return choices,index,f'共 {len(rows)} 条 · 第 {index+1}/{pages} 页'

def detail(user,record_id):
    row=next((r for r in records(user) if r.get('id')==record_id),None)
    if row is None: return '<p class="history-empty">暂无可查看的记录。</p>'
    escape=lambda value:html.escape(str(value or ''))
    return (f'<div class="history-entry"><p class="history-meta">{escape(row.get("timestamp"))} · '
            f'{escape(row.get("scenic_name") or "未记录景区")} · {escape(row.get("spot") or "未记录景点")}</p>'
            f'<h4>我的提问</h4><div class="history-text">{escape(row.get("user_message"))}</div>'
            f'<h4>数字导游回复</h4><div class="history-text">{escape(row.get("assistant_reply"))}</div></div>')
