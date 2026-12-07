"""验证语言分类配置与旧音色数据兼容，不调用在线语音。"""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.utils import avatar_voices as voices, user_auth as auth, live2d_avatars, personal_home


class VoiceLanguageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        for module, name, value in [(voices, 'FILE', Path(self.temp.name) / 'voices.json'),
                                    (auth, 'AUTH_FILE', str(Path(self.temp.name) / 'users.json'))]:
            p = patch.object(module, name, value)
            p.start()
            self.addCleanup(p.stop)
        auth.register('manager', 'test1234', role='admin', phone='13800900111', email='manager@example.com')
        auth.register('visitor', 'test1234', phone='13800900112', email='visitor@example.com')
        self.admin = auth.login('manager', 'test1234')[2]
        self.visitor = auth.login('visitor', 'test1234')[2]
        self.avatar = '导游小灵（Live2D 实时）'
        voices.ensure_defaults()

    def test_legacy_config_loads_by_language_without_migration(self):
        choices, ids, default = voices.language_config(self.avatar, 'zh-HK')
        self.assertEqual(ids, ['zh-HK-HiuMaanNeural'])
        self.assertEqual(default, ids[0])
        self.assertEqual([key for _, key in choices], ids)
        self.assertEqual(voices.selection(self.avatar)[1], 'zh-CN-XiaoxiaoNeural')

    def test_chitose_voice_configuration_and_saved_preferences(self):
        self.assertIn(live2d_avatars.CHITOSE, personal_home.avatar_names())
        self.assertEqual(voices.config(live2d_avatars.CHITOSE)['gender'], '男声')
        voices.save_language_config(self.admin, live2d_avatars.CHITOSE, '男声', 'zh-CN',
                                    ['zh-CN-YunxiNeural', 'zh-CN-YunjianNeural'], 'zh-CN-YunjianNeural')
        self.assertEqual(voices.selection(live2d_avatars.CHITOSE)[1], 'zh-CN-YunjianNeural')
        self.assertEqual(voices.selection(self.avatar)[1], 'zh-CN-XiaoxiaoNeural')
        personal_home.save_preferences(self.visitor, live2d_avatars.CHITOSE, 'zh-CN',
                                       'zh-CN-YunjianNeural', personal_home.NO_ROUTE)
        self.assertEqual(personal_home.preferences(self.visitor)['avatar'], live2d_avatars.CHITOSE)
        self.assertEqual(personal_home.preferences(self.visitor)['voice'], 'zh-CN-YunjianNeural')

    def test_jin_configuration_and_saved_preferences_migrate_to_chitose(self):
        data = voices.read()
        old_config = data['avatars'].pop(live2d_avatars.CHITOSE)
        old_config['default'] = 'zh-CN-YunjianNeural'
        data['avatars'][live2d_avatars.LEGACY_JIN] = old_config
        voices.write(data)
        self.assertEqual(voices.selection(live2d_avatars.CHITOSE)[1], 'zh-CN-YunjianNeural')
        voices.ensure_defaults()
        self.assertNotIn(live2d_avatars.LEGACY_JIN, voices.read()['avatars'])
        self.assertEqual(voices.config(live2d_avatars.CHITOSE), old_config)
        migrated = voices.read()
        voices.ensure_defaults()
        self.assertEqual(voices.read(), migrated)

        users = auth._load()
        users[self.visitor['username']]['preferences'] = dict(
            avatar=live2d_avatars.LEGACY_JIN, language='zh-CN',
            voice='zh-CN-YunjianNeural', route=personal_home.NO_ROUTE)
        auth._save(users)
        settings = personal_home.preferences(self.visitor)
        self.assertEqual(settings['avatar'], live2d_avatars.CHITOSE)
        self.assertEqual(settings['voice'], 'zh-CN-YunjianNeural')
        self.assertEqual(auth._load()[self.visitor['username']]['preferences'], settings)
        self.assertNotIn(live2d_avatars.LEGACY_JIN, personal_home.avatar_names())

    def test_saving_one_language_keeps_other_languages_and_defaults(self):
        voices.save_language_config(self.admin, self.avatar, '女声', 'zh-CN',
                                    ['zh-CN-XiaoyiNeural'], 'zh-CN-XiaoyiNeural')
        config = voices.config(self.avatar)
        self.assertIn('zh-HK-HiuMaanNeural', config['voices'])
        self.assertIn('zh-TW-HsiaoChenNeural', config['voices'])
        self.assertEqual(voices.selection(self.avatar, language='zh-CN')[1], 'zh-CN-XiaoyiNeural')
        voices.save_language_config(self.admin, self.avatar, '女声', 'zh-HK',
                                    ['zh-HK-HiuMaanNeural'], 'zh-HK-HiuMaanNeural')
        self.assertEqual(voices.selection(self.avatar)[1], 'zh-CN-XiaoyiNeural')
        self.assertEqual(voices.selection(self.avatar, language='zh-HK')[1], 'zh-HK-HiuMaanNeural')

    def test_selection_uses_language_default_and_preserves_explicit_voice(self):
        voices.save_language_config(self.admin, self.avatar, '女声', 'zh-CN',
                                    ['zh-CN-XiaoxiaoNeural', 'zh-CN-XiaoyiNeural'], 'zh-CN-XiaoyiNeural')
        self.assertEqual(voices.selection(self.avatar, language='zh-CN')[1], 'zh-CN-XiaoyiNeural')
        self.assertEqual(voices.selection(self.avatar, 'zh-CN-XiaoxiaoNeural', language='zh-CN')[1], 'zh-CN-XiaoxiaoNeural')

    def test_rejects_cross_language_gender_and_unauthorized_changes(self):
        before = voices.read()
        for args in [('女声', 'zh-HK', ['zh-CN-XiaoyiNeural'], 'zh-CN-XiaoyiNeural'),
                     ('女声', 'zh-CN', ['zh-CN-YunxiNeural'], 'zh-CN-YunxiNeural'),
                     ('女声', 'zh-CN', [], None)]:
            with self.assertRaises(ValueError): voices.save_language_config(self.admin, self.avatar, *args)
        with self.assertRaises(PermissionError):
            voices.save_language_config(self.visitor, self.avatar, '女声', 'zh-CN', ['zh-CN-XiaoyiNeural'], 'zh-CN-XiaoyiNeural')
        self.assertEqual(voices.read(), before)

    def test_catalogue_save_validates_language_and_rename_updates_bound_defaults(self):
        with self.assertRaises(ValueError):
            voices.save_voice(self.admin, '', 'zh-HK-HiuGaaiNeural', '晓佳', '女声', language='zh-CN')
        voices.save_language_config(self.admin, self.avatar, '女声', 'zh-HK', ['zh-HK-HiuMaanNeural'], 'zh-HK-HiuMaanNeural')
        voices.save_voice(self.admin, 'zh-HK-HiuMaanNeural', 'zh-HK-HiuGaaiNeural', '晓佳', '女声', language='zh-HK')
        self.assertEqual(voices.selection(self.avatar, language='zh-HK')[1], 'zh-HK-HiuGaaiNeural')
        self.assertEqual(voices.catalogue('zh-HK'), [('晓佳 · 女声', 'zh-HK-HiuGaaiNeural')])
        self.assertNotIn('zh-HK', voices.config('导游小翌').get('defaults', {}))


if __name__ == '__main__': unittest.main(verbosity=2)
