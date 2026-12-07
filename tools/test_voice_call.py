"""使用临时账号和合成 PCM 验证真实 WebSocket 通话协议，不调用云端。"""
import asyncio
import base64
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
exec((ROOT / 'app_sadtalker.py').read_text(encoding='utf-8').split('# 2. 修复 torchvision')[0])
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from src.utils import user_auth as auth, data_store as store, avatar_voices, user_profile
from src.utils.voice_call import VoiceRegistry, VoiceEngine, StreamingRecognizer, recognition_failure, voice_router


class FakeRecognizer:
    def __init__(self, loop, events):
        self.loop, self.events, self.stopped, self.count = loop, events, False, 0
    def start(self):
        pass
    def stop(self):
        self.stopped = True
    def feed(self, pcm):
        self.count += 1
        event = {'type': 'recognition', 'text': '山门有哪些建筑特点？', 'final': True, 'key': str(self.count)}
        self.events.put_nowait(event)
        # 模拟同一个最终结果被云端重发，必须只回答一次。
        self.events.put_nowait(dict(event))


class FakeEngine:
    def __init__(self):
        self.recognizers, self.voices, self.cancelled = [], [], False
        self.slow = False
    def recognizer(self, loop, events):
        instance = FakeRecognizer(loop, events)
        self.recognizers.append(instance)
        return instance
    def answer(self, entry, question, cancelled):
        yield '山门采用仿宋建筑风格。'
        yield '可以留意飞檐和斗拱。'
    async def speech(self, text, voice):
        self.voices.append(voice)
        try:
            yield b'\x01\x01' * 2400
            if self.slow:
                await asyncio.sleep(30)
            yield b'\x02\x01' * 2400
        finally:
            self.cancelled = True


class VoiceCallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        for module, name, value in [(auth, 'AUTH_FILE', str(Path(self.temp.name) / 'users.json')),
                                    (store, 'DATA_DIR', self.temp.name),
                                    (user_profile, 'DATA_DIR', self.temp.name),
                                    (avatar_voices, 'FILE', Path(self.temp.name) / 'voices.json')]:
            p = patch.object(module, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.users = []
        for i in range(2):
            name = 'voiceuser' + str(i)
            auth.register(name, 'test1234', phone=str(13800700000+i), email=name+'@example.com')
            self.users.append(auth.login(name, 'test1234')[2])
        self.registry = VoiceRegistry()
        self.engines = []
        def factory():
            engine = FakeEngine()
            self.engines.append(engine)
            return engine
        app = FastAPI()
        app.include_router(voice_router(self.registry, factory))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def ticket(self, user=None):
        return self.registry.issue(user or self.users[0], None, 'zh-CN-XiaoyiNeural', 'zh-CN', 'test', '', [])

    def connect(self, ticket):
        connection = self.client.websocket_connect('/guide-voice/ws', headers={'origin':'http://testserver'})
        ws = connection.__enter__()
        self.addCleanup(connection.__exit__, None, None, None)
        ws.send_json({'type':'authenticate', 'token':json.loads(ticket)['token']})
        self.assertEqual(ws.receive_json()['type'], 'ready')
        self.assertEqual(ws.receive_json()['type'], 'status')
        return ws

    def until(self, ws, kind):
        events = []
        while len(events) < 100:
            event = ws.receive_json()
            events.append(event)
            if event['type'] == kind:
                return events
        self.fail('Expected event did not arrive: ' + kind)

    def test_audio_transcript_history_and_correct_selected_voice(self):
        ticket = self.ticket()
        ws = self.connect(ticket)
        ws.send_bytes(b'\x00\x00' * 1600)
        events = self.until(ws, 'turn_done')
        self.assertEqual(sum(e['type'] == 'user' for e in events), 1)
        chunks = [e for e in events if e['type'] == 'audio']
        self.assertGreaterEqual(len(chunks), 2)
        self.assertTrue(all(len(base64.b64decode(e['data'])) > 0 and e['rate'] == 24000 for e in chunks))
        history, route = self.registry.snapshot(self.users[0], ticket)
        self.assertEqual(len(history), 2)
        self.assertIn('斗拱', history[1]['content'])
        self.assertEqual(len(history[1]['followup_questions']['questions']), 3)
        self.assertTrue(all(voice == 'zh-CN-XiaoyiNeural' for voice in self.engines[0].voices))
        row = store._load_json('chat_logs.json')[0]
        self.assertEqual(row['channel'], 'voice_call')
        self.assertEqual(row['user_id'], self.users[0]['id'])
        ws.send_json({'type':'end'})

    def test_interrupt_cancels_audio_and_marks_record(self):
        ticket = self.ticket()
        ws = self.connect(ticket)
        self.engines[0].slow = True
        ws.send_bytes(b'\x00\x00' * 1600)
        self.until(ws, 'audio')
        ws.send_json({'type':'interrupt'})
        self.until(ws, 'interrupted')
        self.assertTrue(self.engines[0].cancelled)
        self.assertTrue(store._load_json('chat_logs.json')[0]['interrupted'])
        history, _ = self.registry.snapshot(self.users[0], ticket)
        self.assertTrue(history[-1]['interrupted'])
        ws.send_json({'type':'end'})

    def test_mute_resume_and_end_release_recognizers(self):
        ws = self.connect(self.ticket())
        ws.send_json({'type':'mute', 'muted':True})
        self.assertTrue(self.until(ws, 'microphone')[-1]['muted'])
        self.assertTrue(self.engines[0].recognizers[0].stopped)
        ws.send_bytes(b'\x00\x00' * 1600)
        ws.send_json({'type':'ping'})
        self.until(ws, 'pong')
        self.assertEqual(store._load_json('chat_logs.json'), [])
        ws.send_json({'type':'mute', 'muted':False})
        self.assertFalse(self.until(ws, 'microphone')[-1]['muted'])
        ws.send_json({'type':'end'})
        with self.assertRaises(WebSocketDisconnect):
            ws.receive_json()
        self.assertTrue(all(rec.stopped for rec in self.engines[0].recognizers))

    def test_single_use_expired_banned_and_foreign_origin_credentials(self):
        token = json.loads(self.ticket())['token']
        self.registry.entries[token]['created'] -= 46
        with self.assertRaises(PermissionError):
            self.registry.claim(token)
        token = json.loads(self.ticket())['token']
        self.registry.claim(token)
        with self.assertRaises(PermissionError):
            self.registry.claim(token)
        token = json.loads(self.ticket())['token']
        auth.ban_user(self.users[0]['username'])
        with self.assertRaises(PermissionError):
            self.registry.claim(token)
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect('/guide-voice/ws', headers={'origin':'http://foreign.example'}):
                pass

    def test_two_users_do_not_share_history_or_credentials(self):
        first, second = self.ticket(), self.ticket(self.users[1])
        with self.assertRaises(PermissionError):
            self.registry.snapshot(self.users[1], first)
        a, b = self.connect(first), self.connect(second)
        a.send_bytes(b'\x00\x00' * 1600)
        self.until(a, 'turn_done')
        self.assertEqual(self.registry.snapshot(self.users[1], second)[0], [])
        a.send_json({'type':'end'})
        b.send_json({'type':'ping'})
        self.until(b, 'pong')
        b.send_json({'type':'end'})

    def test_invalid_pcm_is_rejected_without_a_conversation(self):
        ws = self.connect(self.ticket())
        ws.send_bytes(b'\x00')
        self.assertIn('格式', self.until(ws, 'error')[-1]['text'])
        self.assertEqual(store._load_json('chat_logs.json'), [])

    def test_billing_rejection_explains_reason_and_closes_without_history(self):
        ticket = self.ticket()
        ws = self.connect(ticket)
        rec = self.engines[0].recognizers[0]
        error = recognition_failure(SimpleNamespace(code='Arrearage', message='Access denied, please make sure your account is in good standing.'))
        error['source'] = rec
        rec.loop.call_soon_threadsafe(rec.events.put_nowait, error)
        event = self.until(ws, 'error')[-1]
        self.assertEqual(event['code'], 'Arrearage')
        self.assertIn('欠费', event['text'])
        with self.assertRaises(WebSocketDisconnect): ws.receive_json()
        self.assertTrue(rec.stopped)
        self.assertEqual(self.registry.snapshot(self.users[0], ticket)[0], [])
        self.assertEqual(store._load_json('chat_logs.json'), [])
        self.registry.revoke(ticket)
        self.registry.revoke(ticket)

    def test_old_recognizer_error_after_unmute_does_not_end_new_call(self):
        ws = self.connect(self.ticket())
        old = self.engines[0].recognizers[0]
        ws.send_json({'type':'mute', 'muted':True})
        self.until(ws, 'microphone')
        ws.send_json({'type':'mute', 'muted':False})
        self.until(ws, 'microphone')
        old.loop.call_soon_threadsafe(old.events.put_nowait, {'type':'asr_error', 'source':old})
        ws.send_json({'type':'ping'})
        events = self.until(ws, 'pong')
        self.assertFalse(any(event['type'] == 'error' for event in events))
        ws.send_json({'type':'end'})

    def test_concurrent_calls_preserve_each_users_interest_profile(self):
        from concurrent.futures import ThreadPoolExecutor
        questions = [(f'caller{i % 4}', '山门有什么建筑特色？') for i in range(40)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda args: user_profile.record_question(*args), questions))
        for i in range(4):
            self.assertEqual(user_profile.get_profile(f'caller{i}')['question_count'], 10)


class RecognizerLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_already_stopped_after_billing_rejection_is_safe(self):
        from dashscope.common.error import InvalidParameter
        sdk = SimpleNamespace(start=Mock(), stop=Mock(side_effect=InvalidParameter('Speech recognition has stopped.')),
                              send_audio_frame=Mock(), _silence_timer=Mock())
        callbacks = []
        def create(**kwargs):
            callbacks.append(kwargs['callback'])
            return sdk
        events = asyncio.Queue()
        wrapper = StreamingRecognizer(asyncio.get_running_loop(), events)
        with patch('dashscope.audio.asr.Recognition', side_effect=create):
            wrapper.start()
            callbacks[0].on_error(SimpleNamespace(code='Arrearage', message='Access denied', request_id='safe-id'))
            event = await asyncio.wait_for(events.get(), timeout=1)
            self.assertIn('欠费', event['text'])
            wrapper.feed(b'\0\0' * 1600)
            sdk.send_audio_frame.assert_not_called()
            wrapper.stop()
            wrapper.stop()
            sdk.stop.assert_called_once()
            sdk._silence_timer.cancel.assert_called_once()
            callbacks[0].on_close()
            await asyncio.sleep(0)
            self.assertTrue(events.empty())

    async def test_raw_provider_errors_are_never_exposed(self):
        result = SimpleNamespace(code='Unknown', message='failure sk-test-secret https://example.com/token=private')
        event = recognition_failure(result)
        self.assertNotIn('sk-test', event['text'])
        self.assertNotIn('https:', event['text'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
