"""为现有工作人员账号填充工作反馈示例；备份原文件，重复运行不覆盖已有记录。"""
import argparse
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
import shutil


def seed(data_dir):
    root = Path(data_dir)
    users = json.loads((root / 'users.json').read_text(encoding='utf-8'))
    active = [(name, row) for name, row in users.items()
              if row.get('role') in ('staff', 'admin', 'developer')
              and row.get('status', 'active') == 'active' and row.get('id')]
    developers = [(name, row) for name, row in active if row['role'] == 'developer']
    if not developers:
        raise ValueError('需要至少一个有效的产品开发者账号来展示双方对话。')
    target = root / 'work_feedback.json'
    records = json.loads(target.read_text(encoding='utf-8')) if target.exists() else []
    if not isinstance(records, list):
        raise ValueError('工作反馈数据格式错误，未覆盖原文件。')
    existing = {row['id'] for row in records}
    developer, dev = developers[0]
    added = []
    samples = [
        ('地图定位入口建议', '功能建议', '游客在手机上查找定位入口较慢，希望按钮更醒目。', '未接收'),
        ('高峰时段讲解响应反馈', '使用体验', '现场体验时，希望等待讲解期间能显示当前处理进度。', '处理中'),
        ('后台景点介绍维护建议', '功能建议', '编辑景点介绍后希望有明确的保存提示，方便核对。', '已处理'),
    ]
    for name, account in active:
        if account['role'] == 'developer':
            continue
        for index, (title, category, content, status) in enumerate(samples):
            key = 'demo-work-' + hashlib.sha256((account['id'] + str(index)).encode()).hexdigest()[:16]
            if key in existing:
                continue
            now = datetime.now() - timedelta(days=2-index)
            stamp = lambda minutes: (now + timedelta(minutes=minutes)).strftime('%Y-%m-%d %H:%M:%S')
            history = [dict(status='未接收', username=name, timestamp=stamp(0))]
            messages = []
            if index:
                history.append(dict(status='处理中', username=developer, timestamp=stamp(1)))
                for minute, who, role, text in [(1, developer, 'developer', '收到反馈，正在核对操作流程。'),
                                               (2, name, account['role'], '补充：主要在手机浏览器上使用，可以按上述流程复现。'),
                                               (3, developer, 'developer', '已完成调整，请再次体验并反馈。' if index == 2 else '了解，我会优先检查手机端体验。')]:
                    messages.append(dict(id=key + '-' + str(minute), username=who, role=role, content=text, timestamp=stamp(minute)))
            if index == 2:
                history.append(dict(status='已处理', username=developer, timestamp=stamp(4)))
            added.append(dict(id=key, title=title, category=category, content=content,
                              sender_username=name, sender_id=account['id'], sender_role=account['role'],
                              recipient_username=developer, recipient_id=dev['id'], recipient_role='developer',
                              status=status, created_at=stamp(0), updated_at=stamp(4),
                              accepted_by=developer if index else '', messages=messages,
                              status_history=history, is_demo=True))
    if added:
        if target.exists():
            backup = root / 'backups' / ('work-feedback-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
            backup.mkdir(parents=True)
            shutil.copy2(target, backup / target.name)
        temporary = target.with_suffix('.seed.tmp')
        temporary.write_text(json.dumps(records + added, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(target)
    return len(added)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=Path(__file__).resolve().parents[1] / 'data')
    args = parser.parse_args()
    print(f'新增 {seed(args.data_dir)} 条工作反馈示例。')
