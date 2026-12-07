"""清理已有产品建议的演示前缀，保留原始文件备份，可重复执行。"""
import argparse
import json
from datetime import datetime
from pathlib import Path
import re
import shutil


def clean(data_dir):
    directory = Path(data_dir).resolve()
    path = directory / 'feedback.json'
    if not path.exists():
        return 0
    rows = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(rows, list):
        raise ValueError('产品建议文件格式错误，未进行修改。')
    changed = 0
    for row in rows:
        comment = row.get('comment', '')
        if isinstance(comment, str):
            cleaned = re.sub(r'^(?:\s*【演示反馈】)+\s*', '', comment)
            if cleaned != comment:
                row['comment'] = cleaned
                changed += 1
    if changed:
        backup = directory / 'backups' / ('usage-suggestion-prefix-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
        backup.mkdir(parents=True, exist_ok=False)
        shutil.copy2(path, backup / path.name)
        temporary = path.with_suffix('.json.tmp')
        temporary.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(path)
    return changed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=Path(__file__).resolve().parents[1] / 'data')
    print('已清理产品建议：', clean(parser.parse_args().data_dir))
