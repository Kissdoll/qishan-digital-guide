"""游客和管理员共用的反馈卡片及讨论详情。"""
from html import escape

import gradio as gr

from src.utils.data_store import (get_public_feedback, get_feedback_detail,
                                  vote_feedback, reply_feedback,
                                  get_spot_feedback_summary)


def masked_name(name):
    name = str(name or '')
    return name[:1] + '***' + name[-1:] if len(name) > 1 else '游客'


def spot_summary_html(spot):
    """「景点评论」列表下方那块评价汇总卡片。

    spot 为空（下拉被清空）返回空串；另外两种情况一律返回可渲染的串，**绝不抛** ——
    它在页面正中间，抛出去的表现是整个子页签白掉。

    评分仅来自独立景点评论区；数字人页面的使用建议不参与公开统计。
    """
    data = get_spot_feedback_summary(spot)
    if not data:
        return ''
    head = f"<div class='spot-summary-head'>{escape(str(data['spot']))} · 评价汇总</div>"
    if not data['total']:
        return (f"<div class='spot-summary'>{head}"
                f"<div class='spot-summary-empty'>该景点暂无评价，欢迎发表第一条。</div></div>")

    total = data['total']
    stars = int(data['avg'] + 0.5)
    rows = ''.join(
        f"<div class='spot-summary-row'><span class='spot-summary-star'>{n} 星</span>"
        f"<span class='spot-summary-bar'>"
        f"<i style='width:{data['distribution'][str(n)] * 100 / total:.1f}%'></i></span>"
        f"<span class='spot-summary-num'>{data['distribution'][str(n)]}</span></div>"
        for n in range(5, 0, -1))
    return (f"<div class='spot-summary'>{head}"
            f"<div class='spot-summary-stats'>"
            f"<span class='spot-summary-avg'>{data['avg']:.1f}</span>"
            f"<span class='spot-summary-stars'>{'★' * stars}{'☆' * (5 - stars)}</span>"
            f"<span class='spot-summary-total'>共 {total} 条评价 · "
            f"均来自本景点评论区</span></div>"
            f"<div class='spot-summary-bars'>{rows}</div></div>")


def build_feedback_panel(user_state, page_size=12, spot_input=None):
    """游客反馈面板。

    spot_input 为景点下拉框时按所选景点取数，未传则只展示景区评价。
    """
    page_state = gr.State({'page': 1})
    records = gr.State([])
    refresh = gr.Button('刷新评论', size='sm')
    gr.Markdown('点击评论查看讨论；再次点击已选的赞或踩可取消。')
    card_outputs, cards = [], []
    for _ in range(page_size):
        with gr.Row(visible=False, elem_classes='feedback-card') as card:
            fid = gr.State('')
            comment = gr.Button('', elem_classes='feedback-comment', scale=1, min_width=0)
            with gr.Row(elem_classes='feedback-actions'):
                up = gr.Button('👍', size='sm', scale=0, min_width=40)
                down = gr.Button('👎', size='sm', scale=0, min_width=40)
                discuss = gr.Button('💬', size='sm', scale=0, min_width=40)
        card_outputs.extend([card, fid, comment, up, down])
        cards.append((fid, comment, up, down, discuss))
    with gr.Row():
        prev = gr.Button('◀ 上一页', size='sm')
        page_label = gr.Markdown('第 0/0 页')
        next_page = gr.Button('下一页 ▶', size='sm')
    status = gr.Markdown('')
    selected = gr.State('')
    with gr.Column(visible=False) as detail_panel:
        gr.Markdown('### 评论详情与回复')
        detail = gr.HTML('')
        reply = gr.Textbox(label='发表回复', placeholder='写下你的回复（最多 500 字）', lines=3)
        send = gr.Button('发表回复', variant='primary')
        reply_status = gr.Markdown('')

    # 景点版把下拉框接在每个事件的输入末尾；全站版是空列表，各 fn 靠 spot='' 兜住。
    spot_inputs = [] if spot_input is None else [spot_input]

    def query(state, spot=''):
        all_items = get_public_feedback(spot or '')
        total = len(all_items)
        pages = max(1, (total + page_size - 1) // page_size)
        page = max(1, min((state or {}).get('page', 1), pages))
        items = all_items[(page - 1) * page_size:page * page_size]
        return items, f'共 {total} 条评论' if total else '暂无评论', f'第 {page if total else 0}/{pages if total else 0} 页', {'page': page}

    def first_page(spot=''):
        # 这个默认值不能省：本函数被当成 0 元函数用在 app_sadtalker 的
        # public_feedback_tab.select(...) 与 publish_and_refresh 里的 refresh_reviews()。
        return query({'page': 1}, spot or '')

    outputs = [records, status, page_label, page_state]
    refresh.click(first_page, inputs=(spot_inputs or None), outputs=outputs)

    def prev_page(state, spot=''):
        return query({'page': (state or {}).get('page', 1) - 1}, spot or '')

    def next_page_fn(state, spot=''):
        return query({'page': (state or {}).get('page', 1) + 1}, spot or '')

    prev.click(prev_page, [page_state] + spot_inputs, outputs)
    next_page.click(next_page_fn, [page_state] + spot_inputs, outputs)

    def render(items, user):
        username = (user or {}).get('username', '')
        result = []
        for i in range(page_size):
            f = items[i] if i < len(items or []) else None
            votes = f.get('votes', {}) if f else {}
            choice = votes.get(username)
            title = (f"{'【演示评论】' if f.get('is_demo') else ''}{masked_name(f.get('username'))} · {f['timestamp']} · {'★' * f['rating']}\n"
                     f"{f.get('comment') or '（未填写评论）'}\n💬 {len(f.get('replies', []))} 条回复 · 点击查看") if f else ''
            result.extend([gr.update(visible=bool(f)), f['id'] if f else '', gr.update(value=title),
                           gr.update(value="👍", variant='primary' if choice == 'up' else 'secondary'),
                           gr.update(value="👎", variant='primary' if choice == 'down' else 'secondary')])
        return result

    records.change(render, [records, user_state], card_outputs)
    user_state.change(render, [records, user_state], card_outputs)

    def detail_html(f):
        if not f:
            return '<p>该评论已不存在，请刷新。</p>'
        def entry(item):
            return (f"<article style='padding:12px;border-bottom:1px solid #ddd'><b>{escape(masked_name(item.get('username')))}</b>"
                    f" <small>{escape(item.get('timestamp', ''))}</small>"
                    f"<p style='white-space:pre-wrap;overflow-wrap:anywhere'>{escape(item.get('comment') or '（未填写评论）')}</p></article>")
        return entry(f) + '<h4>用户回复</h4>' + (''.join(entry(r) for r in f.get('replies', [])) or '<p>暂无回复，来发表第一条吧。</p>')

    def open_detail(fid):
        return fid, gr.update(visible=True), detail_html(get_feedback_detail(fid)), '', ''

    def vote(fid, user, state, direction, spot=''):
        try:
            from src.utils.user_auth import current_account
            account = current_account(user)
            vote_feedback(fid, account['username'], direction)
        except (ValueError, PermissionError) as exc:
            data = list(query(state, spot or ''))
            data[1] = str(exc)
            return tuple(data)
        return query(state, spot or '')

    # 具名而不是 lambda：gradio 4.44.1 靠 inspect.signature 探参数，
    # 靠末位默认参数吸收「有/没有下拉框」两种 input 长度最稳。
    def _vote_up(f, u, s, spot=''):
        return vote(f, u, s, 'up', spot)

    def _vote_down(f, u, s, spot=''):
        return vote(f, u, s, 'down', spot)

    for fid, comment, up, down, discuss in cards:
        comment.click(open_detail, [fid], [selected, detail_panel, detail, reply, reply_status])
        discuss.click(open_detail, [fid], [selected, detail_panel, detail, reply, reply_status], scroll_to_output=True)
        up.click(_vote_up, [fid, user_state, page_state] + spot_inputs, outputs)
        down.click(_vote_down, [fid, user_state, page_state] + spot_inputs, outputs)

    def submit(fid, user, text, state, spot=''):
        try:
            from src.utils.user_auth import current_account
            account = current_account(user)
            f = reply_feedback(fid, account['username'], text)
        except (ValueError, PermissionError) as exc:
            return (gr.update(), gr.update(), str(exc), *query(state, spot or ''))
        return (detail_html(f), '', '回复已发布', *query(state, spot or ''))

    send.click(submit, [selected, user_state, reply, page_state] + spot_inputs,
               [detail, reply, reply_status, *outputs])
    user_state.change(lambda: ('', gr.update(visible=False), '', '', ''),
                      outputs=[selected, detail_panel, detail, reply, reply_status])

    if spot_input is not None:
        # 切景点回第 1 页。**只在这里注册一次**——外层再挂一条 .change 会双查询。
        spot_input.change(first_page, [spot_input], outputs)

    return records, status, page_label, page_state, first_page
