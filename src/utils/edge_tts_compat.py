"""应用内兼容 edge-tts 7.2.8 的旧合成地址，不修改 site-packages。

依据上游 https://github.com/rany2/edge-tts/pull/491 (2026-10-12)。
上游版本已使用新地址时不覆盖；仍使用原音色、协议、鉴权与证书验证。
"""
from datetime import timezone
from email.utils import parsedate_to_datetime
import importlib
from threading import Lock
from urllib.parse import urlsplit

_lock = Lock()


def migrated_url(current, client_token):
    parsed = urlsplit(current)
    if (parsed.hostname == 'speech.platform.bing.com'
            and parsed.path == '/consumer/speech/synthesize/readaloud/edge/v1'):
        return ('wss://api.msedgeservices.com/tts/cognitiveservices/websocket/v1'
                '?Ocp-Apim-Subscription-Key=' + client_token)
    return current


def parse_server_date(value):
    try:
        date = parsedate_to_datetime(value)
        return date.replace(tzinfo=date.tzinfo or timezone.utc).timestamp()
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


def configure_edge_tts():
    import edge_tts
    from edge_tts import constants
    from edge_tts.drm import DRM
    communicate = importlib.import_module('edge_tts.communicate')
    with _lock:
        endpoint = migrated_url(communicate.WSS_URL, constants.TRUSTED_CLIENT_TOKEN)
        if endpoint != communicate.WSS_URL:
            communicate.WSS_URL = endpoint
            constants.WSS_URL = endpoint
            DRM.parse_rfc2616_date = staticmethod(parse_server_date)
    return edge_tts
