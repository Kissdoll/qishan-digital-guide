"""追加标注清晰的景点评价演示数据。实际写入前应停止应用，默认只预览。"""
import argparse
from collections import defaultdict
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.utils.scenic_map_data import load_attractions

BATCH = 'spot-ranking-demo-20261019'
TARGETS = {
    '大雄宝殿': 4.6, '天王殿': 4.5, '放生池·观音岛': 4.4, '石松古寺': 4.3,
    '罗汉园': 4.2, '山门': 4.1, '入不二门牌坊': 4.0, '五观堂·万缘斋': 3.9,
    '弘法楼': 3.8, '万福讲堂': 3.7, '上客堂': 3.6, '尊客堂': 3.5,
    '迎宾楼': 3.4, '中医慈善堂': 3.3, '素食餐厅': 3.2,
}
TOPICS = [
    ('建筑观赏', '这次在{name}留意了建筑细节，整体观赏体验{feeling}，希望导览中能补充更多构造知识。'),
    ('步行指引', '从前一个景点步行到{name}，沿途方向的辨认体验{feeling}，第一次来建议提前查看地图。'),
    ('亲子同行', '和家人一起参观{name}，孩子对这里很感兴趣，家庭游览体验{feeling}，适合放慢节奏。'),
    ('老人出行', '陪长辈游览{name}，步行和停留的整体感受{feeling}，希望休息位置的提示更醒目。'),
    ('讲解内容', '听完关于{name}的讲解再参观，对景点的理解更清楚，这部分体验{feeling}。'),
    ('摄影体验', '在{name}停下来观察光线和取景角度，拍照体验{feeling}，也提醒大家注意不要影响其他游客。'),
    ('游览秩序', '参观{name}时比较关注现场秩序，总体感受{feeling}，希望高峰时段能保持清晰的游览动线。'),
    ('环境感受', '{name}这一站的环境给我留下了印象，停留体验{feeling}，希望大家共同保持整洁安静。'),
    ('文化理解', '来{name}之前先看了一些文化介绍，现场参观的收获{feeling}，希望增加通俗易懂的说明。'),
    ('时间安排', '这次给{name}单独预留了参观时间，游览节奏{feeling}，赶时间的游客可以先规划好路线。'),
    ('地图联动', '通过导览地图找到{name}，找路体验{feeling}，景点照片对识别位置很有帮助。'),
    ('慢游观察', '没有赶着离开{name}，而是慢慢看了周围的细节，这次停留的整体感受{feeling}。'),
    ('首次参观', '第一次来到{name}，对这里的第一印象{feeling}，希望后续能看到更丰富的参观提示。'),
    ('行程衔接', '把{name}安排在半日行程中，前后景点衔接的体验{feeling}，建议出发前确认步行顺序。'),
]
FEELINGS = {1: '未达到预期', 2: '有待改善', 3: '尚可', 4: '不错', 5: '很好'}


def valid_rating(row):
    return (row.get('public') and row.get('source') == 'visitor_comment_area'
            and type(row.get('rating')) is int and 1 <= row['rating'] <= 5)


def build_demo_records(existing, spots, now=None):
    """仅生成缺少的固定 ID；不改真实评论或已有演示评论的评分和互动。"""
    now = now or datetime.now()
    names = {s['name'] for s in spots}
    if not set(TARGETS).issubset(names):
        raise ValueError('景点名单与这批演示方案不匹配，请检查后再执行。')
    ids = {r['id'] for r in existing}
    base = defaultdict(list)
    for row in existing:
        if row.get('demo_batch') != BATCH and valid_rating(row):
            base[row.get('spot')].append(row['rating'])
    added = []
    for spot_index, (name, target) in enumerate(TARGETS.items()):
        scores = [3, 4, 5, 4, 3, 5, 4, 3, 4, 5, 3, 4, 3, 4]
        desired = round(target * (len(base[name]) + len(scores))) - sum(base[name])
        desired = min(5 * len(scores), max(len(scores), desired))
        rng = random.Random(name)
        while sum(scores) != desired:
            step = 1 if sum(scores) < desired else -1
            choices = [i for i, score in enumerate(scores) if 1 <= score + step <= 5]
            scores[rng.choice(choices)] += step
        key = hashlib.sha256(name.encode('utf-8')).hexdigest()[:10]
        for index, ((topic, pattern), score) in enumerate(zip(TOPICS, scores)):
            record_id = f'demo-spot-ranking-{key}-{index:02d}'
            if record_id in ids:
                continue
            added.append(dict(
                id=record_id, timestamp=(now - timedelta(minutes=spot_index * 47 + index * 3 + 1)).strftime('%Y-%m-%d %H:%M:%S'),
                username=f'演示游客_补充{(spot_index * 7 + index) % 35 + 1:02d}', user_id='',
                rating=score, comment=pattern.format(name=name, feeling=FEELINGS[score]),
                chat_log_id='', public=True, source='visitor_comment_area', kind='spot', spot=name,
                scenic_name='旗山万佛寺', is_demo=True, demo_batch=BATCH, demo_topic=topic,
                import_note='演示评价，仅用于评论、评分排序及地图编号联动验证。', votes={}, replies=[]))
    return added


def enrich(folder, spots, apply=False):
    folder = Path(folder).resolve()
    path = folder / 'visitor_reviews.json'
    original = path.read_bytes() if path.exists() else b'[]'
    records = json.loads(original.decode('utf-8-sig'))
    if (not isinstance(records, list) or any(not isinstance(r, dict) or not r.get('id') for r in records)
            or len({r['id'] for r in records}) != len(records)):
        raise ValueError('评论库格式或编号异常，停止导入。')
    added = build_demo_records(records, spots)
    result = records + added
    groups = defaultdict(list)
    for row in result:
        if valid_rating(row) and row.get('spot') in TARGETS:
            groups[row['spot']].append(row['rating'])
    ranking = sorted((dict(spot=s, average=round(sum(v)/len(v), 3), count=len(v))
                      for s, v in groups.items()), key=lambda r: -r['average'])
    report = dict(added=len(added), total=len(result), applied=bool(apply and added), ranking=ranking)
    if apply and added:
        backup = folder / 'backups' / datetime.now().strftime('before-spot-ranking-%Y%m%d-%H%M%S-%f')
        backup.mkdir(parents=True, exist_ok=False)
        if path.exists():
            shutil.copy2(path, backup / path.name)
        report['backup'] = str(backup)
        (backup / 'import_manifest.json').write_text(json.dumps(
            dict(batch=BATCH, added_ids=[r['id'] for r in added], report=report), ensure_ascii=False, indent=2), encoding='utf-8')
        # 防止预览和写入之间被其它进程改动。仍须停服执行，避免跨进程覆盖。
        if path.exists() and path.read_bytes() != original:
            raise RuntimeError('评论库已变化，请停止应用后重试。')
        tmp = path.with_suffix('.ranking.tmp')
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, path)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', default=str(ROOT / 'data'))
    parser.add_argument('--apply', action='store_true', help='已停止应用后，备份并追加演示评论')
    args = parser.parse_args()
    print(json.dumps(enrich(args.data_dir, load_attractions(), args.apply), ensure_ascii=False, indent=2))
