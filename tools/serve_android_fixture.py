"""Isolated Android integration fixture. All records and synthetic AI stay in a temporary directory."""
import argparse
import sys
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=18761)
    args = parser.parse_args()
    from tools.android_fixture import AndroidFixture
    import uvicorn

    def speech(self, text, voice, output_file):
        with wave.open(output_file, 'wb') as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(24000)
            output.writeframes(b'\x00\x00' * 4800)

    with AndroidFixture() as fixture:
        with patch('src.utils.asr_engine.transcribe', return_value='请介绍山门。'), \
                patch('src.utils.text2speech.TTSTalker.test', speech), \
                patch('src.utils.review_moderation.classify_comment', return_value='正常'):
            uvicorn.run(fixture.app, host='127.0.0.1', port=args.port, log_level='warning')


if __name__ == '__main__':
    main()
