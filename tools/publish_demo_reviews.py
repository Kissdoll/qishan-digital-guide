"""把已灌入的路演演示反馈补上 public 标记，让「游客反馈」板块可见。

背景：feedback.json 里 2420 条记录没有一条带 public，而板块只读 public 为真的
（src/utils/data_store.py:get_public_feedback），所以路演时点进去永远是「暂无评论」。
seed_demo_data.py 已修，本脚本负责把**存量**补上，可重复执行。

只动 demo_batch == TAG 的演示记录；游客通过「使用反馈」提交的真实记录一律保持
私有 —— 那个入口的语义是提给管理员看，不是公开发表。

    python tools/publish_demo_reviews.py [--dry-run]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
TAG = 'roadshow-20260928'


def main():
    dry = '--dry-run' in sys.argv
    path = DATA / 'feedback.json'
    feedback = json.loads(path.read_text(encoding='utf-8'))
    chats = {row['id']: row for row in json.loads((DATA / 'chat_logs.json').read_text(encoding='utf-8'))}

    changed = 0
    for item in feedback:
        if item.get('demo_batch') != TAG or item.get('public'):
            continue
        item['public'] = True
        # 昵称从关联的提问记录带过来；板块会把首尾各留一字遮掉中间。
        item.setdefault('username', chats.get(item.get('chat_log_id'), {}).get('username', '游客'))
        changed += 1

    public = sum(1 for item in feedback if item.get('public'))
    print(f'待补 {changed} 条；补后 public 共 {public} 条 / 全库 {len(feedback)} 条')
    if dry:
        print('--dry-run，未写盘')
        return
    if not changed:
        print('已是最新，未写盘')
        return
    path.write_text(json.dumps(feedback, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'已写回 {path}')


if __name__ == '__main__':
    main()
