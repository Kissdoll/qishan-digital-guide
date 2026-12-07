"""个人中心真实能力与隐私隔离回归（仅临时数据）。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# Apply the app's existing Windows SSL compatibility patch before Gradio imports.
exec((ROOT / 'app_sadtalker.py').read_text(encoding='utf-8').split('# 2. 修复 torchvision')[0])
from src.utils import personal_home as home, user_auth as auth, data_store as store, chat_history, avatar_voices, work_feedback


class PersonalCenterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        for module, field, value in [(auth, 'AUTH_FILE', str(Path(self.temp.name) / 'users.json')),
                                     (store, 'DATA_DIR', self.temp.name),
                                     (avatar_voices, 'FILE', Path(self.temp.name) / 'voices.json')]:
            p = patch.object(module, field, value)
            p.start(); self.addCleanup(p.stop)
        self.users = {}
        for i, (name, role) in enumerate([('alice', 'user'), ('bob', 'user'), ('worker', 'staff'), ('manager', 'admin'), ('builder', 'developer')]):
            auth.register(name, 'test1234', role, str(13800002000 + i), name + '@example.com')
            self.users[name] = auth.login(name, 'test1234')[2]

    def test_contacts_masked_and_nickname_not_login_identity(self):
        user = self.users['alice']
        home.save_profile(user, '<b>游客昵称</b>')
        result = home.home_html(user)
        self.assertIn('&lt;b&gt;游客昵称&lt;/b&gt;', result)
        self.assertIn('138****2000', result)
        self.assertIn('a***@example.com', result)
        self.assertNotIn('13800002000', result)
        self.assertNotIn('alice@example.com', result)
        self.assertNotIn(user['id'], result)
        self.assertEqual(auth.login('alice', 'test1234')[2]['id'], user['id'])
        self.assertFalse(auth.login('<b>游客昵称</b>', 'test1234')[0])
        self.assertEqual(home.mask_contact('13800002000'), '138****2000')
        for field in ('真实姓名', '身份证', '性别', '生日', '住址'):
            self.assertNotIn(field, result)

    def test_uploaded_avatar_is_square_private_and_metadata_free(self):
        path = Path(self.temp.name) / 'uploaded.png'
        Image.new('RGB', (300, 160), '#449988').save(path)
        account = home.save_profile(self.users['alice'], '山间游客', str(path))
        target = home._avatar_dir() / account['avatar_file']
        with Image.open(target) as image:
            self.assertEqual(image.size, (256, 256))
            self.assertEqual(image.format, 'JPEG')
            self.assertEqual(dict(image.getexif()), {})
        self.assertIn('data:image/jpeg;base64,', home.home_html(self.users['alice']))
        self.assertNotIn('data:image/jpeg;base64,', home.home_html(self.users['bob']))
        home.save_profile(self.users['alice'], '山间游客', reset_avatar=True)
        self.assertEqual(home.avatar_data(auth.current_account(self.users['alice'])), '')
        self.assertEqual(home.avatar_data({'avatar_file': '../users.json'}), '')

    def test_invalid_profile_does_not_change_account(self):
        user = self.users['alice']
        path = Path(self.temp.name) / 'fake.png'; path.write_text('<script>bad</script>')
        for nickname, image in [('', None), ('x' * 21, None), ('昵称\n行', None), ('昵称', str(path))]:
            with self.assertRaises(ValueError): home.save_profile(user, nickname, image)
        self.assertEqual(auth.current_account(user)['nickname'], '')
        with self.assertRaises(PermissionError): home.save_profile(dict(user, id='wrong'), '昵称')

    def test_own_history_and_feedback_exclude_other_users_and_reused_names(self):
        alice = self.users['alice']
        lid = store.log_chat('我的问题', '完整讲解', username='alice', user_id=alice['id'], scenic_name='旗山万佛寺', spot='天王殿')
        store.log_chat('他人的问题', '保密', username='bob', user_id=self.users['bob']['id'])
        store.log_chat('同名旧账号的问题', '保密', username='alice', user_id='obsolete')
        owned = store.save_feedback(lid, 4, '我的建议', username='alice', user_id=alice['id'])
        legacy = store.save_feedback(lid, 3, '旧记录关联建议')
        store.save_feedback('', 1, '归属未知，不能显示')
        store.save_feedback('', 2, '别人的反馈', username='bob')
        store.save_feedback('', 2, '同名旧账号的反馈', username='alice', user_id='obsolete')
        self.assertEqual([r['id'] for r in chat_history.records(alice)], [lid])
        self.assertEqual({r['id'] for r in home.feedback_records(alice)}, {owned, legacy})
        self.assertEqual(home.record_page(alice)[0][0][2], '旗山万佛寺 · 天王殿')
        self.assertIn('完整讲解', chat_history.detail(alice, lid))
        self.assertNotIn('完整讲解', chat_history.detail(self.users['bob'], lid))
        self.assertNotIn('我的建议', home.feedback_detail(self.users['bob'], 'feedback.json:' + owned))
        for method in (chat_history.records, home.feedback_records):
            with self.assertRaises(PermissionError): method(dict(alice, id='wrong'))

    def test_actual_feedback_fields_no_invented_processing_or_staff_reply(self):
        user = self.users['alice']
        fid = store.save_feedback('', 2, '<script>我的产品建议</script>', username='alice')
        detail = home.feedback_detail(user, 'feedback.json:' + fid)
        self.assertIn('&lt;script&gt;', detail)
        self.assertIn('未记录景区', detail)
        self.assertIn('评分 2 / 5', detail)
        for fake in ('处理中', '已解决', '已处理'):
            self.assertNotIn(fake, detail)
        self.assertNotIn('工作人员：', detail)
        rid = store.save_feedback('', 5, '公开景区评论', username='alice', public=True, scenic_name='旗山万佛寺')
        store.reply_feedback(rid, 'bob', '真实讨论回复')
        self.assertIn('真实讨论回复', home.feedback_detail(user, 'visitor_reviews.json:' + rid))
        self.assertNotIn('我的产品建议', str(store.get_public_feedback()))

    def test_preferences_persist_for_each_identity_and_keep_original_voice_ids(self):
        for language, voice in [('zh-CN', 'zh-CN-XiaoyiNeural'), ('zh-HK', 'zh-HK-HiuMaanNeural'), ('zh-TW', 'zh-TW-HsiaoChenNeural')]:
            settings = home.save_preferences(self.users['alice'], home.LIVE, language, voice, 'ROUTE_002')
            self.assertEqual(home.preferences(auth.login('alice', 'test1234')[2]), settings)
            self.assertEqual(settings['voice'], voice)
        self.assertEqual(home.preferences(self.users['bob']), home.default_preferences())
        before = home.preferences(self.users['alice'])
        for avatar, language, voice in [('导游小翌', 'zh-HK', 'zh-HK-HiuMaanNeural'), (home.LIVE, 'zh-TW', 'zh-CN-XiaoyiNeural'), ('不存在', 'zh-CN', 'zh-CN-XiaoyiNeural')]:
            with self.assertRaises(ValueError): home.save_preferences(self.users['alice'], avatar, language, voice, home.NO_ROUTE)
        self.assertEqual(home.preferences(self.users['alice']), before)
        self.assertEqual(home.language_choices('导游小翌'), [('普通话', 'zh-CN')])

    def test_saved_unavailable_voice_requires_reselection(self):
        home.save_preferences(self.users['alice'], home.LIVE, 'zh-CN', 'zh-CN-XiaoyiNeural', home.NO_ROUTE)
        data = avatar_voices.read(); del data['voices']['zh-CN-XiaoyiNeural']; avatar_voices.write(data)
        with self.assertRaises(ValueError): home.preferences(self.users['alice'])

    def test_role_specific_content_uses_real_workflow(self):
        self.assertEqual(home.role_html(self.users['alice']), ('', False))
        tid = work_feedback.create_ticket(self.users['worker'], '建议', '功能建议', '描述')
        self.assertIn('未接收 1', home.role_html(self.users['worker'])[0])
        self.assertIn('工作反馈收件', home.role_html(self.users['builder'])[0])
        work_feedback.change_status(self.users['builder'], tid, '处理中')
        self.assertIn('处理中 1', home.role_html(self.users['worker'])[0])
        self.assertIn('未接收 0', home.role_html(self.users['manager'])[0])

    def test_pagination_and_old_metadata_scope_are_honest(self):
        for i in range(12): store.log_chat(f'问题{i}', '答案', username='alice')
        values, ids, page, label = home.record_page(self.users['alice'], index=999)
        self.assertEqual((len(values), page), (2, 1))
        self.assertEqual(values[0][2], '未记录景区')
        self.assertIn('不提供云端同步', home.SCOPE)
        auth.ban_user('alice')
        with self.assertRaises(PermissionError): home.record_page(self.users['alice'])


if __name__ == '__main__': unittest.main(verbosity=2)
