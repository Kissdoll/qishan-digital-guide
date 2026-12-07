"""Four-role API authorization, shared data, conflict detection and native mobile workflows."""
import io
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from PIL import Image
from src.utils import user_auth as auth, scenic_sites as sites, data_store as store
from tools.android_fixture import AndroidFixture


class AndroidTests(unittest.TestCase):
    def setUp(self):
        self.fixture = AndroidFixture().__enter__()
        self.addCleanup(self.fixture.__exit__, None, None, None)
        self.client = TestClient(self.fixture.app)
        self.addCleanup(self.client.close)
        self.tokens = {}
        for name in ('visitor', 'other', 'volunteer_test', 'staff_test', 'admin_test'):
            response = self.client.post('/mini-api/mobile/auth/login', json=dict(identifier=name, password='test1234'))
            self.assertEqual(response.status_code, 200, response.text)
            self.tokens[name] = response.json()['token']

    def call(self, method, path, user='visitor', body=None):
        return self.client.request(method, '/mini-api' + path, json=body,
                                   headers={'Authorization': 'Bearer ' + self.tokens[user]})

    def console(self, kind):
        result = self.call('GET', '/mobile/console/' + kind, 'admin_test')
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()['items']

    def mutate(self, kind, action, row=None, values=None):
        row = row or {}
        return self.call('POST', '/mobile/console/' + kind, 'admin_test',
                         dict(action=action, id=row.get('id', ''), revision=row.get('revision', ''), values=values or {}))

    def test_four_roles_and_existing_wechat_permissions_remain_enforced(self):
        expected = {'visitor': [], 'volunteer_test': ['volunteer'], 'staff_test': ['work', 'volunteer', 'ops'], 'admin_test': ['work', 'console']}
        for user, sections in expected.items():
            value = self.call('GET', '/mobile/capabilities', user).json()
            self.assertEqual({key for key, allowed in value['sections'].items() if allowed}, set(sections))
        for user in ('visitor', 'volunteer_test', 'staff_test'):
            self.assertEqual(self.call('GET', '/mobile/console/users', user).status_code, 403)
        self.assertEqual(self.call('GET', '/mobile/operations', 'admin_test').status_code, 403)
        self.assertEqual(self.call('GET', '/mobile/work', 'volunteer_test').status_code, 403)
        denied = self.client.post('/mini-api/mobile/auth/login', json=dict(identifier='developer_test', password='test1234'))
        self.assertEqual(denied.status_code, 401)
        original = self.client.post('/mini-api/auth/login', json=dict(identifier='admin_test', password='test1234')).json()['token']
        response = self.client.get('/mini-api/mobile/console/users', headers={'Authorization': 'Bearer ' + original})
        self.assertEqual(response.status_code, 403)

    def test_work_feedback_private_replies_and_status_transitions(self):
        contact = next(row for row in self.call('GET', '/mobile/work', 'staff_test').json()['contacts'] if row['label'].startswith('admin_test'))
        result = self.call('POST', '/mobile/work', 'staff_test', dict(values=dict(title='手机测试', category='功能建议', content='完善导览功能', recipient_id=contact['id'])))
        self.assertEqual(result.status_code, 200, result.text)
        key = result.json()['id']
        self.assertEqual(self.call('GET', '/mobile/work/' + key, 'visitor').status_code, 403)
        self.assertEqual(self.call('POST', '/mobile/work/' + key, 'staff_test', dict(action='status', values=dict(status='处理中'))).status_code, 403)
        for status in ('处理中', '已处理'):
            self.assertEqual(self.call('POST', '/mobile/work/' + key, 'admin_test', dict(action='status', values=dict(status=status))).status_code, 200)
        self.assertEqual(self.call('POST', '/mobile/work/' + key, 'staff_test', dict(action='message', values=dict(content='已核对修复'))).status_code, 200)
        self.assertEqual(len(self.call('GET', '/mobile/work/' + key, 'admin_test').json()['messages']), 1)

    def test_volunteer_location_dispatch_images_and_ownership(self):
        state = self.call('GET', '/mobile/volunteer', 'volunteer_test').json()
        location = dict(account_id=state['account_id'], latitude=26.03, longitude=119.21, accuracy=5, timestamp=time.time()*1000)
        self.assertEqual(self.call('POST', '/mobile/volunteer', 'volunteer_test', dict(action='in', values=location)).status_code, 200)
        self.assertEqual(len(self.call('GET', '/mobile/volunteer', 'staff_test').json()['duty']), 1)
        staff = state['contacts'][0]['id']
        buf = io.BytesIO(); Image.new('RGB', (20, 20)).save(buf, 'JPEG')
        upload = self.client.post('/mini-api/uploads/image', headers={'Authorization': 'Bearer ' + self.tokens['volunteer_test']}, files={'file': ('photo.jpg', buf.getvalue(), 'image/jpeg')}).json()['upload_id']
        sent = self.call('POST', '/mobile/dispatch/' + staff, 'volunteer_test', dict(content='山门需要协助', uploads=[upload]))
        self.assertEqual(sent.status_code, 200, sent.text)
        messages = self.call('GET', '/mobile/dispatch/' + state['account_id'], 'staff_test').json()['items']
        self.assertTrue(messages[0]['images'][0].startswith('data:image/jpeg;base64,'))
        self.assertEqual(self.call('GET', '/mobile/dispatch/' + staff, 'visitor').status_code, 403)
        self.assertEqual(self.call('POST', '/mobile/volunteer', 'volunteer_test', dict(action='out')).status_code, 200)
        self.assertFalse(self.call('GET', '/mobile/volunteer', 'staff_test').json()['duty'])

    def test_review_photo_is_private_until_approved(self):
        buf = io.BytesIO()
        Image.new('RGB', (28, 20), '#7557d5').save(buf, 'JPEG')
        uploaded = self.client.post('/mini-api/uploads/image',
            headers={'Authorization': 'Bearer ' + self.tokens['visitor']},
            files={'file': ('photo.jpg', buf.getvalue(), 'image/jpeg')})
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        body = dict(rating=4.5, comment='寺庙建筑层次很丰富，步道指示清楚，适合慢慢游览。', upload_id=uploaded.json()['upload_id'])
        misplaced = self.call('POST', '/reviews', user='other', body=body)
        self.assertEqual(misplaced.status_code, 400, misplaced.text)
        with patch('src.utils.review_moderation.classify_comment', return_value='正常'):
            published = self.call('POST', '/reviews', body=body)
        self.assertEqual(published.status_code, 200, published.text)
        self.assertEqual(published.json()['status'], 'pending')
        record = next(row for row in self.console('reviews') if row['summary'] == body['comment'])
        path = '/reviews/' + record['id'] + '/image'
        private = '/mobile/console/reviews/' + record['id'] + '/image'
        self.assertEqual(self.call('GET', path).status_code, 404)
        self.assertEqual(self.call('GET', private).status_code, 403)
        self.assertEqual(self.call('GET', private, 'admin_test').headers.get('content-type'), 'image/jpeg')
        approved = self.mutate('reviews', 'approve', record)
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertTrue(self.call('GET', '/reviews').json()['items'][0]['has_image'])
        self.assertEqual(self.client.get('/mini-api' + path).headers.get('content-type'), 'image/jpeg')
        fresh = next(row for row in self.console('reviews') if row['id'] == record['id'])
        self.assertEqual(self.mutate('reviews', 'delete', fresh).status_code, 200)
        self.assertEqual(self.client.get('/mini-api' + path).status_code, 404)

    def test_admin_accounts_revisions_and_live_revocation(self):
        visitor = next(row for row in self.console('users') if row['id'] == 'visitor')
        self.assertEqual(self.mutate('users', 'ban', visitor).status_code, 200)
        self.assertEqual(self.call('GET', '/me').status_code, 401)
        self.assertEqual(self.mutate('users', 'unban', visitor).status_code, 400)
        fresh = next(row for row in self.console('users') if row['id'] == 'visitor')
        self.assertEqual(self.mutate('users', 'unban', fresh).status_code, 200)
        self.assertEqual(self.mutate('users', 'create', values=dict(username='new_native', password='test1234', phone='13900000999', email='native@example.com', role='volunteer')).status_code, 200)
        created = next(row for row in self.console('users') if row['id'] == 'new_native')
        self.assertEqual(self.mutate('users', 'role', created, dict(role='staff')).status_code, 200)
        created = next(row for row in self.console('users') if row['id'] == 'new_native')
        self.assertEqual(self.mutate('users', 'delete', created).status_code, 200)

    def test_admin_spots_routes_reviews_and_private_records(self):
        spot = self.console('spots')[0]
        description = '这里是Android隔离测试保存的景点介绍，提供建筑与文化信息。'
        saved = self.mutate('spots', 'save', spot, dict(description=description))
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.mutate('spots', 'save', spot, dict(description=description)).status_code, 400)
        route = self.console('routes')[0]
        data = dict(route['record'], advice='请按照现场指引有序游览。')
        self.assertEqual(self.mutate('routes', 'save', route, data).status_code, 200)
        self.assertEqual(self.mutate('routes', 'delete', route).status_code, 400)
        created = self.mutate('reviews', 'save', values=dict(rating=4.5, comment='Android人工维护测试评价。', kind='景区评价', spot=''))
        self.assertEqual(created.status_code, 200, created.text)
        review = self.console('reviews')[0]
        self.assertEqual(self.mutate('reviews', 'delete', review).status_code, 200)
        self.call('POST', '/feedback', body=dict(rating=4.5, comment='改进移动体验'))
        record = self.console('feedback')[0]
        self.assertEqual(self.mutate('feedback', 'save', record, dict(rating=5, comment='已完善体验')).status_code, 200)
        self.assertEqual(self.mutate('feedback', 'delete', record).status_code, 400)
        self.assertEqual(self.mutate('feedback', 'delete', self.console('feedback')[0]).status_code, 200)

    def test_operations_analysis_voice_configuration_and_area_invalidation(self):
        for report in ('景点分时热度', '用户对话分析', '多维度游客画像', '用户画像', '反馈趋势分析'):
            response = self.call('GET', '/mobile/operations?report=' + report + '&username=visitor', 'staff_test')
            self.assertEqual(response.status_code, 200, response.text)
        response = self.call('POST', '/mobile/operations/analyze', 'staff_test', dict(action='start', values=dict(report='用户对话分析')))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.call('POST', '/mobile/operations/analyze', 'staff_test', dict(action='follow', values=dict(question='如何改善体验'))).status_code, 200)
        avatar = self.console('avatars')[0]
        config = avatar['record']
        ids = [key for key in config['voices'] if key.startswith('zh-CN-')]
        result = self.mutate('avatars', 'config', avatar, dict(gender=config['gender'], language='zh-CN', voices=ids, default=ids[0]))
        self.assertEqual(result.status_code, 200, result.text)
        state = sites._read(); state['active_id'] = sites.CAMPUS_ID; sites._write(state)
        self.assertEqual(self.call('GET', '/mobile/console/users', 'admin_test').status_code, 401)

    def test_photo_avatar_video_is_bound_to_authenticated_reply(self):
        preferences = self.call('GET', '/preferences').json()
        option = next(row for row in preferences['options'] if 'Live2D' not in row['avatar'])
        language = option['languages'][0]
        settings = dict(preferences['settings'], avatar=option['avatar'], language=language['value'], voice=language['voices'][0]['value'])
        self.assertEqual(self.call('PUT', '/preferences', body=settings).status_code, 200)
        self.assertEqual(self.call('POST', '/mobile/avatar/video', body=dict(content='任意外部文字')).status_code, 400)
        reply = self.call('POST', '/chat', body=dict(message='介绍山门')).json()['reply']
        result = self.call('POST', '/mobile/avatar/video', body=dict(content=reply))
        self.assertEqual(result.status_code, 200, result.text if result.status_code != 200 else '')
        self.assertIn(b'ftyp', result.content[:32])
        self.assertEqual(result.headers['content-type'], 'video/mp4')

    def test_profile_avatar_upload_reset_and_token_ownership(self):
        buf = io.BytesIO(); Image.new('RGB', (80, 80), 'purple').save(buf, 'JPEG')
        upload = self.client.post('/mini-api/uploads/image', headers={'Authorization': 'Bearer ' + self.tokens['visitor']},
                                  files={'file': ('avatar.jpg', buf.getvalue(), 'image/jpeg')}).json()['upload_id']
        body = dict(action='save', values=dict(upload=upload))
        self.assertEqual(self.call('POST', '/mobile/account/avatar', 'other', body).status_code, 400)
        self.assertEqual(self.call('POST', '/mobile/account/avatar', body=body).status_code, 200)
        self.assertTrue(self.call('GET', '/mobile/account/avatar').json()['image'].startswith('data:image/jpeg;base64,'))
        self.assertEqual(self.call('GET', '/mobile/account/avatar', 'other').json()['image'], '')
        self.assertEqual(self.call('POST', '/mobile/account/avatar', body=dict(action='reset')).status_code, 200)
        self.assertEqual(self.call('GET', '/mobile/account/avatar').json()['image'], '')

    def test_spot_batch_images_fail_before_metadata_commit(self):
        from src.utils import scenic_admin
        user = auth.login('admin_test', 'test1234', device='android')[2]
        before = sites.editable_site()['spots'][0]
        with patch.object(scenic_admin, '_store_image', side_effect=['spots/managed/first.jpg', OSError('disk unavailable')]):
            with self.assertRaises(OSError):
                scenic_admin.save_spot(user, before['name'], '这是一段合法的景点介绍，用于验证上传失败时资料完整性。', image_paths=['first.jpg', 'second.jpg'])
        self.assertEqual(sites.editable_site()['spots'][0], before)

    def test_route_plans_manual_gps_and_final_station(self):
        route = self.call('GET', '/bootstrap').json()['routes'][0]
        stations = [row['spot'] for row in route['stops']]
        payload = dict(route=route['id'], current=stations[0])
        plan = self.call('POST', '/mobile/route-plan', body=payload).json()
        self.assertEqual(plan['next'], stations[1])
        self.assertGreaterEqual(plan['metres'], 0)
        payload['current'] = stations[-1]
        self.assertEqual(self.call('POST', '/mobile/route-plan', body=payload).json()['status'], 'complete')
        payload.update(current='我的实时位置', location=dict(latitude=26.03, longitude=119.21, accuracy=20))
        self.assertIn(self.call('POST', '/mobile/route-plan', body=payload).json()['next'], stations)
        payload['location']['latitude'] = 900
        self.assertEqual(self.call('POST', '/mobile/route-plan', body=payload).status_code, 422)


if __name__ == '__main__':
    unittest.main()
