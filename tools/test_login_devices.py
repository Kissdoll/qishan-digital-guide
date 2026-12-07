"""设备登录限制及手机会话的后台权限；使用临时账号库，不监听端口。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.utils import user_auth as auth, scenic_admin


class LoginDeviceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        mock = patch.object(auth, 'AUTH_FILE', str(Path(temporary.name) / 'users.json'))
        mock.start()
        self.addCleanup(mock.stop)
        for index, role in enumerate(('developer', 'admin', 'staff', 'volunteer', 'user')):
            ok, message = auth.register(role, 'test1234', role, f'1990000010{index}', role + '@example.invalid')
            self.assertTrue(ok, message)

    def test_developer_mobile_rejected_before_login_timestamp_changes(self):
        for identifier in ('developer', '19900000100', 'developer@example.invalid'):
            ok, message, user = auth.login(identifier, 'test1234', 'mobile')
            self.assertFalse(ok)
            self.assertIsNone(user)
            self.assertIn('仅支持电脑端登录', message)
        self.assertEqual(auth._load()['developer']['last_login'], '')
        ok, _, user = auth.login('developer', 'test1234', 'desktop')
        self.assertTrue(ok)
        self.assertEqual(auth.require_section(user, 'console')['role'], 'developer')

    def test_mobile_request_header_overrides_empty_or_desktop_signal(self):
        for device in ('', 'desktop'):
            for agent in ('Mozilla/5.0 (iPhone; CPU iPhone OS 18) Mobile',
                          'Mozilla/5.0 (Linux; Android 15)', 'Mozilla/5.0 (iPad)'):
                self.assertFalse(auth.login('developer', 'test1234', device, agent)[0])
        self.assertTrue(auth.login('developer', 'test1234', '', 'Mozilla/5.0 (Windows NT 10.0)')[0])

    def test_phone_roles_can_login_but_cannot_read_or_write_backstage(self):
        for role in ('admin', 'staff', 'volunteer', 'user'):
            ok, _, user = auth.login(role, 'test1234', 'mobile')
            self.assertTrue(ok)
            self.assertEqual(auth.current_account(user)['client_device'], 'mobile')
            for section in ('ops', 'console'):
                with self.assertRaises(PermissionError):
                    auth.require_section(user, section)
            with self.assertRaises(PermissionError):
                scenic_admin.require_admin(user)
        for role, section in (('admin', 'console'), ('staff', 'ops')):
            user = auth.login(role, 'test1234', 'desktop')[2]
            self.assertEqual(auth.require_section(user, section)['role'], role)

    def test_phone_session_cannot_gain_developer_access_after_role_change(self):
        user = auth.login('staff', 'test1234', 'mobile')[2]
        auth.set_user_role('staff', 'developer')
        with self.assertRaises(PermissionError):
            auth.current_account(user)

    def test_volunteer_section_role_matrix(self):
        for role in ('developer', 'staff', 'volunteer', 'admin', 'user'):
            user = auth.login(role, 'test1234')[2]
            if role in ('developer', 'staff', 'volunteer'):
                self.assertEqual(auth.require_section(user, 'volunteer')['role'], role)
            else:
                with self.assertRaises(PermissionError):
                    auth.require_section(user, 'volunteer')


if __name__ == '__main__':
    unittest.main()
