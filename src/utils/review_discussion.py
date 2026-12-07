"""游客和管理员共用的反馈卡片及讨论详情。"""
from html import escape
import json
import uuid

import gradio as gr
from src.utils.ratings import stars_html, SCORE_KEYS

from src.utils.data_store import (get_public_feedback, get_feedback_detail,
                                  vote_feedback, reply_feedback,
                                  get_spot_feedback_summary)


def masked_name(name):
    name = str(name or '')
    return name[:1] + '***' + name[-1:] if len(name) > 1 else '游客'


def review_html(item):
    stars = stars_html(item['rating']) if item.get('rating') is not None else ''
    return (f"<article class='review-entry' data-review-id='{escape(str(item.get('id') or ''), quote=True)}'><div class='review-author'>{escape(masked_name(item.get('username')))} "
            f"<span class='review-stars'>{stars}</span></div>"
            f"<p class='review-text'>{escape(item.get('comment') or '（未填写评论）')}</p>"
            f"<small class='review-time'>{escape(item.get('timestamp', ''))}</small></article>")


def discussion_html(record):
    """仅渲染当前评论的回复，主评论已经显示在上方。"""
    if not record:
        return '<p>该评论已不存在，请刷新。</p>'
    replies = record.get('replies', [])
    return (f'<h4>评论回复 · {len(replies)} 条</h4>' +
            (''.join(review_html(reply) for reply in replies) or '<p>暂无回复，来发表第一条吧。</p>'))


def spot_summary_html(spot):
    """「选择景点」下方、评论列表上方的评价汇总卡片。

    spot 为空（下拉被清空）返回空串；另外两种情况一律返回可渲染的串，**绝不抛** ——
    它在页面正中间，抛出去的表现是整个子页签白掉。

    评分仅来自独立景点评论区；个人中心的产品建议不参与公开统计。
    """
    data = get_spot_feedback_summary(spot)
    if not data:
        return ''
    head = f"<div class='spot-summary-head'>{escape(str(data['spot']))} · 评价汇总</div>"
    if not data['total']:
        return (f"<div class='spot-summary'>{head}"
                f"<div class='spot-summary-empty'>该景点暂无评价，欢迎发表第一条。</div></div>")

    total = data['total']
    rows = ''.join(
        f"<div class='spot-summary-row'><span class='spot-summary-star'>{n} 星</span>"
        f"<span class='spot-summary-bar'>"
        f"<i style='width:{data['distribution'][str(n)] * 100 / total:.1f}%'></i></span>"
        f"<span class='spot-summary-num'>{data['distribution'][str(n)]}</span></div>"
        for n in reversed(SCORE_KEYS))
    return (f"<div class='spot-summary'>{head}"
            f"<div class='spot-summary-stats'>"
            f"<span class='spot-summary-avg'>{data['avg']:.1f}</span>"
            f"<span class='spot-summary-stars'>{stars_html(data['avg'])}</span>"
            f"<span class='spot-summary-total'>共 {total} 条评价 · "
            f"均来自本景点评论区</span></div>"
            f"<div class='spot-summary-bars'>{rows}</div></div>")


def build_feedback_panel(user_state, page_size=12, spot_input=None, activity_input=None):
    """固定滚动视窗中的原生评论卡片；滚动窗口复用控件，全部评论均可访问。"""
    page_state = gr.State({'start': 0, 'token': ''})
    records = gr.State([])
    card_cache = gr.State({})
    gr.Markdown('点击评论内容即可展开回复输入，再次点击收起。')
    viewport = gr.Column(elem_classes='review-scroll-viewport')
    card_outputs, cards, render_states = [], [], []
    # 布局、卡片及回复组件都位于同一个固定高度的滚动容器。
    with viewport:
        gr.HTML('<div data-review-before></div>', elem_classes='review-stream-spacer')
    for _ in range(page_size):
        with viewport:
            card = gr.Column(visible=False, elem_classes='feedback-thread')
        with card:
            fid = gr.State('')
            expanded = gr.State(False)
            with gr.Row(elem_classes='feedback-card'):
                with gr.Column(elem_classes='feedback-comment', scale=1, min_width=0):
                    comment = gr.HTML('', elem_classes='review-rich-content')
                    open_comment = gr.Button('展开或收起评论回复', elem_classes='feedback-open')
                    with gr.Row(elem_classes='feedback-actions'):
                        up = gr.Button('点赞', size='sm', scale=0, min_width=0,
                                       elem_classes=['feedback-vote', 'feedback-like'])
                        down = gr.Button('差评', size='sm', scale=0, min_width=0,
                                         elem_classes=['feedback-vote', 'feedback-dislike'])
            with gr.Column(visible=False, elem_classes='feedback-inline-discussion') as detail_panel:
                detail = gr.HTML('', elem_classes='feedback-detail')
                reply = gr.Textbox(label='发表回复', placeholder='写下你的回复（最多 500 字）', lines=3,
                                   elem_classes='feedback-inline-input')
                send = gr.Button('发表回复', variant='primary', elem_classes='feedback-inline-send')
                reply_status = gr.Markdown('')
        card_outputs.extend([card, fid, comment, up, down, expanded, detail_panel, detail, reply, reply_status])
        render_states.extend([fid, expanded, reply, reply_status])
        cards.append((fid, expanded, open_comment, up, down, detail_panel, detail, reply, send, reply_status))
    with viewport:
        gr.HTML('<div data-review-after></div>', elem_classes='review-stream-spacer')
        gr.HTML('<p data-review-empty>暂无评论，欢迎分享游览体验。</p>', elem_classes='review-stream-empty')
    page_label = gr.HTML('', elem_classes='review-stream-meta')
    scroll_signal = gr.Textbox('', show_label=False, elem_classes='review-scroll-signal')
    status = gr.Markdown('')
    spot_inputs = [] if spot_input is None else [spot_input]

    def query(state, spot=''):
        all_items = get_public_feedback(spot or '')
        total = len(all_items)
        state = state or {}
        start = max(0, min(int(state.get('start', 0)), max(0, total - page_size)))
        token = state.get('token') or uuid.uuid4().hex
        items = all_items[start:start + page_size]
        meta = dict(ids=[r['id'] for r in all_items], start=start, size=page_size, token=token, spot=spot or '',
                    preserveAnchor=bool(state.get('preserve_anchor')))
        html = '<span data-review-stream="' + escape(json.dumps(meta, ensure_ascii=False), quote=True) + '"></span>'
        return (items, f'共 {total} 条评论 · 在框内上下滚动查看' if total else '暂无评论', html,
                dict(start=start, token=token, spot=spot or '', anchor=items[0]['id'] if items else ''))

    def first_page(spot=''):
        return query({'start': 0, 'token': uuid.uuid4().hex}, spot or '')

    outputs = [records, status, page_label, page_state]
    def review_activity_refresh(user, state, spot=''):
        from src.utils.user_auth import current_account
        try:
            current_account(user)
        except PermissionError:
            return tuple(gr.update() for _ in outputs)
        state = dict(state or {})
        # 在阅读较早评论时沿用原记录作为窗口锚点，避免新评论挤走正在编辑的回复。
        if state.get('start', 0) and state.get('anchor'):
            items = get_public_feedback(spot or '')
            position = next((i for i, item in enumerate(items) if item['id'] == state['anchor']), None)
            if position is not None:
                state['start'] = position
        # 旧的滚动请求不能覆盖新列表；浏览器沿用记录锚点而不回到顶部。
        state.update(token=uuid.uuid4().hex, preserve_anchor=True)
        return query(state, spot or '')
    if activity_input is not None:
        activity_input.input(review_activity_refresh, [user_state, page_state] + spot_inputs, outputs,
                             trigger_mode='always_last', show_progress='hidden')

    def scroll_reviews(raw, state, spot=''):
        try:
            value = json.loads(raw or '{}')
            # 景点切换或刷新后到达的旧滚动请求不能覆盖新的列表。
            if value.get('token') != (state or {}).get('token') or value.get('spot', '') != (spot or ''):
                return tuple(gr.update() for _ in outputs)
            return query(dict(state, start=int(value['start'])), spot or '')
        except (ValueError, TypeError, KeyError, AttributeError):
            return tuple(gr.update() for _ in outputs)
    scroll_signal.input(scroll_reviews, [scroll_signal, page_state] + spot_inputs, outputs,
                        trigger_mode='always_last', show_progress='hidden')

    def render(items, user, *previous):
        username = (user or {}).get('username', '')
        identity = str((user or {}).get('id', '')) + ':' + username
        cache = previous[-1] if previous and isinstance(previous[-1], dict) else {}
        previous = previous[:-1] if previous and isinstance(previous[-1], dict) else previous
        cache = cache if cache.get('user') == identity else dict(user=identity, cards={})
        saved = cache.setdefault('cards', {})
        stride = 4 if len(previous) >= page_size * 4 else 2
        for index in range(0, len(previous) - 1, stride):
            old_id, was_open = previous[index:index + 2]
            if old_id:
                saved[old_id] = dict(expanded=bool(was_open),
                                     draft=previous[index + 2] if stride == 4 else '',
                                     notice=previous[index + 3] if stride == 4 else '')
        result = []
        for i in range(page_size):
            record = items[i] if i < len(items or []) else None
            votes = record.get('votes', {}) if record else {}
            choice = votes.get(username)
            old_id = previous[i * stride] if len(previous) > i * stride else ''
            same = bool(record) and old_id == record['id']
            remembered = saved.get(record['id'], {}) if record else {}
            is_open = bool(record) and bool(remembered.get('expanded'))
            result.extend([gr.update(visible=bool(record)), record['id'] if record else '',
                           gr.update(value=review_html(record) if record else ''),
                           gr.update(value='点赞', variant='primary' if choice == 'up' else 'secondary'),
                           gr.update(value='差评', variant='primary' if choice == 'down' else 'secondary'),
                           is_open, gr.update(visible=is_open), discussion_html(record) if is_open else '',
                           gr.update() if same else remembered.get('draft', ''),
                           gr.update() if same else remembered.get('notice', '')])
        return [*result, cache]

    # 记录更新保留同一条评论的展开状态及草稿；切换身份则清空所有回复草稿。
    records.change(render, [records, user_state, *render_states, card_cache], [*card_outputs, card_cache], queue=False)
    user_state.change(render, [records, user_state], [*card_outputs, card_cache], queue=False)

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

    def _vote_up(f, u, s, spot=''):
        return vote(f, u, s, 'up', spot)

    def _vote_down(f, u, s, spot=''):
        return vote(f, u, s, 'down', spot)

    def bind_card(fid, expanded, comment, up, down, panel, detail, reply, send, reply_status):
        def open_detail(record_id, is_open):
            if is_open:
                return False, gr.update(visible=False), gr.update()
            record = get_feedback_detail(record_id)
            return bool(record), gr.update(visible=bool(record)), discussion_html(record) if record else ''

        comment.click(open_detail, [fid, expanded], [expanded, panel, detail], queue=False)
        up.click(_vote_up, [fid, user_state, page_state] + spot_inputs, outputs, show_progress='hidden')
        down.click(_vote_down, [fid, user_state, page_state] + spot_inputs, outputs, show_progress='hidden')

        def submit(record_id, user, text, state, spot=''):
            try:
                from src.utils.user_auth import current_account
                account = current_account(user)
                record = reply_feedback(record_id, account['username'], text)
            except (ValueError, PermissionError) as exc:
                return (gr.update(), gr.update(), str(exc), *query(state, spot or ''))
            return (discussion_html(record), '', '回复已发布', *query(state, spot or ''))

        send.click(submit, [fid, user_state, reply, page_state] + spot_inputs,
                   [detail, reply, reply_status, *outputs])

    for card in cards:
        bind_card(*card)

    if spot_input is not None:
        spot_input.change(first_page, [spot_input], outputs)
    return records, status, page_label, page_state, first_page
