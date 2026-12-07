"""Gradio 4.44 兼容的时间维度界面；日历交互由本地原生 JS 提供。"""
import html
import json


def picker_html(selection, picker_id='heat', title='时间维度'):
    e = lambda value: html.escape(str(value or ''), quote=True)
    payload = e(json.dumps(selection, ensure_ascii=False))
    caption = (selection['start'] + ' ~ ' + selection['end']) if selection['start'] else '暂无日期数据'
    return (f'<div class="time-dimension" data-time-dimension="{e(picker_id)}" data-title="{e(title)}" data-selection="{payload}">'
            f'<span class="td-label">{e(title)}</span>'
            f'<button type="button" class="td-trigger" aria-haspopup="dialog" aria-expanded="false" '
            f'aria-label="{e(title)}：{e(selection["label"])}" data-td-toggle>'
            f'<span data-td-label>{e(selection["label"])}</span><span aria-hidden="true">⌄</span></button>'
            f'<span class="td-caption">{e(caption)}</span></div>')


def build_time_dimension(picker_id, title, selection=None):
    import gradio as gr
    from types import SimpleNamespace
    from src.utils.time_dimension import resolve_selection
    selection = selection or resolve_selection()
    picker = gr.HTML(picker_html(selection, picker_id, title), elem_id=picker_id + '-time-dimension')
    signal = gr.Textbox(value=json.dumps(selection, ensure_ascii=False), show_label=False,
                        elem_id=picker_id + '-time-selection', elem_classes='time-dimension-signal')
    return SimpleNamespace(picker=picker, signal=signal, title=title, picker_id=picker_id)
