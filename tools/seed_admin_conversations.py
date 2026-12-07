"""追加近期后台演示对话：默认 1 万条，保留现有记录，重复运行不重复生成。"""
import argparse
import json
import random
import shutil
from datetime import datetime, timedelta
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.utils.scenic_map_data import load_all_spots

BATCH = 'admin-conversations-20261014'


def seed(data_dir, count=10000):
    root = Path(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / 'chat_logs.json'
    before = path.stat().st_mtime_ns if path.exists() else None
    rows = json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
    if not isinstance(rows, list):
        raise ValueError('对话记录格式错误，未覆盖原文件。')
    users_path = root / 'users.json'
    users = json.loads(users_path.read_text(encoding='utf-8')) if users_path.exists() else {}
    people = [(name, row.get('id', '')) for name, row in users.items() if row.get('is_demo')]
    if not people:
        people = [(f'示例游客{i:03d}', f'synthetic-only-{i:03d}') for i in range(1, 201)]
    spots = load_all_spots()
    if not spots:
        raise ValueError('没有可用于生成示例的景点。')
    patterns = [('请介绍{n}，有哪些文化特点？', '您可以先了解景点背景，再结合建筑和环境慢慢参观。'),
                ('带家人去{n}，怎么安排游览节奏？', '建议根据同行者体力安排停留，途中适时休息。'),
                ('{n}附近适合拍照吗？有什么建议？', '拍照时请遵守现场规定，不影响其他游客通行。'),
                ('第一次到{n}，应该重点看什么？', '可以先看景点介绍，再留意建筑布局和文化细节。'),
                ('我想在{n}多停留一会儿，请给些游览建议。', '建议预留充足时间，跟随现场标识游览。'),
                ('带老人参观{n}需要注意哪些事项？', '请以老人舒适程度为准，减少连续步行，必要时咨询现场工作人员。'),
                ('{n}的讲解能更通俗一些吗？', '下面先用简明文字说明，再补充值得关注的文化细节。'),
                ('请为我介绍{n}的景点特色。', '参观时可以结合自然环境、人文历史和现场说明来了解。')]
    rng = random.Random(20261014)
    now = datetime.now()
    existing = {r.get('id') for r in rows}
    # 管理员已经删除的本批示例不因重复运行而重新出现。
    for backup in (root / 'backups' / 'admin-records').glob('chat-*.json'):
        saved = json.loads(backup.read_text(encoding='utf-8'))
        if saved.get('action') == 'delete':
            existing.add(saved.get('record_id'))
    generated = []
    for i in range(count):
        record_id = f'{BATCH}-{i:05d}'
        person, user_id = rng.choice(people)
        spot = rng.choice(spots)
        pattern, tip = rng.choice(patterns)
        when = now - timedelta(seconds=rng.randint(0, 30 * 24 * 3600 - 1))
        status = rng.choices(['ok', 'partial', 'error'], [94, 4, 2])[0]
        llm, tts = rng.randint(600, 4000), rng.randint(1000, 14000)
        if record_id in existing:
            continue
        reply = f"{spot['name']}：{spot.get('desc') or '请参考现场介绍。'}\n{tip}" if status != 'error' else ''
        generated.append(dict(id=record_id, timestamp=when.strftime('%Y-%m-%d %H:%M:%S'), date=str(when.date()),
                              username=person, user_id=user_id, scenic_name='旗山万佛寺',
                              user_message=pattern.format(n=spot['name']), assistant_reply=reply,
                              model='qwen-flash', voice='zh-CN-XiaoxiaoNeural', status=status,
                              error='示例：网络响应超时' if status == 'error' else ('示例：语音合成未完成' if status == 'partial' else ''),
                              llm_ms=llm, tts_ms=tts if status == 'ok' else 0, render_ms=None, total_ms=None,
                              images=[], image_count=0, spot=spot['name'], is_demo=True, demo_batch=BATCH))
    if not generated:
        return 0
    backup = root / 'backups' / ('before-admin-conversations-' + now.strftime('%Y%m%d-%H%M%S-%f'))
    backup.mkdir(parents=True)
    if path.exists():
        shutil.copy2(path, backup / path.name)
    temporary = root / 'chat_logs.admin-seed.tmp'
    temporary.write_text(json.dumps(rows + generated, ensure_ascii=False, indent=2), encoding='utf-8')
    after = path.stat().st_mtime_ns if path.exists() else None
    if before != after:
        raise RuntimeError('检测到对话记录在生成期间被修改，原文件未替换，请重试。')
    temporary.replace(path)
    manifest = dict(batch=BATCH, synthetic=True, added=len(generated), total=len(rows)+len(generated),
                    generated_at=now.strftime('%Y-%m-%d %H:%M:%S'), backup=str(backup))
    (root / 'admin_conversations_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return len(generated)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=ROOT / 'data')
    parser.add_argument('--count', type=int, default=10000)
    args = parser.parse_args()
    if not 1 <= args.count <= 100000:
        parser.error('数量需介于 1～100000。')
    print(f'新增 {seed(args.data_dir, args.count)} 条近期后台示例对话。')
