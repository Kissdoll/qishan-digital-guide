"""WeChat login and QR approvals: no listener, real credentials or network calls."""
import hashlib
import io
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.error import URLError

from PIL import Image
from tools import test_miniprogram_api as base
from src.utils import user_auth as auth
from src.utils.miniprogram_wechat import WeChatClient
from src.utils import miniprogram_wechat_config as config


class WeChatTests(unittest.TestCase):
    def setUp(self):
        base.MiniProgramTests.setUp(self)
        isolated = patch.object(config, 'FILE', config.Path(self.temp.name)/'wechat-server.json')
        isolated.start()
        self.addCleanup(isolated.stop)
    get = base.MiniProgramTests.get
    post = base.MiniProgramTests.post

    def wechat(self, **extra):
        return self.client.post('/mini-api/auth/wechat', json=dict(code='temporary-wechat-code', **extra))

    def create_qr(self):
        image = io.BytesIO()
        Image.new('RGB', (30, 30), 'white').save(image, 'PNG')
        with patch.object(self.service.wechat, 'qr_image', return_value=image.getvalue()):
            result = self.client.post('/mini-api/auth/qr/create')
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def poll(self, qr):
        return self.client.post('/mini-api/auth/qr/poll', json={
            'request_id': qr['request_id'], 'poll_token': qr['poll_token']})

    def approve(self, qr, approved=True):
        return self.post('/auth/qr/'+qr['request_id']+'/approve', dict(approved=approved))

    def test_unconfigured_login_and_qr_do_not_create_fake_accounts(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(self.wechat().status_code, 503)
            self.assertEqual(self.client.post('/mini-api/auth/qr/create').status_code, 503)
        self.assertEqual(len(auth._load()), 3)

    @unittest.skipUnless(os.name == 'nt', 'DPAPI is Windows-specific')
    def test_local_credentials_are_encrypted_and_loaded_without_environment(self):
        with patch.dict(os.environ, {}, clear=True):
            config.save_settings('wx0123456789abcdef', '0123456789abcdef0123456789abcdef', 'develop')
            payload = config.Path(config.FILE).read_text(encoding='utf-8')
            self.assertNotIn('0123456789abcdef0123456789abcdef', payload)
            loaded = config.load_settings()
            self.assertEqual(loaded['appid'], 'wx0123456789abcdef')
            self.assertEqual(loaded['secret'], '0123456789abcdef0123456789abcdef')
            self.assertEqual(loaded['env_version'], 'develop')
            with patch.dict(os.environ, {'WECHAT_MINIPROGRAM_ENV_VERSION': 'trial'}):
                self.assertEqual(config.load_settings()['env_version'], 'trial')

    def test_partial_environment_does_not_mix_with_local_credentials(self):
        with patch.dict(os.environ, {'WECHAT_MINIPROGRAM_APPID': 'wx0123456789abcdef'}, clear=True):
            with self.assertRaisesRegex(ValueError, '不完整'):
                config.load_settings()

    def test_corrupted_local_config_fails_closed_without_returning_its_content(self):
        config.Path(config.FILE).write_text('{"secret_dpapi":"not-valid-private-config"}', encoding='utf-8')
        with patch.dict(os.environ, {}, clear=True):
            result = self.wechat()
            self.assertEqual(result.status_code, 503)
            self.assertNotIn('not-valid-private-config', result.text)

    def test_server_verifies_identity_and_reuses_ordinary_account(self):
        with patch.object(self.service.wechat, 'identity', return_value='verified-identity') as verify:
            result = self.wechat(openid='forged-openid', role='developer', username='developer')
            verify.assert_called_once_with('temporary-wechat-code')
            self.assertEqual(result.status_code, 200, result.text)
            first = result.json()
            self.assertEqual(first['user']['role'], 'user')
            second = self.wechat().json()
            self.assertEqual(first['user'], second['user'])
            self.assertEqual(len(auth._load()), 4)
            me = self.client.get('/mini-api/me', headers={'Authorization': 'Bearer '+first['token']})
            self.assertEqual(me.json()['nickname'], '微信游客')
            self.assertFalse(me.json()['password_login_enabled'])
            self.assertNotIn('verified-identity', me.text)
            self.assertNotIn('password', first['user'])

    def test_binding_requires_password_and_preserves_existing_account(self):
        with patch.object(self.service.wechat, 'identity', return_value='verified-identity'):
            self.assertEqual(self.wechat(identifier='visitor', password='wrong').status_code, 401)
            result = self.wechat(identifier='visitor', password='test1234')
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()['user']['username'], 'visitor')
            self.assertEqual(self.wechat().json()['user']['username'], 'visitor')
            self.assertEqual(self.wechat(identifier='other', password='test1234').status_code, 409)
            self.assertEqual(self.wechat(identifier='developer', password='test1234').status_code, 401)
            auth.ban_user('visitor')
            self.assertEqual(self.wechat().status_code, 403)
        self.assertEqual(len(auth._load()), 3)

    def test_another_wechat_user_can_create_own_account_and_approve_qr_login(self):
        with patch.object(self.service.wechat, 'identity', side_effect=['owner-identity', 'roommate-identity']):
            owner = self.wechat().json()
            roommate = self.wechat().json()
        self.assertNotEqual(owner['user']['username'], roommate['user']['username'])
        qr = self.create_qr()
        response = self.client.post('/mini-api/auth/qr/'+qr['request_id']+'/approve',
            headers={'Authorization':'Bearer '+roommate['token']}, json=dict(approved=True))
        self.assertEqual(response.status_code, 200, response.text)
        session = self.poll(qr).json()
        self.assertEqual(session['state'], 'confirmed')
        self.assertEqual(session['user']['username'], roommate['user']['username'])
        self.assertNotEqual(session['user']['username'], owner['user']['username'])
        profile = self.client.get('/mini-api/me', headers={'Authorization':'Bearer '+session['token']})
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()['username'], roommate['user']['username'])
        self.assertEqual(profile.json()['role'], 'user')

    def test_first_password_setup_and_existing_password_validation(self):
        with patch.object(self.service.wechat, 'identity', return_value='verified-identity'):
            login = self.wechat().json()
        headers = {'Authorization': 'Bearer '+login['token']}
        result = self.client.post('/mini-api/auth/password', headers=headers, json=dict(new_password='new-password'))
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.client.get('/mini-api/me', headers=headers).status_code, 401)
        result = self.client.post('/mini-api/auth/login', json=dict(identifier=login['user']['username'], password='new-password'))
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.post('/auth/password', dict(new_password='cannot-bypass-old-password')).status_code, 400)

    def test_qr_requires_explicit_authenticated_approval_and_private_poll_token(self):
        qr = self.create_qr()
        self.assertEqual(qr['expires_in'], 180)
        image = self.client.get(qr['image_url'])
        self.assertEqual(image.headers['content-type'], 'image/png')
        self.assertEqual(image.headers['cache-control'], 'no-store')
        self.assertEqual(self.poll(qr).json(), dict(state='pending'))
        self.assertEqual(self.client.get('/mini-api/auth/qr/'+qr['request_id']+'/preview').status_code, 401)
        self.assertEqual(self.client.post('/mini-api/auth/qr/'+qr['request_id']+'/approve', json=dict(approved=True)).status_code, 401)
        self.assertEqual(self.poll(dict(qr, poll_token='x'*43)).status_code, 404)
        preview = self.get('/auth/qr/'+qr['request_id']+'/preview').json()
        self.assertNotIn('poll_token', preview)
        self.assertNotIn('token', preview)
        self.assertEqual(self.poll(qr).json()['state'], 'pending')
        self.assertEqual(self.approve(qr).status_code, 200)
        out = self.poll(qr).json()
        self.assertEqual(out['state'], 'confirmed')
        self.assertEqual(out['user']['username'], 'visitor')
        self.assertEqual(self.client.get('/mini-api/me', headers={'Authorization':'Bearer '+out['token']}).status_code, 200)
        self.assertEqual(self.poll(qr).json(), dict(state='consumed'))
        self.assertEqual(self.approve(qr).status_code, 409)

    def test_denial_expiry_and_cancellation_never_issue_tokens(self):
        qr = self.create_qr()
        self.assertEqual(self.approve(qr, False).status_code, 200)
        self.assertEqual(self.poll(qr).json(), dict(state='denied'))
        other = self.create_qr()
        self.service.qr_logins.requests[other['request_id']]['expires'] = time.time()-1
        self.assertEqual(self.poll(other).status_code, 410)
        self.assertEqual(self.approve(other).status_code, 404)
        cancel = self.create_qr()
        body = {key: cancel[key] for key in ('request_id', 'poll_token')}
        self.assertEqual(self.client.post('/mini-api/auth/qr/cancel', json=body).status_code, 200)
        self.assertEqual(self.poll(cancel).status_code, 404)

    def test_qr_rechecks_bans_password_changes_and_logout(self):
        for action in ('ban', 'password', 'logout'):
            with self.subTest(action=action):
                qr = self.create_qr()
                self.assertEqual(self.approve(qr).status_code, 200)
                if action == 'ban':
                    auth.ban_user('visitor')
                elif action == 'password':
                    auth.change_password('visitor', 'test1234', 'changed-password')
                else:
                    self.post('/auth/logout', {})
                self.assertIn(self.poll(qr).status_code, (401, 403))
                auth.unban_user('visitor')
                if action == 'password':
                    auth.change_password('visitor', 'changed-password', 'test1234')
                self.token = self.service.login('visitor', 'test1234', 'reset-'+action)['token']
                self.headers = {'Authorization':'Bearer '+self.token}

    def test_concurrent_poll_redeems_only_once(self):
        qr = self.create_qr()
        self.approve(qr)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.service.qr_logins.poll(qr['request_id'], qr['poll_token']), range(2)))
        self.assertEqual(sum('token' in result for result in results), 1)

    def test_upstream_failures_hide_secrets_and_identity_comes_from_server(self):
        with patch.dict(os.environ, dict(WECHAT_MINIPROGRAM_APPID='test-appid', WECHAT_MINIPROGRAM_SECRET='server-secret')):
            with patch('src.utils.miniprogram_wechat.urlopen', side_effect=URLError('server-secret')):
                result = self.wechat()
                self.assertEqual(result.status_code, 502)
                self.assertNotIn('server-secret', result.text)
            with patch.object(WeChatClient, 'fetch', return_value=dict(openid='server-openid', session_key='hidden-session-key')):
                value = WeChatClient().identity('code')
                self.assertEqual(value, hashlib.sha256(b'test-appid:server-openid').hexdigest())
            with patch.object(WeChatClient, 'fetch', return_value=dict(openid='server-openid')):
                self.assertEqual(self.wechat().status_code, 502)


if __name__ == '__main__':
    unittest.main()
