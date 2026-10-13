"""Check DashScope TLS with and without inherited proxies; never sends credentials."""
import concurrent.futures
import ssl
import urllib.request
import requests
import certifi
from requests.adapters import HTTPAdapter


class TLSAdapter(HTTPAdapter):
    def __init__(self, variant):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.load_verify_locations(certifi.where())
        if variant == 'tls12':
            self.context.maximum_version = ssl.TLSVersion.TLSv1_2
        elif variant == 'p256':
            self.context.set_ecdh_curve('prime256v1')
        super().__init__()

    def init_poolmanager(self, *args, **kwargs):
        kwargs['ssl_context'] = self.context
        return super().init_poolmanager(*args, **kwargs)


def probe(trust):
    with requests.Session() as session:
        session.trust_env = trust if isinstance(trust, bool) else True
        if isinstance(trust, str):
            session.mount('https://dashscope.aliyuncs.com/', TLSAdapter(trust))
        try:
            response = session.get(
                'https://dashscope.aliyuncs.com/api/v1/services/aigc/text-generation/generation',
                timeout=(8, 12))
            return {'system_proxy': trust, 'status': response.status_code}
        except requests.RequestException as exc:
            # Avoid printing proxy URLs or credentials embedded in exception messages.
            return {'system_proxy': trust, 'error': type(exc).__name__,
                    'tls_eof': 'EOF' in str(exc) or 'SSLZeroReturn' in str(exc)}


if __name__ == '__main__':
    print('TLS:', ssl.OPENSSL_VERSION)
    print('Proxy schemes:', list(urllib.request.getproxies()))
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        for result in pool.map(probe, [True, False, 'tls12', 'p256']):
            print(result)
