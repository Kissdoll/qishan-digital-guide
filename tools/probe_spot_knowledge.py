# -*- coding: utf-8 -*-
"""只读探针：数字人认不认识地图上的每一个景点？

**这是个人读的证据，不是断言**。确定性的守卫在 `check_scenic_alignment` 的 §13.2
（facts 齐不齐、卡片里有没有全部景点名、两个散文字段会不会互相打架）。这里问的是
另一件事：**模型拿到卡之后，真的照着说了吗** —— 那只能靠真调一次模型看它怎么答。

── 它抓到过什么（2026-09-27 首跑，3 个没进卡片的景点 3 个全中）──────────
  · 否认存在 —— 「旗山万佛寺内暂无独立的『罗汉园』景点」
  · 说反职能 —— 上客堂本是接待云游挂单僧人的（「只对出家师父开放，普通游客
    不能入内」），模型按字面理解成「上等的客堂 = 贵宾接待」，恰好说反
  · 混成另一个景点 —— 问素食餐厅，答成了五观堂·万缘斋
对照组两条（天王殿、万佛殿）都对，所以那不是「模型这一轮状态不好」。

那次的根因是**两份互不引用的景点名单**：地图 15 个、事实卡 8 个，漂到 8 个景点
只在图上、万佛殿只在卡里。同一天已经把两边合成一份数据源（地图的 ATTRACTIONS
是唯一权威，事实卡第二节由它的 `facts` 派生），所以从那天起这些用例是**回归探针**：
下面那几个标签里的「地图有 / 卡里没有」已经不成立了，留着是提醒「这儿曾经错过」。

**什么时候该跑它**：改动 ATTRACTIONS（加减景点、改 facts）、改 scenic_facts、
或换模型之后。前两种改完 §13.2 会告诉你**数据**对不对，但「模型有没有照说」
只有它答得出来。

特意留两组对照，否则「答得不对」说不清是景点的问题还是模型状态：
  · 天王殿 —— 两边都有（对照：应当答得准）
  · 万佛殿 —— 事实卡里有、地图上**没有**（反向对照，也是现状的一个已接受的不对称：
    2026-09-23 实地没拍到照片也没测到坐标，故不配图、不定位，人仍答得出）
另外两组是**最易混的两对**（同一个词曾同时指两边，2026-09-27 才拆开）：
  · 素食餐厅 vs 五观堂·万缘斋（面向游客的吃食 vs 僧人斋堂）
  · 上客堂 vs 尊客堂（云游僧人挂单 vs 对外会客中心）

用法（应用不必在跑，它直接调 LLMTalker，会花 7 次真实调用）：
    D:\\kissdoll\\Anaconda3\\envs\\sadtalker\\python.exe tools/probe_spot_knowledge.py

项目约定：先 import app_sadtalker 再碰 dashscope（SSL 补丁只在应用内生效）。
"""
import os
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app_sadtalker as A                                     # noqa: E402
from src.utils.scenic_facts import (SCENIC_FACTS_PROMPT,      # noqa: E402
                                    SCENIC_TAIL_GUARD)

_BASE = ("你是旗山万佛寺的智能导游助手。请用 2~4 句话回答游客问题，"
         "把关键信息讲清楚，控制在 150 字以内，不要长篇大论。"
         "涉及票价、开放时间、表演场次等可能变动的信息时，不要编造具体数字，"
         "统一回答「具体以景区现场公告为准」。")
SYSTEM = _BASE + SCENIC_FACTS_PROMPT + '\n' + SCENIC_TAIL_GUARD

CASES = [
    # 2026-09-27 首跑时这三条**全错**。标签说的「卡里没有」当天就不成立了
    # （两边已合成一份数据源），留着是为了让人一眼看出「这儿曾经错过」。
    ('曾答错 · 否认存在',      '罗汉园里有什么？简单介绍一下。'),
    ('曾答错 · 说反职能',      '上客堂是做什么用的？'),
    ('曾答错 · 混成另一处',    '素食餐厅在哪儿，有什么吃的？'),
    # 最易混的两对。「素斋」这个词 2026-09-27 之前同时挂在两处，
    # 模型会把它们合并掉（首跑的第三条就是这么错的），所以拆开后要专门问一遍。
    ('易混：餐厅 vs 斋堂',     '五观堂·万缘斋又是做什么的？跟素食餐厅是一处吗？'),
    ('易混：两个客堂',        '上客堂和尊客堂有什么区别？'),
    ('两边都有（对照）',      '天王殿的匾额是谁题写的？'),
    ('卡里有 / 图上没有（反向对照）', '万佛殿里供奉什么？'),
]

inst = A.LLMTalker()
print(f'提示词 {len(SYSTEM)} 字   模型 {inst.default_model}')
print('=' * 78)
for tag, q in CASES:
    msgs = [{'role': 'system', 'content': SYSTEM},
            {'role': 'user', 'content': q}]
    try:
        txt = (inst.test(messages=msgs, model=inst.default_model,
                         max_tokens=400) or '').strip()
    except Exception as e:
        txt = f'[调用失败] {e}'
    print(f'\n【{tag}】{q}')
    print(f'  {txt}')
