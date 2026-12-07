"""验证私有工作反馈、公开评论隔离、个人信息归属及数据迁移；不调用模型或在线语音。"""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
exec((ROOT / 'app_sadtalker.py').read_text(encoding='utf-8').split('# 2. 修复 torchvision')[0])
from src.utils import user_auth as auth, data_store as store, user_profile
from src.utils import work_feedback as work
from src.utils.personal_home import home_html
from src.utils.personal_home import mask_contact, feedback_records
from src.utils.public_reviews import publish_review
from tools.setup_user_features import upgrade


class UserFeatureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='user-features-test-')
        self.addCleanup(self.temp.cleanup)
        for module, name, value in [(auth, 'AUTH_FILE', str(Path(self.temp.name) / 'users.json')),
                                    (store, 'DATA_DIR', self.temp.name),
                                    (user_profile, 'DATA_DIR', self.temp.name)]:
            p = patch.object(module, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.users = {}
        for i, (name, role) in enumerate([('visitor', 'user'), ('worker', 'staff'),
                                         ('other_worker', 'staff'), ('manager', 'admin'), ('builder', 'developer')]):
            self.assertTrue(auth.register(name, 'test1234', role=role,
                                          phone=str(13800001000 + i), email=name + '@example.com')[0])
            self.users[name] = auth.login(name, 'test1234')[2]

    def ticket(self):
        return work.create_ticket(self.users['worker'], '地图定位建议', '功能建议', '希望定位按钮更容易找到。')

    def test_four_roles_have_correct_work_access(self):
        self.assertFalse(auth.can_open('user', 'work'))
        for role in ('staff', 'admin', 'developer'):
            self.assertTrue(auth.can_open(role, 'work'))
        with self.assertRaises(PermissionError):
            work.list_tickets(self.users['visitor'])
        for role in ('visitor', 'builder'):
            with self.assertRaises(PermissionError):
                work.create_ticket(self.users[role], '标题', '功能建议', '描述')

    def test_sender_and_developer_share_one_persistent_record(self):
        ticket_id = self.ticket()
        self.assertEqual(work.get_ticket(self.users['worker'], ticket_id), work.get_ticket(self.users['builder'], ticket_id))
        self.assertEqual(len(work.list_tickets(self.users['builder'])), 1)
        self.assertEqual(work.list_tickets(self.users['other_worker']), [])
        self.assertEqual(work.list_tickets(self.users['manager']), [])
        persisted = store._load_json('work_feedback.json')
        self.assertEqual(len(persisted), 1)
        self.assertEqual(persisted[0]['status'], '未接收')

    def test_status_transitions_are_developer_only_and_visible_to_sender(self):
        ticket_id = self.ticket()
        for person in ('worker', 'other_worker', 'manager', 'visitor'):
            with self.assertRaises(PermissionError):
                work.change_status(self.users[person], ticket_id, '处理中')
        with self.assertRaises(ValueError):
            work.change_status(self.users['builder'], ticket_id, '已处理')
        for status in ('处理中', '已处理'):
            work.change_status(self.users['builder'], ticket_id, status)
            self.assertEqual(work.get_ticket(self.users['worker'], ticket_id)['status'], status)
        history = work.get_ticket(self.users['worker'], ticket_id)['status_history']
        self.assertEqual([e['status'] for e in history], ['未接收', '处理中', '已处理'])
        self.assertEqual(len(work.list_tickets(self.users['builder'], '已处理')), 1)
        self.assertEqual(work.list_tickets(self.users['worker'], '未接收'), [])

    def test_bidirectional_messages_and_first_developer_reply_receives_ticket(self):
        ticket_id = self.ticket()
        work.send_message(self.users['worker'], ticket_id, '补充：手机上更明显。')
        self.assertEqual(work.get_ticket(self.users['worker'], ticket_id)['status'], '未接收')
        work.send_message(self.users['builder'], ticket_id, '已收到，我会检查手机布局。')
        row = work.get_ticket(self.users['worker'], ticket_id)
        self.assertEqual(row['status'], '处理中')
        self.assertEqual([m['role'] for m in row['messages']], ['staff', 'developer'])
        self.assertEqual(row['accepted_by'], 'builder')
        self.assertEqual(row, work.get_ticket(self.users['builder'], ticket_id))

    def test_other_sender_cannot_read_or_reply_by_guessing_record_id(self):
        ticket_id = self.ticket()
        for method, args in [(work.get_ticket, ()), (work.send_message, ('伪造回复',))]:
            with self.assertRaises(PermissionError):
                method(self.users['other_worker'], ticket_id, *args)
        self.assertEqual(work.get_ticket(self.users['worker'], ticket_id)['messages'], [])

    def test_admin_can_submit_their_own_feedback(self):
        ticket_id = work.create_ticket(self.users['manager'], '后台建议', '使用体验', '希望改善筛选。')
        self.assertEqual(work.get_ticket(self.users['builder'], ticket_id)['sender_role'], 'admin')
        self.assertEqual(len(work.list_tickets(self.users['manager'])), 1)

    def test_direct_contacts_reply_and_recipient_processing(self):
        for sender, receiver in [('builder', 'worker'), ('builder', 'manager'), ('manager', 'worker')]:
            a, b = self.users[sender], self.users[receiver]
            ticket = work.create_ticket(a, '直接沟通', '其他', '请协助核对。', b['id'])
            self.assertEqual(work.get_ticket(b, ticket)['sender_id'], a['id'])
            with self.assertRaises(PermissionError):
                work.change_status(a, ticket, '处理中')
            work.send_message(b, ticket, '已收到。')
            work.send_message(a, ticket, '谢谢。')
            work.change_status(b, ticket, '已处理')
            self.assertEqual(work.get_ticket(a, ticket)['status'], '已处理')
            self.assertEqual(len(work.get_ticket(a, ticket)['messages']), 2)
            with self.assertRaises(PermissionError):
                work.get_ticket(self.users['other_worker'], ticket)

    def test_contact_validation_and_replaced_recipient(self):
        sender = self.users['worker']
        for target in [sender['id'], self.users['visitor']['id'], 'missing']:
            with self.assertRaises(ValueError):
                work.create_ticket(sender, '标题', '其他', '描述', target)
        ticket = work.create_ticket(sender, '标题', '其他', '描述', self.users['manager']['id'])
        data = auth._load()
        data['manager']['id'] = 'replacement'
        auth._save(data)
        replacement = dict(self.users['manager'], id='replacement')
        with self.assertRaises(PermissionError):
            work.get_ticket(replacement, ticket)

    def test_seed_work_feedback_is_idempotent(self):
        from tools.seed_work_feedback import seed
        self.assertEqual(seed(self.temp.name), 9)
        self.assertEqual(seed(self.temp.name), 0)
        rows = work.list_tickets(self.users['builder'])
        self.assertEqual({r['status'] for r in rows}, set(work.STATUSES))
        self.assertTrue(any(r['messages'] for r in rows))

    def test_work_query_combines_fields_and_uses_created_date(self):
        rows = [dict(id='a', status='处理中', category='功能建议', sender_username='worker', created_at='2026-10-01 00:00:00', updated_at='2026-10-14 12:00:00'),
                dict(id='b', status='处理中', category='使用体验', sender_username='worker', created_at='2026-10-02 23:59:59'),
                dict(id='c', status='未接收', category='功能建议', sender_username='manager', created_at='2026-10-02 12:00:00')]
        result = work.filter_tickets(rows, '处理中', '功能建议', '自定义时间', 'worker', '2026-10-01', '2026-10-01')
        self.assertEqual([r['id'] for r in result], ['a'])
        self.assertEqual([r['id'] for r in work.filter_tickets(rows, period='自定义时间', start='2026-10-01', end='2026-10-02')], ['a', 'b', 'c'])
        self.assertEqual(work.filter_tickets(rows, sender='nobody'), [])
        for start, end in [('', ''), ('2026-10-03', '2026-10-01'), ('2026-02-30', '2026-03-01')]:
            with self.assertRaises(ValueError):
                work.filter_tickets(rows, period='自定义时间', start=start, end=end)

    def test_work_detail_includes_full_metadata_and_conversation(self):
        ticket = work.create_ticket(self.users['worker'], '标题', '其他', '完整反馈\n第二段内容', self.users['builder']['id'])
        work.send_message(self.users['builder'], ticket, '完整回复')
        rendered = work.detail_html(work.get_ticket(self.users['worker'], ticket))
        for text in ['反馈编号', '反馈类型', '发送者', '接收者', '提交时间', '更新时间', '处理人', '反馈内容', '完整反馈', '第二段内容', '完整回复']:
            self.assertIn(text, rendered)

    def test_role_is_revalidated_against_current_account(self):
        ticket_id = self.ticket()
        forged = dict(self.users['worker'], role='developer')
        with self.assertRaises(PermissionError):
            work.change_status(forged, ticket_id, '处理中')
        data = auth._load()
        data['builder']['role'] = 'user'
        auth._save(data)
        with self.assertRaises(PermissionError):
            work.get_ticket(self.users['builder'], ticket_id)

    def test_banned_or_replaced_account_cannot_continue_using_private_data(self):
        ticket_id = self.ticket()
        data = auth._load()
        data['worker']['id'] = 'replacement'
        auth._save(data)
        with self.assertRaises(PermissionError):
            work.get_ticket(self.users['worker'], ticket_id)
        auth.ban_user('builder')
        with self.assertRaises(PermissionError):
            work.list_tickets(self.users['builder'])

    def test_html_in_feedback_and_messages_is_escaped(self):
        ticket_id = work.create_ticket(self.users['worker'], '<script>alert(1)</script>', '其他', '<img onerror=bad>')
        work.send_message(self.users['builder'], ticket_id, '<b>回复</b>')
        rendered = work.detail_html(work.get_ticket(self.users['worker'], ticket_id))
        self.assertNotIn('<script>', rendered)
        self.assertNotIn('<img ', rendered)
        self.assertIn('&lt;b&gt;回复&lt;/b&gt;', rendered)

    def test_invalid_content_does_not_create_partial_records(self):
        for title, category, content in [('', '功能建议', '内容'), ('标题', '未知类型', '内容'),
                                          ('标题', '功能建议', 'x' * 2001)]:
            with self.assertRaises(ValueError):
                work.create_ticket(self.users['worker'], title, category, content)
        self.assertEqual(store._load_json('work_feedback.json'), [])

    def test_corrupt_work_file_is_not_silently_overwritten(self):
        file = Path(self.temp.name) / 'work_feedback.json'
        file.write_text('invalid json', encoding='utf-8')
        with self.assertRaises(RuntimeError):
            self.ticket()
        self.assertEqual(file.read_text(), 'invalid json')

    def test_reviews_and_private_usage_suggestions_never_mix(self):
        scenic = store.save_feedback('', 5, '景区评价', username='visitor', public=True)
        spot = store.save_feedback('', 4, '景点体验', username='visitor', public=True, spot='天王殿')
        private = store.save_feedback('chat', 1, '私密产品意见', username='visitor', spot='天王殿')
        legacy = dict(id='legacy-public-product', public=True, rating=1, comment='旧产品演示反馈', spot='天王殿')
        store._append_json('feedback.json', legacy)
        self.assertEqual([r['id'] for r in store.get_public_feedback()], [scenic])
        self.assertEqual([r['id'] for r in store.get_public_feedback('天王殿')], [spot])
        self.assertEqual(store.get_spot_feedback_summary('天王殿')['avg'], 4.0)
        for fid in (private, legacy['id']):
            self.assertIsNone(store.get_feedback_detail(fid))
            with self.assertRaises(ValueError):
                store.vote_feedback(fid, 'visitor', 'up')
            with self.assertRaises(ValueError):
                store.reply_feedback(fid, 'visitor', '尝试回复')

    def test_comment_publication_votes_and_replies_stay_in_comment_store(self):
        with patch('src.utils.review_moderation.classify_comment', return_value='正常'):
            self.assertIn('评论已发布', publish_review(self.users['visitor'], 4, '参观环境很好。')[0])
        row = store.get_public_feedback()[0]
        store.vote_feedback(row['id'], 'visitor', 'up')
        self.assertEqual(store.get_feedback_detail(row['id'])['votes']['visitor'], 'up')
        store.vote_feedback(row['id'], 'visitor', 'up')
        self.assertEqual(store.get_feedback_detail(row['id'])['votes'], {})
        store.reply_feedback(row['id'], 'worker', '谢谢分享。')
        self.assertEqual(len(store.get_feedback_detail(row['id'])['replies']), 1)
        self.assertEqual(store._load_json('feedback.json'), [])

    def test_personal_home_contains_only_current_account_data(self):
        store.save_feedback('', 5, '我的评论', username='visitor', public=True)
        store.save_feedback('', 2, '他人的评论不应出现在我的主页', username='worker', public=True)
        store.save_feedback('', 1, '私密产品建议', username='visitor')
        for name, user in self.users.items():
            rendered = home_html(user)
            self.assertIn(mask_contact(name + '@example.com'), rendered)
            self.assertNotIn(name + '@example.com', rendered)
            self.assertIn(auth.role_label(user['role']), rendered)
            self.assertNotIn(auth._hash('test1234'), rendered)
        rendered = home_html(self.users['visitor'])
        # 个人主页已改版（personal_dashboard.dashboard_html）：计数分成「标题」「数字」两个
        # 元素，不再是「我的反馈 2 条」这一整串。这里断言的仍然是同一个事实。
        self.assertIn('<div class="k">我的反馈</div><div class="v">2<i>条</i></div>', rendered)
        self.assertEqual({r['comment'] for r in feedback_records(self.users['visitor'])}, {'我的评论', '私密产品建议'})
        self.assertNotIn('他人的评论不应出现在我的主页', rendered)
        self.assertNotIn('私密产品建议', rendered)
        with self.assertRaises(PermissionError):
            home_html({'username': 'worker', 'id': self.users['visitor']['id']})

    def test_greeting_only_is_omitted_but_meaningful_question_and_images_survive(self):
        for text in ('你好', ' 你好！ ', '你 好。'):
            self.assertEqual(store.log_chat(text, '答', username='visitor'), '')
        self.assertTrue(store.log_chat('你好，请介绍天王殿。', '介绍', username='visitor'))
        self.assertTrue(store.log_chat('你好', '图片介绍', username='visitor', images=['image.jpg']))
        self.assertEqual(len(store._load_json('chat_logs.json')), 2)
        user_profile.record_question('visitor', '你好！')
        self.assertEqual(user_profile.get_profile('visitor')['question_count'], 0)

    def test_data_migration_is_backed_up_and_idempotent(self):
        hello = dict(id='hello-old', user_message='你好！', username='visitor', images=[])
        normal = dict(id='normal', user_message='你好，请介绍天王殿。', username='visitor', images=[])
        store._save_json('chat_logs.json', [hello, normal])
        store._save_json('feedback.json', [dict(id='product', public=True, is_demo=True, chat_log_id='hello-old', rating=1, comment='产品意见'),
                                            dict(id='real-review', public=True, chat_log_id='', rating=5, comment='真实景区评价', username='visitor')])
        store._save_json('user_profiles.json', {'visitor': dict(question_count=2, recent_questions=['你好', normal['user_message']])})
        spots = [dict(name='天王殿')]
        first = upgrade(self.temp.name, spots)
        self.assertEqual(first['deleted_greetings'], 1)
        self.assertEqual(first['migrated_reviews'], 1)
        self.assertEqual(first['added_demo_reviews'], 18)
        self.assertTrue((Path(first['backup']) / 'chat_logs.json').exists())
        self.assertEqual(store._load_json('user_profiles.json')['visitor']['question_count'], 1)
        row = next(r for r in store._load_json('visitor_reviews.json') if r['id'].startswith('demo-review'))
        store.vote_feedback(row['id'], 'visitor', 'up')
        second = upgrade(self.temp.name, spots)
        self.assertEqual(second['added_demo_reviews'], 0)
        self.assertEqual(second['deleted_greetings'], 0)
        self.assertEqual(store.get_feedback_detail(row['id'])['votes']['visitor'], 'up')
        self.assertFalse(store._load_json('feedback.json')[0]['public'])
        self.assertEqual([r['id'] for r in store._load_json('chat_logs.json')], ['normal'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
