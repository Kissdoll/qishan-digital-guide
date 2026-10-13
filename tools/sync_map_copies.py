# -*- coding: utf-8 -*-
"""把 assets/scenic_map.html 里那两份**手工副本**重新生成一遍。

    D:\\kissdoll\\Anaconda3\\envs\\sadtalker\\python.exe tools/sync_map_copies.py

要同步的是两个注入口：

    /*__ROUTES_START__*/  ... /*__ROUTES_END__*/   ← recommendation.routes_for_map()
    /*__AKW_START__*/     ... /*__AKW_END__*/      ← recommendation.ATTRACTION_KEYWORDS

**为什么要有这个脚本。** 这两份副本不 import、不注入，纯靠人手抄。历史上它俩都
走样过：ATTRACTION_KEYWORDS 那份在上一座景区时期就 stale 了（键名还写着「佛手
广场」），表现是单独双击打开地图调试时问答联动**静默失效**；ROUTES 那份走样则是
「数字人讲了路线、左边列表一个序号都不亮」，同样不报错。这两类错误人眼扫不出来，
而 tools/check_scenic_alignment.py 只能**事后**抓到 —— 它比较的是产物，不是过程。
手工抄一次就会错一次，所以干脆别抄：改完 recommendation.py 跑一下这个脚本。

⚠️ 改了 ROUTE_DATA 之后**必须**跑一遍自检，本脚本只保证格式与权威源一致，
   不保证站点名真的对应地图里的景点：
       D:\\kissdoll\\Anaconda3\\envs\\sadtalker\\python.exe tools/check_scenic_alignment.py
"""
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src.utils.recommendation import routes_for_map, ATTRACTION_KEYWORDS   # noqa: E402

MAP_HTML = os.path.join(ROOT, 'assets', 'scenic_map.html')

R_S, R_E = '/*__ROUTES_START__*/', '/*__ROUTES_END__*/'
A_S, A_E = '/*__AKW_START__*/', '/*__AKW_END__*/'


def _dump_kw(table):
    """关键词表 → JS 对象字面量。键名带双引号（与旁边那段注释的约定一致）。"""
    lines = []
    items = list(table.items())
    for i, (label, kws) in enumerate(items):
        body = ', '.join(json.dumps(k, ensure_ascii=False) for k in kws)
        tail = ',' if i < len(items) - 1 else ''
        lines.append(f'  {json.dumps(label, ensure_ascii=False)}: [{body}]{tail}')
    return 'const ATTRACTION_KEYWORDS = {\n' + '\n'.join(lines) + '\n};'


def _wrap(prefix, items, width=78):
    """['a', 'b', ...] → 折行成多行 JS 数组文本，缩进对齐 prefix。"""
    out, line = [], prefix
    for i, it in enumerate(items):
        piece = json.dumps(it, ensure_ascii=False) + (', ' if i < len(items) - 1 else ']')
        if len(line) + len(piece) > width and line != prefix:
            out.append(line)
            line = ' ' * len(prefix)
        line += piece
    out.append(line)
    return '\n'.join(out)


def _dump_routes():
    """路线表 → JS 对象字面量。

    **刻意不用 json.dumps(indent=2)**：它会把每个数组元素单占一行，整段从 25 行
    涨到 200 多行，一个手改的文件被撑成这样没人会愿意读。所以数值仍走 json.dumps
    （保证转义和引号一定合法），只是排版自己折。自检那侧是 json.loads 后逐字段
    比对，排版本来就不参与比较。
    """
    d = routes_for_map()
    lines = ['const ROUTE_DATA = {',
             _wrap('  "intent": [', d['intent']) + ',',
             _wrap('  "transport": [', d['transport']) + ',',
             '  "routes": [']
    for i, r in enumerate(d['routes']):
        tail = ',' if i < len(d['routes']) - 1 else ''
        lines.append(f'    {{ "id": {json.dumps(r["id"], ensure_ascii=False)}, '
                     f'"name": {json.dumps(r["name"], ensure_ascii=False)},')
        lines.append(f'      "label": {json.dumps(r["label"], ensure_ascii=False)},')
        lines.append(_wrap('      "alias": [', r['alias']) + ',')
        # _wrap 自己会收上数组的 `]`（prefix 里已含开头的 `[`），这里只需要补对象
        # 的 `}` 和条目分隔符。
        lines.append(_wrap('      "stops": [', r['stops']) + f' }}{tail}')
    lines += ['  ]', '};']
    return '\n'.join(lines)


def _replace_block(src, start, end, body):
    """把 start..end 两个标记之间的内容换成 body，返回 (新文本, 是否变了)。"""
    head, sep, rest = src.partition(start)
    old, sep2, tail = rest.partition(end)
    if not sep or not sep2:
        raise SystemExit(f'找不到注入口 {start} .. {end} —— 地图文件被改过？')
    new = f'{start}\n{body}\n{end}'
    if f'{start}{old}{end}' == new:
        return src, False
    return head + new + tail, True


def main():
    with open(MAP_HTML, encoding='utf-8-sig') as f:
        src = f.read()

    changed = []
    src, ch = _replace_block(src, R_S, R_E, _dump_routes())
    changed.append(('ROUTE_DATA', ch))
    src, ch = _replace_block(src, A_S, A_E, _dump_kw(ATTRACTION_KEYWORDS))
    changed.append(('ATTRACTION_KEYWORDS', ch))

    for name, ch in changed:
        print(f'  {"已更新" if ch else "已一致"}  {name}')

    if any(ch for _, ch in changed):
        with open(MAP_HTML, 'w', encoding='utf-8', newline='\n') as f:
            f.write(src)
        print(f'\n已写入 {MAP_HTML}')
    else:
        print('\n两份副本都与权威源一致，文件未改动')

    print('跑一遍自检确认：'
          'D:\\kissdoll\\Anaconda3\\envs\\sadtalker\\python.exe tools/check_scenic_alignment.py')


if __name__ == '__main__':
    main()
