"""备份、迁移独立游客评论区、清理纯问候记录、添加可重复运行的演示评论。

先停止应用，再执行；--dry-run 只报告，--data-dir 可用于隔离验证。
"""
import argparse
from collections import Counter
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.utils.data_store import is_greeting_only
from src.utils.scenic_map_data import load_all_spots

TAG = 'visitor-comments-20261013'


def read(folder, name, default):
    path = folder / name
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def demo_reviews(spots, usernames=(), now=None):
    now = now or datetime.now()
    usernames = list(usernames) or [f'演示游客_{i:02d}' for i in range(1, 21)]
    scenic = [
        (5, '景区环境清幽，建筑与山景相映，整体游览体验很好。'),
        (4, '带家人慢慢游览很合适，建议多预留一些休息时间。'),
        (3, '景色不错，希望景区增加更多清晰的步行指引。'),
        (2, '部分路段的方向标识不够直观，第一次来容易绕路。'),
        (5, '文化氛围浓厚，适合静下心来感受寺院建筑。'),
        (4, '整体秩序不错，希望休息区域的提示更容易看到。'),
        (3, '游览内容丰富，不过带老人出行时需要更详细的无障碍信息。'),
        (2, '希望改善休息点的分布，长时间步行后不容易找到休息处。'),
        (5, '自然风光和人文景观都很有特色，适合安排半日慢游。'),
        (4, '带孩子参观很有收获，希望增添一些通俗的文化说明牌。'),
        (3, '总体体验尚可，高峰时段的游览动线可以再优化。'),
        (1, '本次对景区指引和休息设施不太满意，期待后续改善。'),
    ]
    patterns = [
        (5, '参观{name}时很有文化氛围，值得放慢脚步仔细欣赏。'),
        (4, '{name}的景观很有特色，适合与家人一起慢慢游览。'),
        (3, '喜欢{name}的环境，希望现场的介绍牌更详细一些。'),
        (2, '初次前往{name}时有些绕路，希望附近的方向指示更清楚。'),
        (5, '{name}给我留下了很深的印象，建议预留充足时间参观。'),
        (3, '{name}值得一看，带老人同行时希望能更容易找到休息处。'),
    ]
    cases = [('', rating, text) for rating, text in scenic]
    cases.extend((spot['name'], rating, text.format(name=spot['name'])) for spot in spots for rating, text in patterns)
    records = []
    for index, (spot, rating, comment) in enumerate(cases):
        timestamp = (now - timedelta(hours=index * 3 + 1)).strftime('%Y-%m-%d %H:%M:%S')
        row = dict(id=f'demo-review-20261013-{index:04d}', timestamp=timestamp,
                   username=usernames[index % len(usernames)], rating=rating, comment=comment,
                   chat_log_id='', public=True, source='visitor_comment_area',
                   kind='spot' if spot else 'scenic', spot=spot, is_demo=True, demo_batch=TAG,
                   votes={}, replies=[])
        if index % 2 == 0:
            row['votes'] = {usernames[(index + 1) % len(usernames)]: 'up',
                            usernames[(index + 2) % len(usernames)]: 'down'}
            row['replies'] = [
                dict(id=f"demo-reply-{index}-1", username=usernames[(index + 3) % len(usernames)],
                     comment='也有类似感受，希望后续游览体验越来越好。', timestamp=timestamp),
                dict(id=f"demo-reply-{index}-2", username=usernames[(index + 4) % len(usernames)],
                     comment='感谢分享，准备游览时会参考这条建议。', timestamp=timestamp),
            ]
        records.append(row)
    return records


def upgrade(folder, spots, dry_run=False):
    folder = Path(folder)
    logs = read(folder, 'chat_logs.json', [])
    removed = [r for r in logs if is_greeting_only(r.get('user_message')) and not r.get('images') and not r.get('image_count')]
    removed_ids = {r['id'] for r in removed}
    remaining = [r for r in logs if r['id'] not in removed_ids]
    owners = Counter(r.get('username') for r in removed)
    profiles = read(folder, 'user_profiles.json', {})
    for name, profile in profiles.items():
        profile['recent_questions'] = [q for q in profile.get('recent_questions', []) if not is_greeting_only(q)]
        if owners.get(name):
            profile['question_count'] = max(0, profile.get('question_count', 0) - owners[name])
            profile.update(summary='', summary_at_count=0)

    old = read(folder, 'feedback.json', [])
    reviews = read(folder, 'visitor_reviews.json', [])
    ids = {r['id'] for r in reviews}
    migrated_ids = set()
    for row in old:
        # 仅搬迁独立评论区的真实评论；历史产品使用反馈和产品演示反馈不公开。
        if row.get('public') and not row.get('chat_log_id') and not row.get('is_demo'):
            if row['id'] not in ids:
                migrated = dict(row, source='visitor_comment_area', kind='spot' if row.get('spot') else 'scenic')
                reviews.append(migrated)
                ids.add(row['id'])
            migrated_ids.add(row['id'])
    old = [r for r in old if r['id'] not in migrated_ids]
    for row in old:
        row.update(public=False, source='guide_usage_suggestion')
        if row.get('chat_log_id') in removed_ids:
            row['chat_log_id'] = ''
    users = read(folder, 'users.json', {})
    demo_names = [name for name, row in users.items() if row.get('is_demo')]
    added = 0
    for row in demo_reviews(spots, demo_names):
        if row['id'] not in ids:
            reviews.append(row)
            ids.add(row['id'])
            added += 1
    result = dict(deleted_greetings=len(removed), migrated_reviews=len(migrated_ids),
                  added_demo_reviews=added, scenic_reviews=sum(not r.get('spot') for r in reviews),
                  spot_reviews=sum(bool(r.get('spot')) for r in reviews), spots=len(spots), dry_run=dry_run)
    if dry_run:
        return result
    backup = folder / 'backups' / datetime.now().strftime('before-user-features-%Y%m%d-%H%M%S-%f')
    backup.mkdir(parents=True, exist_ok=True)
    data = {'chat_logs.json': remaining, 'feedback.json': old,
            'visitor_reviews.json': reviews, 'user_profiles.json': profiles}
    for name in data:
        if (folder / name).exists():
            shutil.copy2(folder / name, backup / name)
    for name, value in data.items():
        path = folder / name
        temp = path.with_suffix('.json.tmp')
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temp, path)
    result['backup'] = str(backup)
    (backup / 'migration-report.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--data-dir', type=Path, default=ROOT / 'data')
    args = parser.parse_args()
    print(json.dumps(upgrade(args.data_dir, load_all_spots(), args.dry_run), ensure_ascii=False, indent=2))
