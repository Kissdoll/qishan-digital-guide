"""Server-side WeChat identities and short-lived, explicitly approved QR logins."""
import hashlib
import json
import os
import secrets
import ssl
import threading
import time
import uuid
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import HTTPException
import certifi
from src.utils import user_auth as auth


class WeChatClient:
    def __init__(self):
        self.lock = threading.Lock()
        self.cached_token = None

    @staticmethod
    def settings():
        from src.utils.miniprogram_wechat_config import load_settings
        try:
            return load_settings()
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from None

    @staticmethod
    def config():
        settings = WeChatClient.settings()
        return settings['appid'], settings['secret']

    @staticmethod
    def fetch(path, query=None, body=None, image=False):
        url = 'https://api.weixin.qq.com/' + path
        if query:
            url += '?' + urlencode(query)
        request = Request(url, data=json.dumps(body).encode() if body is not None else None,
                          headers={'Content-Type': 'application/json'})
        try:
            context = ssl.create_default_context(cafile=certifi.where())
            with urlopen(request, timeout=12, context=context) as response:
                payload = response.read(2 * 1024 * 1024)
            if image and payload.startswith((b'\x89PNG\r\n\x1a\n', b'\xff\xd8')):
                return payload
            result = json.loads(payload)
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            raise HTTPException(502, '微信服务暂时不可用，请稍后重试。') from None
        if not isinstance(result, dict):
            raise HTTPException(502, '微信服务返回异常，请稍后重试。')
        if result.get('errcode') or image:
            code = result.get('errcode')
            if code in (40029, 40163):
                raise HTTPException(400, '微信登录凭证已失效，请重新点击微信登录。')
            safe_code = str(code) if isinstance(code, int) else 'unknown'
            raise HTTPException(502, '微信授权失败（错误码：'+safe_code+'），请检查微信配置与服务器 IP 白名单。')
        return result

    def identity(self, code):
        appid, secret = self.config()
        result = self.fetch('sns/jscode2session', dict(
            appid=appid, secret=secret, js_code=code, grant_type='authorization_code'))
        openid = result.get('openid')
        if not isinstance(openid, str) or not openid or not result.get('session_key'):
            raise HTTPException(502, '微信身份校验失败，请重新登录。')
        # No session_key, raw OpenID or AppSecret is sent to the client or stored in users.json.
        return hashlib.sha256((appid + ':' + openid).encode()).hexdigest()

    def qr_image(self, request_id):
        settings = self.settings()
        appid, secret, env = settings['appid'], settings['secret'], settings['env_version']
        with self.lock:
            if not self.cached_token or self.cached_token[:2] != (appid, secret) or self.cached_token[3] <= time.time():
                result = self.fetch('cgi-bin/token', dict(
                    grant_type='client_credential', appid=appid, secret=secret))
                token = result.get('access_token')
                if not token:
                    raise HTTPException(502, '无法生成微信登录码，请检查服务端微信配置。')
                self.cached_token = (appid, secret, token, time.time() + max(1, int(result.get('expires_in', 7200)) - 120))
            try:
                return self.fetch('wxa/getwxacodeunlimit', dict(access_token=self.cached_token[2]),
                    dict(scene='q=' + request_id, page='pages/login/index', env_version=env,
                         check_path=env == 'release', width=430), image=True)
            except HTTPException:
                self.cached_token = None
                raise


def account_for_identity(identity, identifier='', password=''):
    """Only verified server identities may create/bind ordinary visitor accounts."""
    with auth._auth_lock:
        bound_user = None
        if identifier or password:
            ok, message, bound_user = auth.login(identifier, password, device='mobile')
            if not ok:
                raise HTTPException(401, message)
        users = auth._load()
        matches = [name for name, record in users.items() if record.get('wechat_identity') == identity]
        if len(matches) > 1:
            raise HTTPException(409, '微信绑定信息冲突，请联系管理员。')
        if bound_user:
            name = bound_user['username']
            if matches and matches[0] != name:
                raise HTTPException(409, '当前微信已绑定其他账号，请使用已绑定账号登录。')
            if users[name].get('wechat_identity') not in (None, '', identity):
                raise HTTPException(409, '此账号已绑定其他微信，请联系管理员。')
        elif matches:
            name = matches[0]
        else:
            name = 'wx_' + secrets.token_hex(12)
            users[name] = dict(password=auth._hash(secrets.token_urlsafe(48)), phone='', email='',
                nickname='微信游客', role='user', id=uuid.uuid4().hex[:8],
                created_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'), status='active',
                password_login_disabled=True)
        record = users[name]
        if record.get('status', 'active') != 'active' or record.get('role') == 'developer':
            raise HTTPException(403, '此账号当前无法在小程序登录，请联系管理员。')
        record['wechat_identity'] = identity
        record['last_login'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        auth._save(users)
        return auth.current_account(dict(username=name, id=record['id'], client_device='mobile'))


class QRLogins:
    ttl = 180

    def __init__(self, service, client):
        self.service, self.client = service, client
        self.requests = {}
        self.lock = threading.RLock()

    def create(self, device):
        with self.lock:
            self.requests = {key: row for key, row in self.requests.items() if row['expires'] > time.time()}
            if len(self.requests) >= 500:
                raise HTTPException(503, '当前扫码请求较多，请稍后重试。')
        request_id, secret = secrets.token_urlsafe(18), secrets.token_urlsafe(32)
        image = self.client.qr_image(request_id)
        with self.lock:
            self.requests[request_id] = dict(secret=self.service.key(secret), image=image,
                expires=time.time()+self.ttl, state='pending', device=device)
        return dict(request_id=request_id, poll_token=secret, expires_in=self.ttl,
                    image_url='/mini-api/auth/qr/' + request_id + '/image')

    def get(self, request_id, secret=None):
        row = self.requests.get(request_id)
        if not row or (secret is not None and not secrets.compare_digest(row['secret'], self.service.key(secret))):
            raise HTTPException(404, '登录码不存在，请重新获取。')
        if row['expires'] <= time.time():
            self.requests.pop(request_id, None)
            raise HTTPException(410, '登录码已过期，请重新获取。')
        return row

    def preview(self, request_id):
        with self.lock:
            row = self.get(request_id)
            return dict(state=row['state'], device=row['device'], expires_in=max(0, int(row['expires']-time.time())))

    def approve(self, request_id, access, approved):
        with self.service.authorized(access) as (user, _):
            with self.lock:
                row = self.get(request_id)
                if row['state'] != 'pending':
                    raise HTTPException(409, '该登录码已处理，请勿重复确认。')
                row.update(state='approved' if approved else 'denied', approver=self.service.key(access),
                           user_id=user['id'])
        return dict(message='已确认登录。' if approved else '已取消本次登录。')

    def poll(self, request_id, secret):
        with self.lock:
            row = self.get(request_id, secret)
            if row['state'] == 'approved':
                # Recheck bans, password changes, logout, service-site changes and session expiry.
                with self.service.authorized_key(row['approver']) as (user, _):
                    out = self.service.issue_session(user)
                row['state'] = 'consumed'
                return dict(state='confirmed', **out)
            return dict(state=row['state'])

    def cancel(self, request_id, secret):
        with self.lock:
            self.get(request_id, secret)
            self.requests.pop(request_id, None)
        return dict(message='登录码已取消。')


def device_label(user_agent):
    for name, label in (('Windows', 'Windows 设备'), ('iPad', 'iPad'), ('iPhone', 'iPhone'),
                        ('Android', 'Android 设备'), ('Macintosh', 'Mac 设备')):
        if name in user_agent:
            return label
    return '另一台微信设备'
