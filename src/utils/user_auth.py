"""
简易用户认证系统 — JSON 持久化存储。
"""

import os
import json
import hashlib
import uuid
from datetime import datetime
from typing import Optional, Tuple

AUTH_FILE = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'users.json')


def _hash(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def _load() -> dict:
    if not os.path.exists(AUTH_FILE):
        return {}
    try:
        with open(AUTH_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def _save(data: dict):
    os.makedirs(os.path.dirname(AUTH_FILE), exist_ok=True)
    with open(AUTH_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def register(username: str, password: str, role: str = 'user') -> Tuple[bool, str]:
    """注册新用户。返回 (成功, 消息)"""
    username = username.strip()
    if not username or len(username) < 2:
        return False, "用户名至少 2 个字符"
    if not password or len(password) < 4:
        return False, "密码至少 4 位"

    users = _load()
    if username in users:
        return False, f"用户「{username}」已存在"

    users[username] = {
        'password': _hash(password),
        'role': role,
        'id': uuid.uuid4().hex[:8],
        'created_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'last_login': '',
        'status': 'active',
    }
    _save(users)
    return True, "注册成功，请登录"


def login(username: str, password: str) -> Tuple[bool, str, Optional[dict]]:
    """登录。返回 (成功, 消息, 用户信息或None)"""
    username = username.strip()
    if not username or not password:
        return False, "请输入用户名和密码", None

    users = _load()
    if username not in users:
        return False, "用户名不存在", None

    user = users[username]
    if user['password'] != _hash(password):
        return False, "密码错误", None

    # 补齐旧用户缺失字段
    if 'status' not in user:
        user['status'] = 'active'
    if 'created_at' not in user:
        user['created_at'] = ''

    if user.get('status') == 'banned':
        return False, "账号已被封禁，请联系管理员", None

    # 更新最后登录时间
    user['last_login'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    _save(users)

    return True, "登录成功", {
        'username': username,
        'role': user['role'],
        'id': user.get('id', ''),
    }


def ensure_admin():
    """确保至少有一个管理员账号存在 + 补齐旧用户缺失字段"""
    users = _load()
    changed = False

    # 补齐旧用户缺失字段
    for u in users.values():
        if 'status' not in u:
            u['status'] = 'active'
            changed = True
        if 'last_login' not in u:
            u['last_login'] = ''
            changed = True
        if 'created_at' not in u:
            u['created_at'] = ''
            changed = True

    admin_exists = any(u.get('role') == 'admin' for u in users.values())
    if not admin_exists:
        users['admin'] = {
            'password': _hash('admin123'),
            'role': 'admin',
            'id': 'admin001',
            'created_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'last_login': '',
            'status': 'active',
        }
        changed = True

    if changed:
        _save(users)


def list_users() -> list:
    """列出所有用户（管理员功能）"""
    users = _load()
    result = []
    for name, info in users.items():
        result.append({
            'username': name,
            'role': info['role'],
            'id': info.get('id', ''),
            'status': info.get('status', 'active'),
            'last_login': info.get('last_login', ''),
            'created_at': info.get('created_at', ''),
        })
    return result


def change_password(username: str, old_password: str, new_password: str) -> Tuple[bool, str]:
    """修改密码。返回 (成功, 消息)"""
    username = username.strip()
    if not old_password or not new_password:
        return False, "请填写旧密码和新密码"
    if len(new_password) < 4:
        return False, "新密码至少 4 位"
    if old_password == new_password:
        return False, "新密码不能与旧密码相同"

    users = _load()
    if username not in users:
        return False, "用户不存在"

    user = users[username]
    if user['password'] != _hash(old_password):
        return False, "旧密码错误"

    user['password'] = _hash(new_password)
    _save(users)
    return True, "密码修改成功"


def delete_user(username: str) -> bool:
    """删除用户（管理员功能）"""
    users = _load()
    if username == 'admin':
        return False  # 不能删除主管理员
    if username in users:
        del users[username]
        _save(users)
        return True
    return False


def ban_user(username: str) -> Tuple[bool, str]:
    """封禁用户"""
    users = _load()
    if username == 'admin':
        return False, "不能封禁主管理员"
    if username not in users:
        return False, "用户不存在"
    if users[username].get('status') == 'banned':
        return False, "该用户已被封禁"
    users[username]['status'] = 'banned'
    _save(users)
    return True, f"已封禁「{username}」"


def unban_user(username: str) -> Tuple[bool, str]:
    """解封用户"""
    users = _load()
    if username not in users:
        return False, "用户不存在"
    if users[username].get('status') != 'banned':
        return False, "该用户未被封禁"
    users[username]['status'] = 'active'
    _save(users)
    return True, f"已解封「{username}」"


def cleanup_inactive(days: int = 40) -> Tuple[int, list]:
    """删除 N 天未登录的普通用户。返回 (删除数, 用户名列表)"""
    users = _load()
    today = datetime.now()
    to_delete = []
    for name, info in users.items():
        if name == 'admin':
            continue
        if info.get('role') == 'admin':
            continue
        last = info.get('last_login', '')
        if not last:
            # 从未登录过的用户，看创建时间
            last = info.get('created_at', '')
        if not last:
            continue
        try:
            last_dt = datetime.strptime(last[:10], '%Y-%m-%d')
            if (today - last_dt).days > days:
                to_delete.append(name)
        except Exception:
            continue
    for name in to_delete:
        del users[name]
    _save(users)
    return len(to_delete), to_delete


def add_user_by_admin(username: str, password: str) -> Tuple[bool, str]:
    """管理员新增用户（跳过注册长度检查，使用默认密码）"""
    return register(username, password, role='user')
