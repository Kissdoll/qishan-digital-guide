"""严格使用所选 Edge 在线音色；不切换本地引擎或其它音色。"""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import wave


class TTSTalker:
    def __init__(self):
        self.voice_labels = {
            'zh-CN-XiaoxiaoNeural': '晓晓（女声）',
            'zh-CN-YunxiNeural': '云希（男声）',
            'zh-CN-XiaoyiNeural': '晓伊（女声）',
            'zh-CN-YunjianNeural': '云健（男声）',
            'zh-HK-HiuMaanNeural': '晓曼（粤语女声）',
            'zh-TW-HsiaoChenNeural': '小辰（台湾女声）',
        }
        self.voices = self.voice_labels
        self.default_voice = 'zh-CN-XiaoxiaoNeural'

    def _run_async(self, coro):
        loop = asyncio.SelectorEventLoop() if sys.platform == 'win32' else asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            return loop.run_until_complete(coro)
        finally:
            loop.run_until_complete(loop.shutdown_asyncgens())
            asyncio.set_event_loop(None)
            loop.close()

    async def _text_to_speech_async(self, text, output_file, voice=None):
        from src.utils.edge_tts_compat import configure_edge_tts
        edge_tts = configure_edge_tts()
        communicate = edge_tts.Communicate(text, voice or self.default_voice,
                                           connect_timeout=10, receive_timeout=30)
        # 长讲解允许完整生成；不把上次用于快速降级的 12 秒上限带过来。
        timeout = min(180, max(45, len(text) * 0.15 + 15))
        await asyncio.wait_for(communicate.save(output_file), timeout=timeout)

    @staticmethod
    def _validate_wav(path):
        with wave.open(str(path), 'rb') as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, 16000):
                raise RuntimeError('语音输出格式必须为 16kHz 单声道 PCM。')
            if audio.getnframes() == 0 or not any(audio.readframes(audio.getnframes())):
                raise RuntimeError('语音服务返回了空音频。')

    def test(self, text, voice='zh-CN-XiaoxiaoNeural', output_file='tmp.wav'):
        text = (text or '').strip()
        if not text:
            raise ValueError('没有可朗读的文字。')
        voice = voice or self.default_voice
        output = Path(output_file).resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='guide-tts-', dir=str(output.parent)) as work:
            mp3 = Path(work) / 'speech.mp3'
            wav = Path(work) / 'speech.wav'
            for attempt in range(3):
                try:
                    # 每次新建 Communicate，save 会从头覆盖，避免重试拼接残缺音频。
                    self._run_async(self._text_to_speech_async(text, str(mp3), voice))
                    break
                except Exception as exc:
                    status = getattr(exc, 'status', None)
                    print(f'[TTS] 在线音色 {voice} 尝试 {attempt + 1}/3 失败: '
                          f'{type(exc).__name__}, status={status or "-"}')
                    if status in (400, 401, 403, 404):
                        raise RuntimeError(
                            f'所选音色 {voice} 的在线服务拒绝请求（HTTP {status}），未切换音色。'
                        ) from exc
                    if attempt == 2:
                        raise RuntimeError(f'所选音色 {voice} 暂时无法生成，请稍后重试；未切换音色。') from exc
                    time.sleep(2 ** attempt)
            try:
                import imageio_ffmpeg
                subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-hide_banner',
                                '-loglevel', 'error', '-i', str(mp3), '-ar', '16000',
                                '-ac', '1', '-c:a', 'pcm_s16le', str(wav)],
                               capture_output=True, check=True, timeout=30,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                self._validate_wav(wav)
            except Exception as exc:
                raise RuntimeError('在线语音已返回，但音频转换或完整性校验失败；未播放残缺音频。') from exc
            os.replace(wav, output)
        print(f'[TTS] 在线原音色生成完成: {voice}')
        return str(output)
