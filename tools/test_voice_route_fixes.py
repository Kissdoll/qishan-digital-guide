"""不访问在线服务的回归测试；原始在线音色由实际合成探针另行验证。"""
import asyncio
from pathlib import Path
import sys
import tempfile
import unittest
import wave
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.utils.recommendation import chat_route_choice, apply_chat_route_choice
from src.utils.text2speech import TTSTalker
from src.utils.edge_tts_compat import migrated_url, parse_server_date


def write_audio(path):
    with wave.open(str(path), 'wb') as wav:
        wav.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        wav.writeframes(b'\x20\x10\xe0\xef' * 1600)


class RouteChoiceTests(unittest.TestCase):
    def test_explicit_selection_and_switch(self):
        for message, expected in [('我选择亲子休闲游路线', 'ROUTE_002'),
                                  ('就选亲子休闲游', 'ROUTE_002'),
                                  ('改成摄影打卡路线', 'ROUTE_003'),
                                  ('我选择文化寻访', 'ROUTE_001'),
                                  ('我选银龄慢游', 'ROUTE_004'),
                                  ('不选亲子游，改成摄影路线', 'ROUTE_003'),
                                  ('取消路线选择', 'none')]:
            with self.subTest(message=message):
                self.assertEqual(chat_route_choice(message), expected)

    def test_questions_and_negations_do_not_select(self):
        for message in ['你好', '亲子休闲游怎么走', '我不选择亲子休闲游',
                        '如果我选择亲子休闲游呢', '我选择亲子休闲游好吗',
                        '亲子游和摄影路线哪个好', '不要走亲子路线']:
            with self.subTest(message=message):
                self.assertIsNone(chat_route_choice(message))
                self.assertEqual(apply_chat_route_choice(message, 'ROUTE_003'), 'ROUTE_003')

    def test_next_turn_keeps_choice_until_clear(self):
        selected = apply_chat_route_choice('我选择亲子休闲游路线', '')
        self.assertEqual(apply_chat_route_choice('你好', selected), 'ROUTE_002')
        self.assertEqual(apply_chat_route_choice('取消路线选择', selected), 'none')


class SpeechTests(unittest.TestCase):
    def test_retry_preserves_selected_voice_and_whole_text(self):
        speaker = TTSTalker()
        calls = []
        async def online(text, output, voice):
            calls.append((text, voice))
            if len(calls) == 1:
                Path(output).write_bytes(b'partial')
                raise asyncio.TimeoutError()
            Path(output).write_bytes(b'complete')
        def convert(args, **kwargs):
            self.assertEqual(Path(args[args.index('-i') + 1]).read_bytes(), b'complete')
            write_audio(args[-1])
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(speaker, '_text_to_speech_async', side_effect=online), \
                patch('src.utils.text2speech.time.sleep'), \
                patch('src.utils.text2speech.subprocess.run', side_effect=convert), \
                patch('builtins.print'):
            output = Path(folder) / 'audio.wav'
            text, voice = '第一句。最后一句也要完整读完。', 'zh-HK-HiuMaanNeural'
            self.assertEqual(speaker.test(text, voice, output), str(output))
            speaker._validate_wav(output)
            self.assertEqual(calls, [(text, voice), (text, voice)])
            self.assertEqual(list(Path(folder).iterdir()), [output])

    def test_403_never_substitutes_voice_or_replaces_existing_audio(self):
        speaker = TTSTalker()
        class Forbidden(Exception):
            status = 403
        async def fail(*args):
            raise Forbidden()
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'audio.wav'
            output.write_bytes(b'existing')
            with patch.object(speaker, '_text_to_speech_async', side_effect=fail) as online:
                with self.assertRaisesRegex(RuntimeError, 'zh-CN-YunxiNeural.*403.*未切换音色'):
                    speaker.test('你好', 'zh-CN-YunxiNeural', output)
                self.assertEqual(online.call_count, 1)
            self.assertEqual(output.read_bytes(), b'existing')
            self.assertEqual(list(Path(folder).iterdir()), [output])

    def test_repeated_timeout_fails_without_local_audio(self):
        async def fail(*args):
            raise asyncio.TimeoutError()
        speaker = TTSTalker()
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(speaker, '_text_to_speech_async', side_effect=fail) as online, \
                patch('src.utils.text2speech.time.sleep'):
            with self.assertRaisesRegex(RuntimeError, '未切换音色'):
                speaker.test('你好', output_file=Path(folder) / 'audio.wav')
            self.assertEqual(online.call_count, 3)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_empty_conversion_is_not_published(self):
        async def online(text, output, voice):
            Path(output).write_bytes(b'mp3')
        def convert(args, **kwargs):
            with wave.open(args[-1], 'wb') as wav:
                wav.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        speaker = TTSTalker()
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(speaker, '_text_to_speech_async', side_effect=online), \
                patch('src.utils.text2speech.subprocess.run', side_effect=convert):
            with self.assertRaisesRegex(RuntimeError, '未播放残缺音频'):
                speaker.test('你好', output_file=Path(folder) / 'audio.wav')
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_empty_text_is_rejected(self):
        with self.assertRaises(ValueError):
            TTSTalker().test('  ')


class EndpointTests(unittest.TestCase):
    def test_only_legacy_endpoint_is_migrated(self):
        old = 'wss://speech.platform.bing.com/consumer/speech/synthesize/readaloud/edge/v1?token=old'
        expected = 'wss://api.msedgeservices.com/tts/cognitiveservices/websocket/v1?Ocp-Apim-Subscription-Key=test'
        self.assertEqual(migrated_url(old, 'test'), expected)
        self.assertEqual(migrated_url(expected, 'unused'), expected)
        future = 'wss://example.com/future'
        self.assertEqual(migrated_url(future, 'unused'), future)

    def test_server_date_does_not_depend_on_os_language(self):
        self.assertEqual(parse_server_date('Thu, 01 Jan 1970 00:00:00 GMT'), 0)
        self.assertIsNone(parse_server_date('invalid'))
        self.assertIsNone(parse_server_date(None))


if __name__ == '__main__':
    unittest.main()
