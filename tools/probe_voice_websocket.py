"""用合成录音验证完整云端通话协议；所有账号和记录进入临时库。"""
import audioop
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
exec((ROOT / 'app_sadtalker.py').read_text(encoding='utf-8').split('# 2. 修复 torchvision')[0])
from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.utils import user_auth, data_store, user_profile, avatar_voices
from src.utils.llm_talker import LLMTalker
from src.utils.voice_call import VoiceEngine, VoiceRegistry, voice_router


def main():
    sample = Path(tempfile.gettempdir()) / 'guide-voice-edge-synthetic.wav'
    with wave.open(str(sample), 'rb') as audio:
        pcm, _ = audioop.ratecv(audio.readframes(audio.getnframes()), 2, 1, audio.getframerate(), 16000, None)
    with tempfile.TemporaryDirectory(prefix='voice-cloud-probe-') as folder, ExitStack() as stack:
        for module, name, value in [(user_auth, 'AUTH_FILE', str(Path(folder) / 'users.json')),
                                    (data_store, 'DATA_DIR', folder), (user_profile, 'DATA_DIR', folder),
                                    (avatar_voices, 'FILE', Path(folder) / 'voices.json')]:
            stack.enter_context(patch.object(module, name, value))
        user_auth.register('voiceprobe', 'synthetic1234', phone='13800998877', email='probe@example.com')
        user = user_auth.login('voiceprobe', 'synthetic1234')[2]
        registry = VoiceRegistry()
        llm = LLMTalker()
        ticket = registry.issue(user, None, 'zh-CN-XiaoxiaoNeural', 'zh-CN', llm.default_model, '', [])
        app = FastAPI()
        app.include_router(voice_router(registry, lambda: VoiceEngine(llm)))
        with TestClient(app) as client, client.websocket_connect('/guide-voice/ws', headers={'origin':'http://testserver'}) as ws:
            ws.send_json({'token':json.loads(ticket)['token']})
            stop = threading.Event()
            def feed():
                for offset in range(0, len(pcm) + 32000 * 45, 3200):
                    if stop.is_set(): return
                    ws.send_bytes(pcm[offset:offset+3200] if offset < len(pcm) else b'\0' * 3200)
                    time.sleep(.1)
                ws.send_json({'type':'end'})
            feeder = threading.Thread(target=feed, daemon=True)
            feeder.start()
            audio_chunks, heard, answer = 0, '', ''
            try:
                while True:
                    event = ws.receive_json()
                    if event['type'] == 'error': raise RuntimeError(event['text'])
                    if event['type'] == 'user': heard = event['text']
                    if event['type'] == 'assistant': answer = event['text']
                    if event['type'] == 'audio': audio_chunks += 1
                    if event['type'] == 'turn_done': break
                assert heard and answer and audio_chunks
                history, _ = registry.snapshot(user, ticket)
                assert len(history) == 2 and data_store._load_json('chat_logs.json')[0]['channel'] == 'voice_call'
                print(json.dumps(dict(asr=heard, assistant=answer, audio_chunks=audio_chunks,
                                      history_messages=len(history), persisted_channel='voice_call'), ensure_ascii=False), flush=True)
            finally:
                stop.set()
                feeder.join(timeout=2)
                ws.send_json({'type':'end'})


if __name__ == '__main__':
    main()
