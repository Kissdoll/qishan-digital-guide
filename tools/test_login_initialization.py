"""Authentication remains usable during initialization bursts; no port is opened."""
import unittest

from fastapi.testclient import TestClient

from tools import test_visitor_requirements as requirements
from src.utils import user_auth as auth


class LoginInitializationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(requirements.RequirementsTest.doClassCleanups)
        requirements.RequirementsTest.setUpClass()
        cls.demo = requirements.RequirementsTest.demo
        cls.users = {}
        for index, role in enumerate(('developer', 'admin', 'staff', 'volunteer', 'user')):
            name = 'login_init_' + role
            auth.register(name, 'test1234', role, str(19900000510 + index), name + '@example.invalid')
            cls.users[role] = auth.login(name, 'test1234')[2]

    def event(self, name):
        return next(event for event in self.demo.fns.values() if event.fn and event.fn.__name__ == name)

    def test_initialization_queue_has_no_ten_event_cutoff(self):
        self.assertIsNone(self.demo._queue.max_size)
        # Gradio 4's browser client emits State.change notifications over SSE;
        # non-queued login/logout silently omit the dependent UI updates.
        self.assertTrue(self.event('_submit').queue)
        self.assertTrue(self.event('handle_logout').queue)
        for name in ('volunteer_tab_access', 'volunteer_live_access',
                     'review_live_access', 'access', '_personal_entry', '_reset_frontend_panels',
                     '_restore_saved_preferences'):
            events = [event for event in self.demo.fns.values() if event.fn and event.fn.__name__ == name]
            self.assertTrue(events, name)
            self.assertTrue(all(event.queue is False for event in events), name)

    def test_access_rechecks_current_role_for_every_section(self):
        volunteer = self.event('volunteer_tab_access')
        scenic = self.event('access')
        for role, user in self.users.items():
            self.assertEqual(volunteer.fn(user)['visible'], role in ('developer', 'staff', 'volunteer'))
            self.assertEqual(scenic.fn(user)['visible'], role == 'developer')
        forged = dict(self.users['user'], role='developer')
        self.assertFalse(scenic.fn(forged)['visible'])
        self.assertFalse(volunteer.fn(forged)['visible'])
        for event in (scenic, volunteer):
            self.assertFalse(event.fn(None)['visible'])

    def test_permission_refresh_bypasses_a_full_work_queue_and_logout_revokes_access(self):
        session = 'login-initialization-busy-regression'
        submit = self.event('_submit')
        volunteer = self.event('volunteer_tab_access')
        scenic = self.event('access')
        sandbox = self.event('volunteer_live_access')
        logout = self.event('handle_logout')
        original = self.demo._queue.max_size
        try:
            with TestClient(self.demo.app) as client:
                def call(event, data):
                    response = client.post('/run/' + event.api_name,
                                           json={'data': data, 'session_hash': session})
                    self.assertEqual(response.status_code, 200, response.text[:1000])
                    result = response.json()
                    self.assertNotIn('error', result)
                    return result['data']

                logged_in = call(submit, ['login_init_developer', 'test1234', 'desktop', 'login', '', '', ''])
                self.assertEqual(len(logged_in), len(submit.outputs))
                self.assertIn('产品开发者', logged_in[4])
                self.demo._queue.max_size = 0
                self.assertTrue(call(volunteer, [None])[0]['visible'])
                self.assertTrue(call(scenic, [None])[0]['visible'])
                simulated = call(sandbox, [None, None])
                self.assertFalse(simulated[0]['visible'])
                self.assertTrue(simulated[1]['visible'])
                self.assertIn('data-sim-panel="staff"', simulated[1]['value'])
                self.assertIn('data-sim-panel="volunteer"', simulated[1]['value'])
                self.demo._queue.max_size = original
                call(logout, [])
                self.demo._queue.max_size = 0
                self.assertFalse(call(volunteer, [None])[0]['visible'])
                self.assertFalse(call(scenic, [None])[0]['visible'])
        finally:
            self.demo._queue.max_size = original


if __name__ == '__main__':
    unittest.main()
