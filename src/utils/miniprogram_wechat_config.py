"""Local WeChat server credentials, protected by the current Windows user's DPAPI."""
import base64
import ctypes
import json
import os
import re
import tempfile
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILE = ROOT / 'data' / 'wechat-server.json'
ENVIRONMENTS = ('develop', 'trial', 'release')


def _crypt(payload, encrypt):
    if os.name != 'nt':
        raise ValueError('本机加密配置仅支持 Windows；其他服务器请使用微信环境变量。')

    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]

    buffer = ctypes.create_string_buffer(payload)
    source = Blob(len(payload), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    result = Blob()
    crypt32, kernel32 = ctypes.WinDLL('crypt32', use_last_error=True), ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    function = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob),
                         ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ValueError('微信本机加密配置无法读取或保存，请在运行后端的 Windows 账号下重新配置。')
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel32.LocalFree(ctypes.cast(result.data, ctypes.c_void_p))


def save_settings(appid, secret, env_version='develop'):
    appid, secret = appid.strip(), secret.strip()
    if not re.fullmatch(r'wx[0-9a-fA-F]{16}', appid):
        raise ValueError('请填写有效的小程序 AppID。')
    if not re.fullmatch(r'[0-9a-fA-F]{32}', secret):
        raise ValueError('AppSecret 格式不正确，请从对应小程序后台完整复制。')
    if env_version not in ENVIRONMENTS:
        raise ValueError('小程序版本须为 develop、trial 或 release。')
    encrypted = _crypt(secret.encode('utf-8'), True)
    record = dict(version=1, appid=appid, env_version=env_version,
                  protection='windows-dpapi-current-user', secret_dpapi=base64.b64encode(encrypted).decode('ascii'))
    target = Path(FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=target.parent,
                                         prefix='wechat-config-', suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(record, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, target)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def load_settings():
    appid = os.getenv('WECHAT_MINIPROGRAM_APPID', '').strip()
    secret = os.getenv('WECHAT_MINIPROGRAM_SECRET', '').strip()
    environment = os.getenv('WECHAT_MINIPROGRAM_ENV_VERSION', '').strip()
    if appid or secret:
        if not appid or not secret:
            raise ValueError('微信环境变量不完整，请同时配置 AppID 和 AppSecret。')
        result = dict(appid=appid, secret=secret, env_version=environment or 'release')
    else:
        target = Path(FILE)
        if not target.exists():
            raise ValueError('微信登录尚未配置，请暂用账号密码登录。')
        try:
            record = json.loads(target.read_text(encoding='utf-8'))
            if record.get('version') != 1 or record.get('protection') != 'windows-dpapi-current-user':
                raise ValueError('unsupported protection')
            decrypted = _crypt(base64.b64decode(record['secret_dpapi'], validate=True), False).decode('utf-8')
            if not re.fullmatch(r'wx[0-9a-fA-F]{16}', record['appid']) or not re.fullmatch(r'[0-9a-fA-F]{32}', decrypted):
                raise ValueError('invalid configuration')
            result = dict(appid=record['appid'], secret=decrypted, env_version=environment or record['env_version'])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise ValueError('微信本机加密配置无法读取，请运行“启动器/小程序/配置微信登录.bat”重新配置。') from None
    if result['env_version'] not in ENVIRONMENTS:
        raise ValueError('微信小程序版本配置有误，请使用 develop、trial 或 release。')
    return result
