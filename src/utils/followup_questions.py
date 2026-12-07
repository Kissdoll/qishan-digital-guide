"""同一轮模型回复中的兴趣分析与后续问题；正文单独用于显示、语音和日志。"""
import json
import re

from src.utils.recommendation import detect_interests
from src.utils.scenic_spots import find_spots


FOLLOWUP_PROMPT = '''
回答正文完成后，为界面的“推荐提问”生成 3 个游客下一步可能想问的问题。
分析游客最近一次提问反映的当前兴趣；简短追问可参考同一会话之前的提问与本轮回答，
当前话题优先，话题变化时及时切换。用游客口吻提出具体问题，不重复已经问过的问题，
不把问题写成建议或回答，不预设景区资料未提供的设施、活动或事实。
正文仍遵守以上语言、事实、长度和路线要求；推荐问题使用相同语言，只作为界面候选，
不要放入讲解正文。正文之后另起一行，严格追加以下标记和 JSON（无 Markdown 代码块）：
<recommended_questions>{"interest":"简短的当前兴趣","questions":["后续问题1？","后续问题2？","后续问题3？"]}</recommended_questions>
'''

_TOPICS = {
    '历史文化': ['石松古寺与万佛寺的历史有什么联系？', '天石和尚破石植松的故事是什么？', '游览时有哪些历史遗迹值得留意？'],
    '佛教文化': ['大雄宝殿的七如来有什么寓意？', '参观佛殿时应注意哪些礼仪？', '白瓷佛像有哪些值得观察的特点？'],
    '建筑艺术': ['寺院的仿宋建筑有哪些特点？', '大雄宝殿的龙柱有哪些细节值得看？', '游览时怎样观察榫卯和斗拱？'],
    '祈福体验': ['在寺院祈福时有哪些礼仪？', '观音岛有哪些值得了解的文化寓意？', '游览放生池时应注意什么？'],
    '禅修体验': ['石松古寺有哪些禅文化故事？', '如何理解用斋时的“食存五观”？', '怎样安排一次安静的寺院游览？'],
    '演出活动': ['在哪里确认寺院近期的活动安排？', '闽台佛教文化论坛有哪些背景？', '万佛宝塔开光庆典有什么意义？'],
    '自然风光': ['放生池和观音岛有哪些观景角度？', '寺院里有哪些适合拍照的地方？', '拍摄寺院风景时需要注意什么？'],
    '美食餐饮': ['五观堂和万缘斋在哪里？', '寺院素斋有哪些特色？', '在寺院用斋时需要注意哪些礼仪？'],
    '住宿休闲': ['如何向寺院咨询周边住宿信息？', '带长辈游览时怎样安排休息？', '半天游览应该怎样控制步行时间？'],
    '票务信息': ['寺院的开放时间如何查询？', '入寺参观有哪些注意事项？', '出发前应确认哪些现场公告？'],
    '交通攻略': ['从地铁站怎样到旗山万佛寺？', '自驾到寺院时怎样确认停车安排？', '乘公交前需要确认哪些交通信息？'],
    '游览路线': ['这条游览路线有哪些值得重点看的景点？', '带孩子游览时怎样安排时间？', '游览途中有哪些需要注意的礼仪？'],
}
_DEFAULTS = ['旗山万佛寺有哪些值得重点看的景点？', '第一次游览寺院需要注意什么？', '半天游览应该怎样安排时间？']


def _key(text):
    return re.sub(r'[\W_]+', '', text or '').casefold()


def _validated(questions, asked, limit=3):
    if not isinstance(questions, list):
        return []
    seen = {_key(text) for text in asked}
    result = []
    for item in questions:
        if not isinstance(item, str):
            continue
        question = re.sub(r'^\s*(?:[-*•]|\d+[.、)])\s*', '', item).strip()
        if not 4 <= len(question) <= 100 or '\n' in question or '<' in question or '>' in question:
            continue
        key = _key(question)
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(question)
        if len(result) == limit:
            break
    return result


def split_reply(response, question, history=None):
    """取出结构化候选；格式异常时按当前话题补齐，标记永不进入口播。"""
    text = str(response or '').strip()
    match = re.search(r'<recommended_questions>(.*?)</recommended_questions>', text, re.S | re.I)
    payload = {}
    if match:
        try:
            payload = json.loads(match.group(1).strip())
            if not isinstance(payload, dict):
                payload = {}
        except (ValueError, TypeError):
            pass
    # 缺少结束标记时也移除元数据，避免 JSON 被念出来。
    answer = re.split(r'<recommended_questions>', text, maxsplit=1, flags=re.I)[0].strip()
    previous = [m.get('content', '') for m in (history or []) if m.get('role') == 'user']
    asked = [question, *previous]
    interests = detect_interests(question)
    if not interests:
        context = next((p for p in reversed(previous) if p and _key(p) != _key(question)), '')
        interests = detect_interests(context or answer)
    category = interests[0][0] if interests else ''
    candidates = payload.get('questions', [])
    candidates = candidates if isinstance(candidates, list) else []
    fallback = list(_TOPICS.get(category, []))
    from src.utils.scenic_sites import is_legacy, active_name, managed_content
    defaults = _DEFAULTS
    if not is_legacy() or managed_content():
        name = active_name()
        fallback = []
        defaults = [f'{name}有哪些已录入的景点？', f'能介绍一下{name}吗？', '参观前需要确认哪些信息？']
    spots = find_spots(question) or find_spots(answer)
    if spots:
        spot = spots[0]
        fallback += [f'{spot}有哪些容易忽略的细节？', f'参观{spot}时需要注意什么？', f'{spot}与附近景点怎样衔接游览？']
    questions = _validated([*candidates, *fallback, *defaults], asked)
    interest = payload.get('interest')
    interest = interest.strip()[:40] if isinstance(interest, str) else category
    return answer, {'interest': interest or category, 'questions': questions}


def questions_from_history(history):
    """只取最近一次完成的讲解，等待新回复时保留已有候选。"""
    for message in reversed(history or []):
        if message.get('role') != 'assistant' or message.get('kind') == 'recommendations':
            continue
        payload = message.get('followup_questions')
        if not isinstance(payload, dict):
            return []
        return _validated(payload.get('questions', []), [])
    return []
