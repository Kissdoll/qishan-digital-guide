"""Read the website's pressure assumptions without executing JavaScript."""
import ast
import copy
import html
import json
import math
import re
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / 'assets/scenic_map.html'


def flow_model(site):
    if site.get('id') != 'wanfo':
        return None
    source = SOURCE.read_text(encoding='utf-8')
    match = re.search(r'const FLOW_MODEL\s*=\s*(\{.*?\n\});', source, re.S)
    if not match:
        raise ValueError('网页承载压力参数缺失，无法同步。')
    literal = re.sub(r'/\*.*?\*/|//[^\n]*', '', match[1], flags=re.S)
    literal = re.sub(r"'(?:[^'\\]|\\.)*'", lambda m: json.dumps(ast.literal_eval(m[0]), ensure_ascii=False), literal)
    literal = re.sub(r'([,{]\s*)([A-Za-z_]\w*)\s*:', r'\1"\2":', literal)
    model = json.loads(re.sub(r',\s*([}\]])', r'\1', literal))
    for key in ('open', 'close', 'base', 'ramp', 'lv1', 'lv2', 'show'):
        if not isinstance(model.get(key), (int, float)) or not math.isfinite(model[key]):
            raise ValueError('网页承载压力参数无效。')
    if not (0 <= model['base'] <= model['lv1'] < model['lv2'] <= 1 and model['ramp'] > 0 and 0 <= model['open'] < model['close'] <= 24):
        raise ValueError('网页承载压力参数范围无效。')
    names = {row['name'] for row in site.get('spots', [])}
    peaks = []
    for peak in model['peaks']:
        if peak['name'] not in names:
            continue
        if not (0 <= peak['from'] <= peak['to'] <= 24 and 0 <= peak['peak'] <= 1):
            raise ValueError('网页承载压力峰值参数无效。')
        peaks.append(copy.deepcopy(peak))
    if not peaks:
        return None
    model['peaks'] = peaks
    note = re.search(r'<div id="flowSourceText"[^>]*>(.*?)</div>', source, re.S)
    model['source_text'] = html.unescape(re.sub('<[^>]+>', '', note[1])) if note else '假设曲线；以景区现场公告为准。'
    model['synthetic'] = True
    return model
