"""
简易用户认证系统 — JSON 持久化存储。
"""

import os
import json
import hashlib
import uuid
import re
from threading import RLock
from functools import wraps
from datetime import datetime
from typing import Optional, Tuple

AUTH_FILE = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'users.json')
_auth_lock = RLock()

# ── 角色与板块权限 ────────────────────────────────────────────────────
#
# `role` 是**存进 users.json 的字面值**，改这里的键等于改数据，别随手重命名；
# 中文名只用于界面显示；2026-10-21 增加志愿者身份及专区权限。
#
#   developer  产品开发人员  全部板块（前台四板块 + 运营数据 + 后台管理）
#   admin      后台管理员    前台四板块 + 后台管理
#   staff      景区工作者    前台四板块 + 运营数据
#   user       普通游客      前台四板块
#
# 前台四板块 = AI 数字导游 / 景区地图 / 游览偏好 / 游客反馈。
# 「运营数据」和「后台管理」是**两个**顶层页签，各开各的。
#
# ⚠️ 这张表是**唯一定义处**。app_sadtalker.handle_login 决定那两个页签的显隐、
#    scenic_admin.require_admin 决定能不能改景点资料，两边都从这里取 ——
#    别再各抄一份 `if role == 'admin'`，抄出来的那份不会跟着这张表变。
ROLES = {
    'developer': {'label': '产品开发者',   'ops': True,  'console': True,  'work': True, 'volunteer': True},
    'admin':     {'label': '后台管理员',   'ops': False, 'console': True,  'work': True, 'volunteer': False},
    'staff':     {'label': '景区工作人员', 'ops': True,  'console': False, 'work': True, 'volunteer': True},
    'volunteer': {'label': '志愿者',       'ops': False, 'console': False, 'work': False, 'volunteer': True},
    'user':      {'label': '普通游客',     'ops': False, 'console': False, 'work': False},
}


def role_label(role: str) -> str:
    """角色 → 界面上显示的中文。认不出的角色一律当普通游客。"""
    return ROLES.get(role, ROLES['user'])['label']


def can_open(role: str, section: str) -> bool:
    """这个角色能不能看到 `section` 这块后台板块。

    section 为 'ops'（运营数据）、'console'（后台管理）、'work'（工作反馈）、'volunteer'（志愿者专区）。
    认不出的角色一律按普通游客算（全 False），别改成抛异常 —— 这个函数在
    登录回调里，旧 users.json 里一个没见过的 role 不该把整条登录链打断。
    """
    return bool(ROLES.get(role, ROLES['user']).get(section, False))


def is_backstage(role: str) -> bool:
    """是不是「后台账号」（普通游客以外）。清理僵尸账号拿它划界。"""
    return can_open(role, 'ops') or can_open(role, 'console') or can_open(role, 'volunteer')


def login_device(device='desktop', user_agent=''):
    """结合浏览器检测结果和请求头识别移动端，手机桌面模式也受限制。"""
    if device == 'android':
        return 'android'
    mobile_agent = re.search(r'Android|iPhone|iPad|iPod|Mobile|Windows Phone', user_agent or '', re.I)
    return 'mobile' if device == 'mobile' or mobile_agent else 'desktop'


def current_account(user, roles=None):
    """重新校验会话身份及实时权限，只返回当前账号的非敏感信息。"""
    if (user or {}).get('service_scenic_id'):
        from src.utils.scenic_sites import active_id
        if user['service_scenic_id'] != active_id():
            raise PermissionError('服务景区已切换，请刷新页面后重新登录。')
    name = (user or {}).get('username')
    with _auth_lock:
        record = _load().get(name)
        if not record or record.get('status', 'active') != 'active':
            raise PermissionError('请使用有效账号重新登录。')
        if not (user or {}).get('id') or user['id'] != record.get('id'):
            raise PermissionError('登录状态已失效，请重新登录。')
        role = record.get('role', 'user')
        device = login_device((user or {}).get('client_device'))
        if role == 'developer' and device in ('mobile', 'android'):
            raise PermissionError('开发人员账号仅支持电脑端登录，请使用电脑访问。')
        if roles is not None and role not in roles:
            raise PermissionError('当前账号没有使用该功能的权限。')
        fields = ('id', 'phone', 'email', 'created_at', 'last_login', 'status', 'nickname', 'avatar_file')
        return dict(username=name, role=role, client_device=device, preferences=dict(record.get('preferences') or {}),
                    **{key: record.get(key, '') for key in fields})


def require_section(user, section):
    account = current_account(user)
    if section in ('ops', 'console') and account['client_device'] == 'mobile':
        raise PermissionError('手机端不支持访问后台页面，请使用电脑访问。')
    if not can_open(account['role'], section):
        raise PermissionError('当前账号没有查看该内部板块的权限。')
    return account


def _locked(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        with _auth_lock:
            return fn(*args, **kwargs)
    return wrapped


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
    with open(AUTH_FILE + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(AUTH_FILE + '.tmp', AUTH_FILE)


@_locked
def register(username: str, password: str, role: str = 'user',
             phone: str = '', email: str = '') -> Tuple[bool, str]:
    """注册新用户。返回 (成功, 消息)"""
    username = username.strip()
    if not username or len(username) < 2:
        return False, "用户名至少 2 个字符"
    if not password or len(password) < 4:
        return False, "密码至少 4 位"
    phone = (phone or '').strip()
    email = (email or '').strip().casefold()
    if not re.fullmatch(r'1[3-9]\d{9}', phone):
        return False, "请填写有效的 11 位手机号码"
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        return False, "请填写有效的邮箱地址"
    if len({username.casefold(), phone, email}) != 3:
        return False, "账号不能与电话号码或邮箱相同"
    if role not in ROLES:
        # 认不出的角色一律落成普通游客：真存进去的话 can_open 全部为假，
        # 表现成一个「登录进去什么都看不见」的账号，看不出是角色名拼错了。
        role = 'user'

    users = _load()
    if username in users:
        return False, f"用户「{username}」已存在"
    identifiers = {username.casefold(), phone, email}
    for name, existing in users.items():
        occupied = {name.casefold(), existing.get('phone', '').casefold(),
                    existing.get('email', '').casefold()} - {''}
        if identifiers & occupied:
            return False, "账号、电话号码或邮箱已被使用"

    users[username] = {
        'password': _hash(password),
        'phone': phone,
        'email': email,
        'role': role,
        'id': uuid.uuid4().hex[:8],
        'created_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'last_login': '',
        'status': 'active',
    }
    _save(users)
    return True, "注册成功，请登录"


@_locked
def login(username: str, password: str, device='desktop', user_agent='') -> Tuple[bool, str, Optional[dict]]:
    """登录。返回 (成功, 消息, 用户信息或None)"""
    username = username.strip()
    if not username or not password:
        return False, "请输入账号、电话号码或邮箱及密码", None

    users = _load()
    identifier = username.casefold()
    matches = [name for name, info in users.items()
               if identifier in {name.casefold(), info.get('phone', '').casefold(),
                                 info.get('email', '').casefold()}]
    if len(matches) != 1:
        return False, "账号不存在或登录标识冲突，请联系管理员", None
    username = matches[0]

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

    device = login_device(device, user_agent)
    if user.get('role') == 'developer' and device in ('mobile', 'android'):
        return False, '开发人员账号仅支持电脑端登录，请使用电脑访问。', None

    # 更新最后登录时间
    user['last_login'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    _save(users)

    return True, "登录成功", {
        'username': username,
        'role': user['role'],
        'id': user.get('id', ''),
        'client_device': device,
    }


@_locked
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


@_locked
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


@_locked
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


@_locked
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


@_locked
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


@_locked
def set_user_role(username: str, role: str) -> Tuple[bool, str]:
    """改角色（管理员功能）。返回 (成功, 消息)

    2026-10-13 用户要求把产品用户细分，后台的「用户管理」里要能选角色、
    也要能把现有账号的角色改掉 —— 就是这里。
    """
    username = (username or '').strip()
    if role not in ROLES:
        return False, f"未知角色「{role}」"
    users = _load()
    if username not in users:
        return False, "用户不存在"
    if username == 'admin':
        # 与 delete_user / ban_user 同一道保护：主管理员是 ensure_admin 的兜底，
        # 它的角色被人改掉之后，下次启动会凭空多出一个新的 admin/admin123。
        return False, "不能修改主管理员的角色"
    old = users[username].get('role', 'user')
    if old == role:
        return False, f"「{username}」已经是{role_label(role)}了"
    # 别把最后一把钥匙改掉：这次改动若让「能进后台管理」的账号归零，之后就没人
    # 能进后台把角色改回来了 —— 现场只能去手改 users.json 才能救。
    # 判据与 require_admin 一致（都要 status == 'active'），封禁中的账号本来就不算数。
    if can_open(old, 'console') and not can_open(role, 'console'):
        left = [n for n, u in users.items()
                if n != username and u.get('status', 'active') == 'active'
                and can_open(u.get('role'), 'console')]
        if not left:
            return False, f"「{username}」是最后一个能进后台管理的账号，不能再降级"
    users[username]['role'] = role
    _save(users)
    return True, f"已把「{username}」的角色改为{role_label(role)}"


@_locked
def cleanup_inactive(days: int = 40) -> Tuple[int, list]:
    """删除 N 天未登录的普通用户。返回 (删除数, 用户名列表)"""
    users = _load()
    today = datetime.now()
    to_delete = []
    for name, info in users.items():
        if name == 'admin':
            continue
        # 后台账号（开发人员/管理员/景区工作者）一律不清理：这一档的语义是
        # 「清理长期未登录的**普通游客**」。把景区工作者一起删掉，表现成
        # 「账号某天自己没了」，而且删的偏偏是后台账号，没人会往清理任务上想。
        if is_backstage(info.get('role')):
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


def add_user_by_admin(username: str, password: str, phone: str = '', email: str = '',
                      role: str = 'user') -> Tuple[bool, str]:
    """管理员新增用户（跳过注册长度检查，使用默认密码）

    ⚠️ `role` 是**追加在末尾**的，不是插在 phone 前面：老调用点按位置传
       `add_user_by_admin(name, pwd, phone, email)`，插在中间会让 phone 悄悄
       变成 role —— 本项目多传一个位置参数不报错，只是静默错位。
    """
    if role not in ROLES:
        return False, f"未知角色「{role}」"
    return register(username, password, role=role, phone=phone, email=email)
