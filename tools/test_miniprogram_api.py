"""Exercise native client endpoints without a listener, GPU, AI calls or real data."""
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from src.utils import data_store as store, user_auth as auth, scenic_sites as sites
from src.utils.miniprogram_api import MiniService, api_router, gcj02


class MiniProgramTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='mini-api-test-')
        self.addCleanup(self.temp.cleanup)
        for module, name, value in ((store, 'DATA_DIR', self.temp.name), (auth, 'AUTH_FILE', str(Path(self.temp.name)/'users.json')),
                                    (sites, 'FILE', Path(self.temp.name)/'scenic_sites.json')):
            p = patch.object(module, name, value); p.start(); self.addCleanup(p.stop)
        self.engine = Mock(default_model='test-qwen')
        self.engine.test.return_value = '根据已录入资料给出的景区介绍。'
        self.engine.test_vl.return_value = ('这是已录入景点的介绍。', 'test-vl')
        self.service = MiniService(lambda: self.engine)
        app = FastAPI(); app.include_router(api_router(self.service))
        self.client = TestClient(app)
        for i, (name, role) in enumerate((('visitor', 'user'), ('other', 'user'), ('developer', 'developer'))):
            auth.register(name, 'test1234', role=role, phone=str(13800870000+i), email=name+'@example.com')
        self.token = self.client.post('/mini-api/auth/login', json=dict(identifier='visitor', password='test1234')).json()['token']
        self.headers = {'Authorization': 'Bearer '+self.token}

    def get(self, path, **kwargs):
        return self.client.get('/mini-api'+path, headers=self.headers, **kwargs)

    def post(self, path, data):
        return self.client.post('/mini-api'+path, headers=self.headers, json=data)

    def test_bootstrap_uses_current_published_content_and_public_media_only(self):
        result = self.get('/bootstrap')
        self.assertEqual(result.status_code, 200)
        payload = result.json()
        self.assertEqual(payload['site']['id'], sites.active_id())
        self.assertTrue(payload['spots'])
        self.assertNotIn('knowledge', payload['site'])
        self.assertNotIn('password', result.text)
        self.assertEqual(self.get('/assets/scenic_map.key').status_code, 404)
        self.assertEqual(self.get('/assets/..%2Fdata%2Fusers.json').status_code, 404)

    def test_tokens_cannot_be_forged_and_logout_or_ban_revokes_access(self):
        self.assertEqual(self.client.get('/mini-api/me').status_code, 401)
        self.assertEqual(self.client.get('/mini-api/me', headers={'Authorization':'Bearer visitor'}).status_code, 401)
        self.assertEqual(self.get('/me').json()['username'], 'visitor')
        auth.ban_user('visitor')
        self.assertEqual(self.get('/me').status_code, 401)
        auth.unban_user('visitor')
        self.post('/auth/logout', {})
        self.assertEqual(self.get('/me').status_code, 401)
        denied = self.client.post('/mini-api/auth/login', json=dict(identifier='developer', password='test1234'))
        self.assertEqual(denied.status_code, 401)

    def test_registration_cannot_assign_admin_role(self):
        result = self.client.post('/mini-api/auth/register', json=dict(identifier='newuser', password='test1234',
            phone='13800870099', email='new@example.com', role='developer'))
        self.assertEqual(result.status_code, 200)
        self.assertEqual(auth.login('newuser', 'test1234', device='mobile')[2]['role'], 'user')

    def test_private_feedback_half_stars_and_owned_records(self):
        self.assertEqual(self.post('/feedback', dict(rating=4.5, comment='希望回复更清楚')).status_code, 200)
        for value in (None, True, 0, 4.2, 6):
            self.assertIn(self.post('/feedback', dict(rating=value, comment='不能保存')).status_code, (400, 422))
        store.save_feedback('', 1, '别人的私密建议', username='other')
        rows = self.get('/me/records', params={'kind':'feedback'}).json()
        self.assertEqual(rows['total'], 1)
        self.assertEqual(rows['items'][0]['rating'], 4.5)
        self.assertNotIn('别人的', str(rows))

    def test_chat_uses_server_context_and_writes_owned_logs(self):
        self.assertEqual(self.post('/chat', {'message':'介绍一下景区'}).status_code, 200)
        self.assertEqual(self.post('/chat', {'message':'还有哪些看点？'}).status_code, 200)
        messages = self.engine.test.call_args.args[0]
        self.assertEqual([m['role'] for m in messages], ['user','assistant','user'])
        self.assertIn('不虚构', self.engine.test.call_args.kwargs['system_prompt'])
        self.assertEqual(self.get('/me/records').json()['total'], 2)
        self.assertEqual(len(self.get('/chat').json()['items']), 4)
        self.assertEqual(self.client.delete('/mini-api/chat', headers=self.headers).status_code, 200)
        self.assertEqual(self.get('/chat').json()['items'], [])

    def test_images_are_validated_and_cannot_be_used_by_another_session(self):
        buf = io.BytesIO(); Image.new('RGB', (20, 20), 'white').save(buf, 'JPEG')
        response = self.client.post('/mini-api/uploads/image', headers=self.headers,
                                    files={'file':('picture.jpg', buf.getvalue(), 'image/jpeg')})
        self.assertEqual(response.status_code, 200, response.text)
        key = response.json()['upload_id']
        self.assertEqual(self.post('/chat', dict(message='看图', upload_id=key)).status_code, 200)
        self.engine.test_vl.assert_called_once()
        other = self.service.login('other', 'test1234', 'other-ip')['token']
        denied = self.client.post('/mini-api/chat', headers={'Authorization':'Bearer '+other}, json=dict(message='看图',upload_id=key))
        self.assertEqual(denied.status_code, 400)
        bad = self.client.post('/mini-api/uploads/image', headers=self.headers, files={'file':('bad.jpg',b'not-an-image','image/jpeg')})
        self.assertEqual(bad.status_code, 400)

    def test_comments_use_existing_moderation_and_mask_all_public_identity(self):
        with patch('src.utils.review_moderation.classify_comment', return_value='正常'):
            result = self.post('/reviews', dict(rating=4.5, comment='山门参观环境很好，建筑细节很漂亮。', spot=''))
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['status'], 'published')
        rows = self.get('/reviews').json()
        self.assertEqual(rows['average'], 4.5)
        self.assertNotIn('visitor', str(rows))
        self.assertNotIn('ip', rows['items'][0])
        key=rows['items'][0]['id']
        self.assertEqual(self.post('/reviews/'+key+'/interaction', dict(vote='up')).json()['up'], 1)

    def test_area_switch_invalidates_token_and_coords_are_not_double_converted(self):
        state = sites._read(); state['active_id'] = sites.CAMPUS_ID; sites._write(state)
        self.assertEqual(self.get('/me').status_code, 401)
        original = [26.03, 119.21]
        converted = gcj02(original)
        self.assertNotEqual(converted['longitude'], original[1])
        with patch.dict(os.environ, MINIPROGRAM_SOURCE_COORDS='gcj02'):
            self.assertEqual(gcj02(original), dict(latitude=26.03, longitude=119.21))
        self.assertEqual(gcj02([51, -1]), dict(latitude=51, longitude=-1))

    def test_password_change_and_nickname_update_stay_in_current_account(self):
        saved = self.client.put('/mini-api/me', headers=self.headers, json={'nickname':'游客新昵称'})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()['nickname'], '游客新昵称')
        changed = self.post('/auth/password', dict(old_password='test1234', new_password='new-test-1234'))
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(self.get('/me').status_code, 401)
        self.assertTrue(auth.login('other', 'test1234')[0])
        self.assertTrue(auth.login('visitor', 'new-test-1234')[0])

    def test_api_mount_is_opt_in_and_works_inside_existing_lifespan(self):
        from contextlib import asynccontextmanager
        from types import SimpleNamespace
        from src.utils.miniprogram_api import install_miniprogram_routes
        calls=[]
        @asynccontextmanager
        async def previous(app):
            calls.append('start')
            yield
            calls.append('stop')
        def launch(**kwargs):
            return FastAPI(**kwargs.get('app_kwargs', {}))
        blocks=SimpleNamespace(launch=launch)
        with patch.dict(os.environ, GUIDE_MINIPROGRAM_ENABLED='0', GUIDE_ANDROID_ENABLED='0'):
            install_miniprogram_routes(blocks, lambda:self.engine)
        self.assertIs(blocks.launch, launch)
        with patch.dict(os.environ, GUIDE_MINIPROGRAM_ENABLED='1', GUIDE_ANDROID_ENABLED='0'):
            install_miniprogram_routes(blocks, lambda:self.engine)
        with TestClient(blocks.launch(app_kwargs={'lifespan':previous})) as client:
            self.assertEqual(client.get('/mini-api/health').json()['status'], 'ok')
            invalid=client.post('/mini-api/feedback',headers=self.headers,json={'rating':None})
            self.assertEqual(invalid.status_code,401) # Independent registry, no forged reuse.
            self.assertEqual(client.post('/mini-api/mobile/auth/login').status_code, 404)
        self.assertEqual(calls,['start','stop'])

    def test_web_process_mounts_both_clients_and_shares_android_sessions(self):
        from types import SimpleNamespace
        from src.utils.miniprogram_api import install_miniprogram_routes

        def launch(**kwargs):
            app = FastAPI(**kwargs.get('app_kwargs', {}))
            app.add_api_route('/', lambda: {'web': True})
            return app

        blocks = SimpleNamespace(launch=launch)
        with patch.dict(os.environ, GUIDE_MINIPROGRAM_ENABLED='0', GUIDE_ANDROID_ENABLED='1'):
            install_miniprogram_routes(blocks, lambda: self.engine)

        with TestClient(blocks.launch()) as client:
            self.assertTrue(client.get('/').json()['web'])
            self.assertEqual(client.get('/mini-api/health').json()['status'], 'ok')
            android = client.post('/mini-api/mobile/auth/login', json={
                'identifier': 'visitor', 'password': 'test1234',
            })
            self.assertEqual(android.status_code, 200, android.text)
            headers = {'Authorization': 'Bearer ' + android.json()['token']}
            self.assertEqual(client.get('/mini-api/me', headers=headers).json()['username'], 'visitor')


if __name__ == '__main__':
    unittest.main()
