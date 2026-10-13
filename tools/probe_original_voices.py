"""使用应用的证书环境，真实验证六种在线音色和长讲解；样本写入临时目录。"""
from pathlib import Path
import json
import sys
import tempfile
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# 仅执行应用现有的 SSL 启动兼容段，不加载模型或启动第二个服务。
exec((ROOT / 'app_sadtalker.py').read_text(encoding='utf-8').split('# 2. 修复 torchvision')[0])

from src.utils.edge_tts_compat import configure_edge_tts
from src.utils.text2speech import TTSTalker


def main():
    edge_tts = configure_edge_tts()
    original = edge_tts.Communicate
    boundaries = []

    class RecordingCommunicate(original):
        async def stream(self):
            async for chunk in super().stream():
                if chunk['type'] in ('SentenceBoundary', 'WordBoundary'):
                    boundaries.append(chunk.get('text', ''))
                yield chunk

    edge_tts.Communicate = RecordingCommunicate
    output = Path(tempfile.mkdtemp(prefix='guide-original-voices-'))
    speaker = TTSTalker()
    short = '您好，这是您选择的在线原始音色。欢迎来到旗山万佛寺，祝您游览愉快。'
    paragraph = ('现在为您介绍今天的游览安排。我们先在入口整理随身物品，确认同行人员都已到齐，'
                 '再沿着步道慢慢前行。途中可以欣赏周围的自然景色，也可以随时停下来拍照。'
                 '进入殿堂时请保持安静，尊重现场的参观秩序。带着孩子的游客可以适当放慢脚步，'
                 '让孩子观察建筑的细节。如果感觉疲惫，就在合适的位置休息并补充饮水。')
    long_text = paragraph * 4 + '以上就是完整的长段语音测试，最后一句已经朗读完毕。'
    cases = [(voice, short, voice) for voice in speaker.voices]
    cases.append(('long-narration', long_text, 'zh-CN-XiaoxiaoNeural'))
    report = []
    try:
        for name, text, voice in cases:
            boundaries.clear()
            start = time.monotonic()
            path = output / (name + '.wav')
            speaker.test(text, voice, path)
            with wave.open(str(path), 'rb') as wav:
                duration = wav.getnframes() / wav.getframerate()
            # 服务端边界事件覆盖到末句，结合完整流结束及 WAV 校验验证没有截尾。
            spoken = ''.join(boundaries)
            if not spoken or (name == 'long-narration' and '朗读完毕' not in spoken):
                raise AssertionError('服务端未确认长讲解末句')
            row = dict(case=name, voice=voice, chars=len(text), seconds=round(duration, 2),
                       elapsed=round(time.monotonic() - start, 2), bytes=path.stat().st_size,
                       boundary_tail=spoken[-65:], file=str(path))
            report.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    finally:
        edge_tts.Communicate = original
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('REPORT_DIR=' + str(output), flush=True)


if __name__ == '__main__':
    main()
