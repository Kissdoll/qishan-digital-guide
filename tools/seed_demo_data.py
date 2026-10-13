"""Add reproducible roadshow records without replacing real data (idempotent)."""
import hashlib
import json
import math
import os
import random
import shutil
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.utils.scenic_map_data import load_attractions
from src.utils.user_profile import score_message

DATA = ROOT / 'data'
TAG = 'roadshow-20260928'
PASSWORD = 'ScenicDemo_2026!'


def read(name, default):
    p = DATA / name
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else default


def main():
    rng = random.Random(20260928)
    now = datetime.now()
    end = now.replace(hour=0, minute=0, second=0, microsecond=0)
    spots = load_attractions()
    names = [s['name'] for s in spots]
    users, profiles = read('users.json', {}), read('user_profiles.json', {})
    original = {n: (DATA / n).stat().st_mtime_ns if (DATA / n).exists() else None
                for n in ['users.json', 'user_profiles.json', 'chat_logs.json', 'feedback.json', 'spot_visits.json']}
    logs = [r for r in read('chat_logs.json', []) if r.get('demo_batch') != TAG]
    feedback = [r for r in read('feedback.json', []) if r.get('demo_batch') != TAG]
    heat = [r for r in read('spot_visits.json', []) if r.get('demo_batch') != TAG]
    stamp = lambda d: d.strftime('%Y-%m-%d %H:%M:%S')
    question_patterns = [
        '请介绍一下{n}的历史文化。', '{n}有什么适合拍照的地方？',
        '带老人游览{n}，有什么需要注意的？', '亲子游去{n}能看到什么？',
        '从山门到{n}应该怎么逛？', '想看{n}的照片和介绍。',
        '第一次来，{n}有什么特色？', '上午去{n}，能安排哪些周边景点？',
        '我对古建筑感兴趣，{n}值得仔细看吗？', '下午在{n}附近游玩，有哪些建议？',
        '帮我安排包括{n}的两小时路线。', '{n}有哪些文化细节容易错过？']
    good = ['介绍清楚，路线也好理解。', '照片和景点介绍对应，找地方方便。', '老人觉得语音讲解很实用。', '文化细节讲得不错，希望增加方言音色。']
    neutral = ['总体能用，视频等待时间希望再短一些。', '地图切换很方便，文字可以再大一点。', '希望补充更多无障碍游览信息。']
    bad = ['网络不好时回答等待较久。', '视频生成速度还需要优化。', '路线说明还可以更具体。']
    for i in range(1, 201):
        name = f'demo_{i:03d}'
        if name in users and users[name].get('demo_batch') != TAG:
            raise RuntimeError(f'{name} 已存在且不是本批演示用户，停止以保护原账号。')
        created = end - timedelta(days=rng.randint(61, 120))
        users[name] = dict(password=hashlib.sha256(PASSWORD.encode()).hexdigest(), role='user',
                           id=f'demo-user-{i:03d}', created_at=stamp(created),
                           last_login=stamp(end - timedelta(days=rng.randint(1, 25), hours=rng.randint(0, 10))),
                           status='active', is_demo=True, demo_batch=TAG)
        profiles[name] = dict(username=name, created_at=stamp(created), updated_at='', question_count=0,
                              category_counts={}, recent_questions=[], summary='合成演示用户画像',
                              summary_at_count=0, is_demo=True, demo_batch=TAG)
    generated = []
    for i in range(8000):
        user = f'demo_{rng.randint(1, 200):03d}'
        spot = rng.choices(spots, weights=[12, 10, 9, 14, 7, 5, 5, 10, 3, 2, 4, 3, 4, 3, 9])[0]
        when = end - timedelta(days=rng.randint(1, 60)) + timedelta(hours=rng.randint(7, 18), minutes=rng.randint(0, 59))
        question = rng.choice(question_patterns).format(n=spot['name'])
        status = rng.choices(['ok', 'partial', 'error'], [94, 4, 2])[0]
        llm, tts = rng.randint(600, 4200), rng.randint(1500, 16000)
        render = rng.randint(12000, 85000) if i % 4 == 0 and status == 'ok' else None
        row = dict(id=f'demo-chat-{i:05d}', timestamp=stamp(when), date=str(when.date()), username=user,
                   user_message=question, assistant_reply=f'【演示回答】{spot["desc"]}。具体开放安排请以现场公告为准。',
                   model=rng.choice(['qwen-flash', 'qwen-plus', 'qwen-max']), voice='zh-CN-XiaoxiaoNeural',
                   status=status, error='模拟网络异常' if status == 'error' else '',
                   llm_ms=llm, tts_ms=tts, render_ms=render, total_ms=llm+tts+render if render else None,
                   images=[], image_count=0, spot=spot['name'], is_demo=True, demo_batch=TAG)
        generated.append(row)
        profile = profiles[user]
        profile['question_count'] += 1
        profile['updated_at'] = max(profile['updated_at'], row['timestamp'])
        for category in score_message(question):
            profile['category_counts'][category] = profile['category_counts'].get(category, 0) + 1
        profile['recent_questions'] = (profile['recent_questions'] + [question])[-8:]
    for i, chat in enumerate(rng.sample(generated, 2400)):
        rating = rng.choices([1, 2, 3, 4, 5], [3, 7, 15, 35, 40])[0]
        comment = rng.choice(good if rating >= 4 else neutral if rating == 3 else bad)
        # public=True + username：这两项是「游客反馈」板块**唯一**的取数条件
        # （见 data_store.get_public_feedback，它只挑 item['public'] 为真的）。
        # 早先这里两者都没写，2420 条演示反馈因此一条都进不了板块，路演时
        # 点进去只有「暂无评论」。username 从关联的提问记录带过来而不是留空 ——
        # public_reviews 会把昵称遮成首尾各留一字，留空则 2400 条全显示「游***客」。
        feedback.append(dict(id=f'demo-feedback-{i:05d}', chat_log_id=chat['id'], timestamp=chat['timestamp'],
                             rating=rating, comment=f'【演示反馈】{comment}', username=chat['username'],
                             public=True, is_demo=True, demo_batch=TAG))
    for day_index in range(1, 61):
        day = end - timedelta(days=day_index)
        weekend = 1.55 if day.weekday() >= 5 else 1.0
        for index, name in enumerate(names):
            for hour in range(7, 20):
                peak = 12 if name in ('素食餐厅', '五观堂·万缘斋') else 10.5 if index < 4 else 14
                base = 14 + 45 * math.exp(-((hour-peak)/2.5)**2)
                visits = int(base * weekend * rng.uniform(.65, 1.35) * (1.4 if index in (0, 1, 3, 7) else .8))
                heat.append(dict(id=f'demo-visit-{day_index:02d}-{index:02d}-{hour}', date=str(day.date()),
                                 hour=hour, spot=name, visits=visits, source='synthetic',
                                 is_demo=True, demo_batch=TAG))
    records = {'users.json': users, 'user_profiles.json': profiles,
               'chat_logs.json': logs + generated, 'feedback.json': feedback, 'spot_visits.json': heat}
    backup = DATA / 'backups' / now.strftime('before-demo-%Y%m%d-%H%M%S')
    backup.mkdir(parents=True, exist_ok=True)
    for name in records:
        path = DATA / name
        if path.exists():
            shutil.copy2(path, backup / name)
    # Stage all files, then reject a concurrent write before touching live files.
    for name, content in records.items():
        (DATA / (name + '.seed.tmp')).write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding='utf-8')
    for name, before in original.items():
        after = (DATA / name).stat().st_mtime_ns if (DATA / name).exists() else None
        if after != before:
            raise RuntimeError('检测到运行中应用正在写数据，请在空闲时重试；原数据未替换。')
    for name in records:
        os.replace(DATA / (name + '.seed.tmp'), DATA / name)
    manifest = dict(batch=TAG, synthetic=True, users=200, questions=8000, feedback=2400, heat=11700,
                    days=60, start=str((end-timedelta(days=60)).date()), end=str((end-timedelta(days=1)).date()),
                    backup=str(backup), generated_at=stamp(now))
    (DATA / 'demo_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
