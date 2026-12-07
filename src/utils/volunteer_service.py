"""志愿签到与私有调度对话，沿用 JSON 原子落盘和账号实时校验。"""
import json
import math
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.utils import data_store as store, user_auth as auth

SESSIONS = 'volunteer_sessions.json'
MESSAGES = 'volunteer_messages.json'
DISPATCH_ROLES = ('staff',)
SHANGHAI = timezone(timedelta(hours=8))


def stamp(epoch):
    return datetime.fromtimestamp(epoch, SHANGHAI).strftime('%Y-%m-%d %H:%M:%S')


def load(filename):
    from src.utils.scenic_sites import scoped_path
    path = scoped_path(Path(store.DATA_DIR) / filename)
    if not path.exists():
        return []
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
            raise ValueError('记录格式错误')
        return value
    except (OSError, ValueError) as exc:
        raise RuntimeError('志愿服务记录暂时无法读取，请联系管理员；已有记录未被覆盖。') from exc


def owned(row, account):
    return row.get('user_id') == account['id'] and row.get('username') == account['username']


def own_sessions(user):
    account = auth.current_account(user)
    return sorted((r for r in load(SESSIONS) if owned(r, account)),
                  key=lambda r: (r['started_at'], r['id']), reverse=True)


def elapsed(record, now=None):
    if record.get('ended_at') is not None:
        return max(0, int(record.get('duration_seconds', 0)))
    return max(0, int((time.time() if now is None else now) - record['started_at']))


def duration(seconds):
    seconds = max(0, int(seconds))
    return f'{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}'


def location(raw, account, now):
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(value, dict):
            raise ValueError()
        if value.get('error'):
            raise ValueError(str(value['error'])[:180])
        if value.get('account_id') != account['id']:
            raise ValueError('账号已切换，请重新点击签到。')
        lat, lon, accuracy, captured = [float(value[k]) for k in
                                       ('latitude', 'longitude', 'accuracy', 'timestamp')]
        if not all(math.isfinite(n) for n in (lat, lon, accuracy, captured)):
            raise ValueError()
        if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 0 <= accuracy <= 100000):
            raise ValueError()
        if abs(captured / 1000 - now) > 120:
            raise ValueError('定位结果已过期或设备时间不正确，请校准时间后重新签到。')
        return dict(latitude=lat, longitude=lon, accuracy=accuracy, captured_at=stamp(captured / 1000))
    except (KeyError, TypeError, OverflowError) as exc:
        raise ValueError('未取得有效定位，请允许浏览器定位后重新签到。') from exc
    except ValueError as exc:
        raise ValueError(str(exc) or '未取得有效定位，请允许浏览器定位后重新签到。') from exc


def check_in(user, raw):
    account = auth.current_account(user, ('volunteer',))
    now = time.time()
    position = location(raw, account, now)
    with store._w_lock:
        rows = load(SESSIONS)
        if any(owned(r, account) and r.get('ended_at') is None for r in rows):
            raise ValueError('你已签到，服务正在计时，无需重复签到。')
        record = dict(id=uuid.uuid4().hex, user_id=account['id'], username=account['username'],
                      started_at=now, check_in=stamp(now), ended_at=None, check_out='',
                      duration_seconds=None, location=position)
        store._save_json(SESSIONS, rows + [record])
    from src.utils.volunteer_events import HUB
    HUB.publish('check_in', (account['id'],))
    return record


def check_out(user):
    # 降级或角色调整后，仍允许本人结束原先的服务，避免留下无法签退的计时。
    account = auth.current_account(user)
    with store._w_lock:
        rows = load(SESSIONS)
        record = next((r for r in rows if owned(r, account) and r.get('ended_at') is None), None)
        if not record:
            raise ValueError('当前没有正在进行的志愿服务，请先签到。')
        now = max(time.time(), record['started_at'])
        record.update(ended_at=now, check_out=stamp(now), duration_seconds=elapsed(record, now))
        store._save_json(SESSIONS, rows)
    from src.utils.volunteer_events import HUB
    HUB.publish('check_out', (account['id'],))
    return record


def on_duty(user):
    auth.current_account(user, DISPATCH_ROLES)
    accounts = auth._load()
    return [r for r in load(SESSIONS) if r.get('ended_at') is None
            and accounts.get(r.get('username'), {}).get('id') == r.get('user_id')
            and accounts[r['username']].get('status', 'active') == 'active'
            and accounts[r['username']].get('role') == 'volunteer']


def attendance_records(user):
    """工作人员查看当前景区的完整签到签退历史，保留离岗及角色变更前的记录。"""
    auth.current_account(user, DISPATCH_ROLES)
    return sorted(load(SESSIONS), key=lambda row: (row['started_at'], row['id']), reverse=True)


def contacts(user):
    account = auth.current_account(user, ('staff', 'volunteer'))
    roles = DISPATCH_ROLES if account['role'] == 'volunteer' else ('volunteer',)
    return [dict(id=record['id'], username=name, role=record['role'])
            for name, record in auth._load().items()
            if record.get('role') in roles and record.get('status', 'active') == 'active'
            and record.get('id') and record['id'] != account['id']]


def peer(user, target_id):
    account = auth.current_account(user, ('staff', 'volunteer'))
    target = next((r for r in contacts(user) if r['id'] == target_id), None)
    if not target:
        raise PermissionError('请选择有效的调度联系人；仅能与对应的工作人员或志愿者沟通。')
    return account, target


def conversation(user, target_id):
    account, target = peer(user, target_id)
    pair = {(account['id'], account['username']), (target['id'], target['username'])}
    rows = [r for r in load(MESSAGES)
            if {(r.get('sender_id'), r.get('sender_username')),
                (r.get('recipient_id'), r.get('recipient_username'))} == pair]
    return sorted(rows, key=lambda r: (r['epoch'], r['id']))


def send_message(user, target_id, content, images=None):
    account, target = peer(user, target_id)
    content = (content or '').strip()
    if not 1 <= len(content) <= 2000:
        raise ValueError('消息请输入 1～2000 个字符。')
    from src.utils import volunteer_media
    prepared = volunteer_media.prepare(images)
    now = time.time()
    record = dict(id=uuid.uuid4().hex, epoch=now, timestamp=stamp(now),
                  sender_id=account['id'], sender_username=account['username'], sender_role=account['role'],
                  recipient_id=target['id'], recipient_username=target['username'], content=content)
    with store._w_lock:
        rows = load(MESSAGES)
        record['images'] = volunteer_media.save(prepared)
        store._save_json(MESSAGES, rows + [record])
    from src.utils.volunteer_events import HUB
    HUB.publish('message', (account['id'], target['id']))
    return record
