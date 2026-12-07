"""图片消息鉴权、语音回填和反馈清空；全部使用隔离数据。"""
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from src.utils import user_auth as auth, data_store as store, volunteer_service as service, volunteer_ui as ui
from src.utils import volunteer_media as media, scenic_sites


class MediaTests(unittest.TestCase):
    from tools.test_volunteer import VolunteerServiceTests
    setUp = VolunteerServiceTests.setUp

    def test_image_sent_to_pair_and_not_visible_to_other_accounts(self):
        path = Path(self.temp.name)/'upload.png'
        Image.new('RGB', (2100, 1200), 'purple').save(path)
        row = service.send_message(self.users[0], self.users[2]['id'], '查看这张现场图片', [str(path)])
        self.assertEqual(len(row['images']), 1)
        self.assertEqual(row['images'][0]['width'], 1600)
        html = ui.messages_html(self.users[2], self.users[0]['id'])
        self.assertIn('data:image/jpeg;base64,', html)
        self.assertNotIn(str(self.temp.name), html)
        self.assertNotIn('现场图片', ui.messages_html(self.users[3], self.users[0]['id']))
        self.assertEqual(service.conversation(self.users[1], self.users[2]['id']), [])
        self.assertEqual(len(list(media.root().glob('*.jpg'))), 1)

    def test_images_need_text_and_reject_invalid_or_excess_uploads_before_writing(self):
        path = Path(self.temp.name)/'fake.jpg'
        path.write_text('not an image')
        for text, images in ((' ', [str(path)]), ('图片说明', [str(path)]), ('图片说明', [str(path)]*5)):
            with self.assertRaises(ValueError):
                service.send_message(self.users[0], self.users[2]['id'], text, images)
        self.assertEqual(service.load(service.MESSAGES), [])
        self.assertFalse(media.root().exists())

    def test_developer_cannot_send_images_and_private_image_path_cannot_escape_area(self):
        with self.assertRaises(PermissionError):
            service.send_message(self.users[5], self.users[0]['id'], '不应保存', ['missing.jpg'])
        self.assertEqual(media.data_uri({'id':'../../users'}), '')
        original = media.root()
        with scenic_sites.site_scope(scenic_sites.CAMPUS_ID):
            self.assertNotEqual(media.root(), original)


class ComposerUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.test_visitor_requirements import RequirementsTest
        cls.addClassCleanup(RequirementsTest.doClassCleanups)
        RequirementsTest.setUpClass()
        cls.demo = RequirementsTest.demo
        auth.register('composer_staff', 'test1234', 'staff', '19900000501', 'composer@example.invalid')
        cls.staff = auth.login('composer_staff', 'test1234')[2]

    def event(self, name):
        return next(e for e in self.demo.fns.values() if e.fn and e.fn.__name__ == name)

    def test_voice_appends_text_and_keeps_draft_when_recognition_fails(self):
        event = self.event('volunteer_voice_to_text')
        with patch.object(ui, 'transcribe', return_value='录音识别文字') as transcribe:
            result = event.fn(self.staff, 'recording.wav', '原有草稿')
            transcribe.assert_called_once_with('recording.wav')
        self.assertEqual(result, ('原有草稿 录音识别文字', '', None))
        with patch.object(ui, 'transcribe', return_value=''):
            result = event.fn(self.staff, 'recording.wav', '保留草稿')
        self.assertEqual(result[0], {'__type__':'update'})
        self.assertIn('未识别', result[1])
        self.assertIsNone(result[2])
        self.assertEqual(event.targets[0][1], 'stop_recording')

    def test_clear_only_resets_compose_controls_without_changing_saved_records(self):
        event = self.event('clear_work_feedback')
        before = {p.name:p.read_bytes() for p in Path(store.DATA_DIR).glob('*.json')}
        self.assertEqual(event.fn(), (None, '', None, '', ''))
        self.assertEqual([c.elem_id for c in event.outputs], ['work-contact', 'work-title', None, 'work-body', 'work-notice'])
        self.assertEqual(before, {p.name:p.read_bytes() for p in Path(store.DATA_DIR).glob('*.json')})


if __name__ == '__main__':
    unittest.main()
