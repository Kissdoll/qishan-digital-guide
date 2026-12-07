"""后台全部游客评论管理：合并历史公开库与审核日志，查询不迁移数据。"""
from src.utils.scenic_sites import active_name
import copy
import hashlib
import json
import time
import uuid
from datetime import datetime
from src.utils import data_store as store
from src.utils import review_moderation as moderation
from src.utils import user_auth as auth
from src.utils.ratings import normalize_rating

KINDS = ('全部', '景区评价', '景点评论')
STATUSES = ('全部', '已发布', '待审核', '自动拦截', '已删除')


def _epoch(timestamp):
    try:
        return datetime.strptime(timestamp, '%Y-%m-%d %H:%M:%S').timestamp()
    except (TypeError, ValueError):
        return 0


def _view(review, audit):
    base = copy.deepcopy(audit or review)
    if review is not None:
        for name in ('comment', 'rating', 'spot', 'username', 'user_id', 'timestamp'):
            base[name] = review.get(name, '' if name != 'rating' else 5)
    defaults = dict(user_id='', username='', spot='', ip='', history=[], timestamp='')
    for key, value in defaults.items():
        base.setdefault(key, value)
    base.setdefault('created_epoch', _epoch(base['timestamp']))
    base.setdefault('updated_at', base['timestamp'])
    base.setdefault('classification', '未自动审核')
    base.setdefault('reason', 'legacy_review')
    base.setdefault('stage', 'legacy')
    base.setdefault('status', 'published' if review and review.get('public') else 'deleted')
    base['is_public'] = bool(review and review.get('public'))
    base['kind_label'] = '景点评论' if base.get('spot') else '景区评价'
    base['review_id'] = review['id'] if review else None
    base['revision'] = hashlib.sha256(json.dumps(
        dict(review=review, audit=audit), ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
    return base


def _merged():
    audits = moderation._load_records()
    moderation._recover_interrupted(audits)
    reviews = [r for r in moderation._load_reviews() if r.get('source') == 'visitor_comment_area']
    by_audit = {r['id']: r for r in audits}
    result = {}
    for review in reviews:
        key = review.get('moderation_id') or review['id']
        if key in result:
            raise RuntimeError('评论记录编号冲突，请联系开发者。')
        result[key] = _view(review, by_audit.get(key))
    for audit in audits:
        if audit['id'] not in result:
            result[audit['id']] = _view(None, audit)
    return list(result.values())


def list_reviews(user, status='全部', kind='全部', spot='', keyword=''):
    auth.require_section(user, 'console')
    if status not in STATUSES or kind not in KINDS:
        raise ValueError('请选择有效的评论类型或状态。')
    spot, keyword = str(spot or '').strip(), str(keyword or '').strip().casefold()
    with store._w_lock:
        rows = _merged()
        if kind != '全部':
            rows = [r for r in rows if r['kind_label'] == kind]
        if spot:
            rows = [r for r in rows if r.get('spot') == spot]
        if status != '全部':
            if status == '已发布':
                rows = [r for r in rows if r['is_public']]
            else:
                target = {'待审核': 'pending', '自动拦截': 'blocked', '已删除': 'deleted'}[status]
                rows = [r for r in rows if r['status'] == target]
        if keyword:
            fields = ('id', 'comment', 'username', 'user_id', 'spot', 'classification')
            rows = [r for r in rows if any(keyword in str(r.get(k) or '').casefold() for k in fields)]
        return sorted(rows, key=lambda r: (r['created_epoch'], r['id']), reverse=True)


def get_review(user, record_id):
    auth.require_section(user, 'console')
    with store._w_lock:
        return next((r for r in _merged() if r['id'] == record_id), None)


def _find(user, record_id, expected_revision=None):
    row = get_review(user, record_id)
    if row is None:
        raise ValueError('该评论已不存在，请刷新后选择。')
    if expected_revision is not None and (not expected_revision or row['revision'] != expected_revision):
        raise ValueError('该评论已发生变化，请刷新并重新选择，避免覆盖其他修改。')
    if row['status'] == 'processing':
        raise ValueError('该评论正在自动审核，请稍后刷新。')
    return row


def _audit(row, records):
    found = next((r for r in records if r['id'] == row['id']), None)
    if found is not None:
        return found
    internal = {'revision', 'is_public', 'kind_label', 'review_id', 'public', 'votes', 'replies'}
    found = {k: copy.deepcopy(v) for k, v in row.items() if k not in internal}
    records.append(found)
    return found


def _fields(rating, comment, kind, spot, previous_spot=None):
    if kind not in KINDS[1:]:
        raise ValueError('请选择景区评价或景点评论。')
    rating = normalize_rating(rating)
    comment = str(comment or '').strip()
    if not 1 <= len(comment) <= 500:
        raise ValueError('评论请输入 1～500 字。')
    spot = str(spot or '').strip() if kind == '景点评论' else ''
    if kind == '景点评论':
        from src.utils.scenic_map_data import load_all_spots
        if not spot or (spot != previous_spot and spot not in {r['name'] for r in load_all_spots()}):
            raise ValueError('请选择有效景点。')
    return dict(rating=rating, comment=comment, spot=spot, kind='spot' if spot else 'scenic')


def create_review(user, rating, comment, kind='景区评价', spot=''):
    with store._w_lock, auth._auth_lock:
        actor = auth.require_section(user, 'console')
        fields = _fields(rating, comment, kind, spot)
        records = moderation._load_records()
        row = dict(id=uuid.uuid4().hex, username=actor['username'], user_id=actor['id'], ip='',
                   scenic_name=active_name(), timestamp=moderation._now(), created_epoch=time.time(),
                   stage='manual', history=[], **fields)
        moderation._record_result(row, 'pending', '人工维护', 'manual_create', actor['username'])
        records.append(row)
        store._save_json(moderation.LOG_FILE, records)
        moderation._publish(row)
        moderation._record_result(row, 'approved', '人工维护', 'manual_create', actor['username'])
        store._save_json(moderation.LOG_FILE, records)
        return row['id']


def edit_review(user, record_id, expected_revision, rating, comment, kind, spot=''):
    with store._w_lock, auth._auth_lock:
        actor = auth.require_section(user, 'console')
        view = _find(user, record_id, expected_revision)
        if view['status'] == 'deleted':
            raise ValueError('已删除评论不能修改，请新增一条评论。')
        fields = _fields(rating, comment, kind, spot, view.get('spot'))
        records = moderation._load_records()
        audit = _audit(view, records)
        audit.setdefault('history', []).append(dict(
            action='edit', actor=actor['username'], actor_id=actor['id'], timestamp=moderation._now(),
            before={k: copy.deepcopy(view.get(k)) for k in ('comment', 'rating', 'spot', 'classification', 'stage', 'status')},
            after=fields))
        audit.update(**fields, classification='人工维护', stage='manual', updated_at=moderation._now())
        store._save_json(moderation.LOG_FILE, records)
        if view['review_id'] is not None:
            reviews = moderation._load_reviews()
            original = next(r for r in reviews if r['id'] == view['review_id'])
            original.update(**fields, last_edited_by=actor['username'], last_edited_at=moderation._now())
            store._save_json('visitor_reviews.json', reviews)
        return record_id


def act_review(user, record_id, action, expected_revision=None):
    if action not in ('approve', 'delete', 'ban'):
        raise ValueError('请选择有效操作。')
    with store._w_lock, auth._auth_lock:
        auth.require_section(user, 'console')
        row = _find(user, record_id, expected_revision)
        if action == 'approve' and row['is_public']:
            return '该评论已发布，无需重复通过。'
        records = moderation._load_records()
        _audit(row, records)
        store._save_json(moderation.LOG_FILE, records)
        return moderation.moderate_record(user, record_id, action)
