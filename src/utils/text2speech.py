import os
import sys
# 必须在 import pydub 前设置 PATH，让 pydub 找到 imageio-ffmpeg
try:
    import imageio_ffmpeg
    _FF = imageio_ffmpeg.get_ffmpeg_exe()
    _FF_DIR = os.path.dirname(_FF)
    os.environ['PATH'] = _FF_DIR + ';' + os.environ.get('PATH', '')
except Exception:
    pass

import asyncio
import edge_tts
from pydub import AudioSegment
import warnings
import logging

# 抑制 Windows Proactor 事件循环的无害关闭警告
logging.getLogger('asyncio').setLevel(logging.CRITICAL)
if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


class TTSTalker():
    def __init__(self) -> None:
        # 音色名 → 中文显示名
        self.voice_labels = {
            'zh-CN-XiaoxiaoNeural': '晓晓（女声）',
            'zh-CN-YunxiNeural': '云希（男声）',
            'zh-CN-XiaoyiNeural': '晓伊（女声）',
            'zh-CN-YunjianNeural': '云健（男声）',
            'zh-HK-HiuMaanNeural': '晓曼（粤语女声）',
            'zh-TW-HsiaoChenNeural': '小辰（台湾女声）',
        }
        # 前端下拉用
        self.voices = self.voice_labels
        self.default_voice = 'zh-CN-XiaoxiaoNeural'

    def _run_async(self, coro):
        """Windows 兼容的异步执行，避免 Proactor 事件循环的 shutdown 异常"""
        if sys.platform == 'win32':
            # 使用 SelectorEventLoop（不是 Proactor）避免 socket shutdown 报错
            loop = asyncio.SelectorEventLoop()
            asyncio.set_event_loop(loop)
        else:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(coro)
        finally:
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:
                pass
            try:
                loop.close()
            except Exception:
                pass

    async def _text_to_speech_async(self, text, output_file, voice=None):
        if voice is None:
            voice = self.default_voice
        communicate = edge_tts.Communicate(text, voice)
        await communicate.save(output_file)
        return output_file

    def test(self, text, voice='zh-CN-XiaoxiaoNeural', output_file='tmp.wav'):
        output_dir = os.path.dirname(os.path.abspath(output_file))
        if output_dir and not os.path.exists(output_dir):
            os.makedirs(output_dir, exist_ok=True)

        temp_mp3 = os.path.join(output_dir, f"temp_{os.path.basename(output_file)}.mp3")

        # 使用自定义事件循环（避免 Windows Proactor socket shutdown 异常）
        for attempt in range(3):
            try:
                self._run_async(self._text_to_speech_async(text, temp_mp3, voice))
                print(f'[TTS] 生成完成: {temp_mp3}')
                break
            except Exception as e:
                print(f'[TTS] 尝试 {attempt+1}/3 失败: {e}')
                if attempt == 2:
                    print('[TTS] 所有尝试失败，使用静音替代')
                    silence = AudioSegment.silent(duration=max(len(text) * 80, 500))
                    silence.export(temp_mp3, format='mp3')

        # MP3 → WAV（用 ffmpeg 直接转换，不依赖 pydub）
        try:
            import subprocess
            import imageio_ffmpeg
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            subprocess.run([ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
                           '-i', temp_mp3, '-ar', '16000', '-ac', '1', output_file],
                          check=True, capture_output=True, timeout=30)
            print(f'[TTS] 转换完成: {output_file}')
        except Exception as e:
            print(f'[TTS] 转换失败: {e}，使用静音')
            try:
                silence = AudioSegment.silent(duration=max(len(text) * 50, 1000))
                silence = silence.set_frame_rate(16000).set_channels(1)
                silence.export(output_file, format="wav")
            except Exception:
                # pydub 也失败时，用 ffmpeg 生成静音
                subprocess.run([ffmpeg, '-y', '-f', 'lavfi', '-i',
                               f'anoisesrc=d={max(len(text)*0.05, 0.5)}:c=pink',
                               '-ar', '16000', '-ac', '1', '-sample_fmt', 's16',
                               output_file], capture_output=True, timeout=15)

        if os.path.exists(temp_mp3):
            try:
                os.remove(temp_mp3)
            except Exception:
                pass

        return os.path.abspath(output_file)
