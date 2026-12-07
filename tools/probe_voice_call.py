"""用合成的景区问题验证真实通话服务，不录制麦克风，不写入用户数据。"""
import asyncio
import audioop
from pathlib import Path
import sys
import threading
import time
import wave
import argparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
exec((ROOT / 'app_sadtalker.py').read_text(encoding='utf-8').split('# 2. 修复 torchvision')[0])
from src.utils.voice_call import VoiceEngine, StreamingRecognizer
from src.utils.llm_talker import LLMTalker
from src.utils.scenic_facts import get_scenic_facts_prompt


async def main(sample=None):
    engine = VoiceEngine(LLMTalker())
    started = time.monotonic()
    chunks = []
    first = None
    try:
        async for pcm in engine.speech('请介绍一下山门。', 'zh-CN-XiaoxiaoNeural'):
            if first is None:
                first = time.monotonic() - started
            chunks.append(pcm)
        print('TTS PCM bytes:', len(b''.join(chunks)), 'First audio seconds:', round(first, 2), flush=True)
        import tempfile
        with wave.open(str(Path(tempfile.gettempdir()) / 'guide-voice-edge-synthetic.wav'), 'wb') as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(24000)
            output.writeframes(b''.join(chunks))
    except Exception as exc:
        print('TTS probe:', type(exc).__name__, 'Selected voice service unavailable', flush=True)
    if sample:
        with wave.open(str(sample), 'rb') as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, 16000):
                raise ValueError('Sample must be PCM16 mono 16 kHz')
            pcm = audio.readframes(audio.getnframes())
    elif chunks:
        pcm, _ = audioop.ratecv(b''.join(chunks), 2, 1, 24000, 16000, None)
    else:
        pcm = b'\0\0' * 16000
    events = asyncio.Queue(maxsize=512)
    recognizer = StreamingRecognizer(asyncio.get_running_loop(), events)
    await asyncio.to_thread(recognizer.start)
    async def feed():
        for offset in range(0, len(pcm), 3200):
            recognizer.feed(pcm[offset:offset+3200])
            await asyncio.sleep(.1)
        for _ in range(30):
            recognizer.feed(b'\0\0' * 1600)
            await asyncio.sleep(.1)
    feeder = asyncio.create_task(feed())
    try:
        while True:
            event = await asyncio.wait_for(events.get(), timeout=12)
            if event['type'] == 'asr_error':
                raise RuntimeError(event.get('text') or 'Real ASR service rejected the request')
            if event.get('final'):
                print('ASR final:', event['text'], flush=True)
                break
    except Exception as exc:
        print('ASR probe:', type(exc).__name__, str(exc), flush=True)
    finally:
        feeder.cancel()
        await asyncio.gather(feeder, return_exceptions=True)
        await asyncio.to_thread(recognizer.stop)
    output = []
    try:
        for text in engine.llm.stream([{'role':'system','content':get_scenic_facts_prompt() + '\n请用一句简短的中文回答。'},
                                       {'role':'user','content':'山门有哪些建筑特点？'}], cancelled=threading.Event()):
            output.append(text)
        print('LLM streamed chunks:', len(output), 'Reply:', ''.join(output), flush=True)
    except Exception as exc:
        print('LLM probe:', type(exc).__name__, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--asr-sample', type=Path)
    asyncio.run(main(parser.parse_args().asr_sample))
