"""后台记录维护与批量示例数据的持久化、权限和并发验证。"""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.utils import data_store as store, user_auth as auth, admin_records as admin
from tools.seed_admin_conversations import seed


class AdminRecordsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        for module, name, value in [(store, 'DATA_DIR', self.temp.name), (auth, 'AUTH_FILE', str(Path(self.temp.name) / 'users.json'))]:
            p = patch.object(module, name, value); p.start(); self.addCleanup(p.stop)
        self.users = {}
        for i, role in enumerate(('user', 'staff', 'admin', 'developer')):
            auth.register(role, 'test1234', role=role, phone=str(13800300000+i), email=role+'@example.com')
            self.users[role] = auth.login(role, 'test1234')[2]
        self.chat = store.log_chat('介绍山门', '完整回答', username='user', user_id=self.users['user']['id'])
        self.feedback = store.save_feedback(self.chat, 4, '希望语音更清楚', username='user')
        self.public = store.save_feedback('', 5, '公开游览评价', username='user', public=True)

    def test_admin_edits_complete_records_and_preserves_identity(self):
        original = admin.get_record(self.users['admin'], 'chat', self.chat)
        updated = admin.edit_record(self.users['admin'], 'chat', self.chat, admin.revision(original), user_message='新问题', assistant_reply='新回复', status='ok', error='')
        for key in ('id', 'timestamp', 'username', 'user_id', 'images'):
            self.assertEqual(updated[key], original[key])
        self.assertEqual(admin.get_record(self.users['developer'], 'chat', self.chat)['assistant_reply'], '新回复')
        suggestion = admin.get_record(self.users['admin'], 'feedback', self.feedback)
        admin.edit_record(self.users['admin'], 'feedback', self.feedback, admin.revision(suggestion), rating=2, comment='完整修改意见')
        self.assertEqual(admin.get_record(self.users['admin'], 'feedback', self.feedback)['comment'], '完整修改意见')
        self.assertEqual(store.get_feedback_detail(self.public)['comment'], '公开游览评价')

    def test_deleted_record_is_removed_and_original_backed_up(self):
        original = admin.get_record(self.users['admin'], 'chat', self.chat)
        admin.delete_record(self.users['admin'], 'chat', self.chat, admin.revision(original))
        self.assertEqual(store.get_chat_logs(days=0), [])
        saved = json.loads(next((Path(self.temp.name)/'backups/admin-records').glob('*.json')).read_text(encoding='utf-8'))
        self.assertEqual(saved['record'], original)
        self.assertEqual(saved['action'], 'delete')
        self.assertEqual(len(store.get_feedback(days=0)), 1)
        suggestion = admin.get_record(self.users['admin'], 'feedback', self.feedback)
        admin.delete_record(self.users['admin'], 'feedback', self.feedback, admin.revision(suggestion))
        self.assertEqual(store.get_feedback(days=0), [])
        self.assertIsNotNone(store.get_feedback_detail(self.public))

    def test_read_write_require_current_console_role(self):
        for who in ('user', 'staff'):
            with self.assertRaises(PermissionError): admin.get_record(self.users[who], 'chat', self.chat)
            with self.assertRaises(PermissionError): admin.delete_record(self.users[who], 'feedback', self.feedback, 'any')
        forged = dict(self.users['staff'], role='admin')
        with self.assertRaises(PermissionError): admin.get_record(forged, 'chat', self.chat)
        auth.ban_user('developer')
        with self.assertRaises(PermissionError): admin.get_record(self.users['developer'], 'chat', self.chat)

    def test_stale_edit_or_delete_does_not_override_new_data(self):
        original = admin.get_record(self.users['admin'], 'chat', self.chat)
        store.update_chat_log(self.chat, render_ms=700)
        with self.assertRaises(ValueError): admin.delete_record(self.users['admin'], 'chat', self.chat, admin.revision(original))
        with self.assertRaises(ValueError): admin.edit_record(self.users['admin'], 'chat', self.chat, admin.revision(original), user_message='覆盖', assistant_reply='覆盖', status='ok', error='')
        self.assertEqual(admin.get_record(self.users['admin'], 'chat', self.chat)['render_ms'], 700)

    def test_invalid_edits_and_corrupt_file_are_not_saved(self):
        original = admin.get_record(self.users['admin'], 'feedback', self.feedback)
        for rating in (0, 6, 1.2, None, True):
            with self.assertRaises(ValueError): admin.edit_record(self.users['admin'], 'feedback', self.feedback, admin.revision(original), rating=rating, comment='修改意见')
        self.assertEqual(admin.get_record(self.users['admin'], 'feedback', self.feedback), original)
        file = Path(self.temp.name)/'chat_logs.json'; file.write_text('bad json')
        with self.assertRaises(RuntimeError): admin.delete_record(self.users['admin'], 'chat', self.chat, 'any')
        self.assertEqual(file.read_text(), 'bad json')

    def test_seed_is_recent_idempotent_and_preserves_real_records(self):
        self.assertEqual(seed(self.temp.name, 100), 100)
        self.assertEqual(seed(self.temp.name, 100), 0)
        self.assertEqual(len(store.get_chat_logs(days=0, count=1000)), 101)
        self.assertGreater(store.count_chat_logs(days=7), 10)
        row = store.get_chat_logs(days=0, count=1000)[-1]
        synthetic = next(r for r in store.get_chat_logs(days=0, count=1000) if r.get('demo_batch'))
        admin.delete_record(self.users['admin'], 'chat', synthetic['id'], admin.revision(synthetic))
        self.assertEqual(seed(self.temp.name, 100), 0)
        self.assertEqual(admin.get_record(self.users['admin'], 'chat', self.chat)['user_message'], '介绍山门')


if __name__ == '__main__': unittest.main(verbosity=2)
