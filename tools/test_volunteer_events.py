"""活动通知、会话撤销和开发者模拟数据隔离。"""
import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from src.utils import user_auth as auth, data_store as store, scenic_sites
from src.utils import volunteer_service as service
from src.utils.volunteer_events import ActivityHub, activity_router


class ActivityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        for obj, key, value in ((auth, 'AUTH_FILE', str(Path(self.temp.name)/'users.json')),
                                 (store, 'DATA_DIR', self.temp.name)):
            mock = patch.object(obj, key, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.users = {}
        for i, role in enumerate(('volunteer', 'volunteer', 'staff', 'staff', 'developer', 'admin')):
            name = role + str(i)
            auth.register(name, 'test1234', role, str(19900000300+i), name+'@example.invalid')
            self.users[i] = auth.login(name, 'test1234')[2]
        self.hub = ActivityHub()
        mock = patch('src.utils.volunteer_events.HUB', self.hub)
        mock.start()
        self.addCleanup(mock.stop)

    async def test_writes_notify_staff_immediately_and_messages_only_reach_the_pair(self):
        subscriptions = []
        for user in list(self.users.values())[:4]:
            token = self.hub.issue(user)
            subscriptions.append((token, self.hub.subscribe(token)))
        a, b, staff, other_staff = [listener[1] for _, listener in subscriptions]
        position = dict(latitude=26, longitude=119, accuracy=10, timestamp=time.time()*1000,
                        account_id=self.users[0]['id'])
        service.check_in(self.users[0], position)
        await asyncio.sleep(0)
        self.assertEqual(staff.get_nowait()['kind'], 'check_in')
        self.assertEqual(other_staff.get_nowait()['kind'], 'check_in')
        self.assertEqual(a.get_nowait()['kind'], 'check_in')
        self.assertTrue(b.empty())
        service.send_message(self.users[0], self.users[2]['id'], '安排工作')
        await asyncio.sleep(0)
        self.assertEqual(staff.get_nowait()['kind'], 'message')
        self.assertEqual(a.get_nowait()['kind'], 'message')
        self.assertTrue(b.empty())
        self.assertTrue(other_staff.empty())
        service.check_out(self.users[0])
        await asyncio.sleep(0)
        self.assertEqual(staff.get_nowait()['kind'], 'check_out')
        for token, listener in subscriptions:
            self.hub.unsubscribe(token, listener)
            self.hub.revoke(token)
        self.assertEqual(self.hub.listeners, {})

    async def test_no_idle_notifications_failed_write_or_different_area_updates(self):
        token = self.hub.issue(self.users[2])
        listener = self.hub.subscribe(token)
        queue = listener[1]
        await asyncio.sleep(.02)
        self.assertTrue(queue.empty())
        with self.assertRaises(ValueError):
            service.check_in(self.users[0], {})
        await asyncio.sleep(0)
        self.assertTrue(queue.empty())
        with patch.object(scenic_sites, 'active_id', return_value='other_area'):
            self.hub.publish('check_in')
        await asyncio.sleep(0)
        # 会话因景区变化被撤销，不能接收另一个景区的业务变化。
        self.assertEqual(queue.get_nowait()['type'], 'revoked')
        self.hub.unsubscribe(token, listener)

    async def test_revocation_rechecks_role_and_rejects_developer_or_invalid_tokens(self):
        for user in (self.users[4], self.users[5]):
            with self.assertRaises(PermissionError):
                self.hub.issue(user)
        for token in ('bad-token', [], None):
            with self.assertRaises(PermissionError):
                self.hub.account(token)
        token = self.hub.issue(self.users[2])
        listener = self.hub.subscribe(token)
        auth.set_user_role(self.users[2]['username'], 'developer')
        self.hub.publish('check_in')
        await asyncio.sleep(0)
        self.assertEqual(listener[1].get_nowait()['type'], 'revoked')
        with self.assertRaises(PermissionError):
            self.hub.account(token)
        self.hub.unsubscribe(token, listener)

    async def test_websocket_transport_origin_auth_and_activity_without_server_port(self):
        app = FastAPI()
        app.include_router(activity_router(self.hub))
        token = self.hub.issue(self.users[2])
        with TestClient(app) as client:
            with client.websocket_connect('/guide-volunteer/events', headers={'origin':'http://testserver'}) as socket:
                socket.send_json({'token': token})
                self.assertEqual(socket.receive_json()['type'], 'ready')
                self.hub.publish('check_in')
                self.assertEqual(socket.receive_json(), {'type':'activity', 'kind':'check_in'})
            with self.assertRaises(WebSocketDisconnect) as error:
                with client.websocket_connect('/guide-volunteer/events', headers={'origin':'http://evil.test'}):
                    self.fail('cross origin accepted')
            self.assertEqual(error.exception.code, 4403)
            with client.websocket_connect('/guide-volunteer/events', headers={'origin':'http://testserver'}) as socket:
                socket.send_json({'token': 'invalid-token'})
                with self.assertRaises(WebSocketDisconnect) as error:
                    socket.receive_json()
                self.assertEqual(error.exception.code, 4401)
        self.assertFalse(self.hub.listeners)


class DeveloperSimulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.test_visitor_requirements import RequirementsTest
        cls.addClassCleanup(RequirementsTest.doClassCleanups)
        RequirementsTest.setUpClass()
        cls.demo = RequirementsTest.demo
        auth.register('sandbox_dev', 'test1234', 'developer', '19900000400', 'sandbox-dev@example.invalid')
        cls.developer = auth.login('sandbox_dev', 'test1234')[2]

    def test_developer_uses_browser_simulation_and_cannot_acquire_real_subscription(self):
        event = next(e for e in self.demo.fns.values() if e.fn and e.fn.__name__ == 'volunteer_live_access')
        before = {path.name: path.read_bytes() for path in Path(store.DATA_DIR).glob('*.json')}
        result = event.fn(self.developer, '')
        self.assertFalse(result[0]['visible'])
        self.assertTrue(result[1]['visible'])
        self.assertIn('data-sim-panel="staff"', result[1]['value'])
        self.assertIn('data-sim-panel="volunteer"', result[1]['value'])
        self.assertNotIn('data-sim-tab=', result[1]['value'])
        self.assertEqual(result[2:], ('', ''))
        after = {path.name: path.read_bytes() for path in Path(store.DATA_DIR).glob('*.json')}
        self.assertEqual(before, after)
        for action in (service.contacts, service.on_duty):
            with self.assertRaises(PermissionError):
                action(self.developer)


if __name__ == '__main__':
    unittest.main()
