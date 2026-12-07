"""管理员按记录编号维护对话和私有产品建议，保留修改前备份。"""
import hashlib
import json
import uuid
from datetime import datetime
from pathlib import Path
from src.utils import data_store as store
from src.utils.user_auth import require_section
from src.utils.ratings import normalize_rating

FILES = {'chat': 'chat_logs.json', 'feedback': 'feedback.json'}


def _records(kind):
    if kind not in FILES:
        raise ValueError('请选择有效的记录类型。')
    from src.utils.scenic_sites import scoped_path
    path = scoped_path(Path(store.DATA_DIR) / FILES[kind])
    if not path.exists():
        return []
    try:
        records = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(records, list):
            raise ValueError('记录格式错误')
        return records
    except (ValueError, OSError) as exc:
        raise RuntimeError('记录文件无法读取，未覆盖已有数据。') from exc


def revision(record):
    return hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def _find(records, record_id):
    row = next((r for r in records if r.get('id') == record_id), None)
    if row is None:
        raise ValueError('该记录已不存在，请刷新列表后重新选择。')
    return row


def get_record(user, kind, record_id):
    require_section(user, 'console')
    with store._w_lock:
        return dict(_find(_records(kind), record_id))


def _backup(kind, record, actor, action):
    root = Path(store.DATA_DIR) / 'backups' / 'admin-records'
    root.mkdir(parents=True, exist_ok=True)
    name = kind + '-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex + '.json'
    payload = dict(kind=kind, action=action, record_id=record['id'],
                   actor=actor['username'], actor_id=actor['id'], timestamp=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                   record=record)
    (root / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')


def edit_record(user, kind, record_id, expected_revision, **fields):
    actor = require_section(user, 'console')
    allowed = {'user_message', 'assistant_reply', 'status', 'error'} if kind == 'chat' else {'rating', 'comment'}
    if set(fields) != allowed:
        raise ValueError('编辑字段不完整或包含不允许修改的内容。')
    with store._w_lock:
        rows = _records(kind)
        original = _find(rows, record_id)
        if not expected_revision or revision(original) != expected_revision:
            raise ValueError('该记录已发生变化，请重新选择后编辑，避免覆盖其他修改。')
        if kind == 'chat':
            for key, limit in [('user_message', 8000), ('assistant_reply', 24000), ('error', 200)]:
                fields[key] = str(fields[key] or '').strip()
                if len(fields[key]) > limit:
                    raise ValueError(f"{ {'user_message': '游客提问', 'assistant_reply': '导游回复', 'error': '错误信息'}[key]}超过长度限制（{limit} 字）。")
            if not fields['user_message'] and not original.get('images'):
                raise ValueError('游客提问不能为空。')
            if fields['status'] not in ('ok', 'partial', 'error'):
                raise ValueError('请选择有效的对话状态。')
            if not fields['assistant_reply'] and fields['status'] == 'ok':
                raise ValueError('成功状态的导游回复不能为空。')
        else:
            fields['rating'] = normalize_rating(fields['rating'])
            fields['comment'] = str(fields['comment'] or '').strip()
            if not fields['comment'] or len(fields['comment']) > 2000:
                raise ValueError('产品建议请输入 1～2000 字。')
        updated = dict(original, **fields, last_edited_by=actor['username'], last_edited_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        _backup(kind, original, actor, 'edit')
        rows[rows.index(original)] = updated
        store._save_json(FILES[kind], rows)
        return updated


def delete_record(user, kind, record_id, expected_revision):
    actor = require_section(user, 'console')
    with store._w_lock:
        rows = _records(kind)
        original = _find(rows, record_id)
        if not expected_revision or revision(original) != expected_revision:
            raise ValueError('该记录已发生变化，请重新选择后删除。')
        _backup(kind, original, actor, 'delete')
        store._save_json(FILES[kind], [r for r in rows if r.get('id') != record_id])
        return original
