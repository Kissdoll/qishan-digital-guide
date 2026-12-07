"""Bundle only the website's public scenic content for offline mini-program development.

No accounts, individual reviews, chat logs, credentials or model configuration are copied.
Run from the repository root; the backend does not need to be running.
"""
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageOps
from src.utils.miniprogram_api import MiniService


def sync():
    destination = ROOT / 'miniprogram/assets/scenic'
    destination.mkdir(parents=True, exist_ok=True)
    source_root = (ROOT / 'assets').resolve()
    copied = {}

    def image(url):
        if not url:
            return ''
        relative = unquote(url.removeprefix('/mini-api/assets/'))
        source = (source_root / relative).resolve()
        if not source.is_relative_to(source_root) or not source.is_file():
            raise ValueError('Public scenic image is missing or outside assets: ' + relative)
        if relative not in copied:
            name = hashlib.sha256(relative.encode()).hexdigest()[:16] + '.jpg'
            with Image.open(source) as original:
                resized = ImageOps.exif_transpose(original).convert('RGB')
                resized.thumbnail((1280, 1600) if 'guide' in url or source == guide_source else (720, 720))
                resized.save(destination / name, quality=78, optimize=True)
            copied[relative] = '/assets/scenic/' + name
        return copied[relative]

    boot = MiniService(lambda: None).bootstrap()
    from src.utils.miniprogram_demo_data import visitor_demo_data
    visitor_data = visitor_demo_data()
    from src.utils import personal_home as home
    boot['guide_catalog'] = dict(defaults=home.default_preferences(), options=[
        dict(avatar=avatar, languages=[dict(label=label, value=language,
            voices=[dict(label=label, value=voice) for label, voice in home.voice_choices(avatar, language)])
            for label, language in home.language_choices(avatar)]) for avatar in home.avatar_names()])
    guide_source = (source_root / unquote(boot['site']['guide_image'].removeprefix('/mini-api/assets/'))).resolve()
    for key in ('cover', 'guide_image'):
        boot['site'][key] = image(boot['site'][key])
    for spot in boot['spots']:
        spot['images'] = [image(url) for url in spot['images']]
        # Runtime recomputes ratings from imported public demo reviews plus local edits.
        spot['rating'] = None
    boot['demo_summary'] = dict(reviews=len(visitor_data['reviews']), visit_records=visitor_data['visits']['source_records'],
                                days=len(visitor_data['visits']['dates']), synthetic=True)
    (ROOT / 'miniprogram/utils/visitor-demo-data.js').write_text(
        '// Generated synthetic PUBLIC visitor data only; no accounts or private logs.\nmodule.exports='
        + json.dumps(visitor_data, ensure_ascii=False, separators=(',', ':')) + ';\n', encoding='utf-8')
    boot['features'] = dict(image=False, asr=False, tts=False, live_avatar=False)
    boot['offline'] = True
    boot['snapshot_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    boot['revision'] = 'offline-' + boot['revision'] + '-' + boot['snapshot_at']
    (ROOT / 'miniprogram/utils/scenic-content.js').write_text(
        '// Generated public scenic snapshot. WeChat require supports JavaScript modules.\n'
        + 'module.exports = ' + json.dumps(boot, ensure_ascii=False, indent=2) + ';\n', encoding='utf-8')
    (ROOT / 'miniprogram/utils/scenic-content.json').unlink(missing_ok=True)
    # Header is the same artwork used by the web app, optimized for the mini-program.
    with Image.open(source_root / 'login/bg.jpg') as original:
        header = ImageOps.exif_transpose(original).convert('RGB')
        header.thumbnail((960, 600))
        header.save(ROOT / 'miniprogram/assets/header.jpg', quality=78, optimize=True)
    current_files = {Path(value).name for value in copied.values()}
    for generated in destination.iterdir():
        if generated.is_file() and re.fullmatch(r'[a-f0-9]{16}\.jpg', generated.name) and generated.name not in current_files:
            generated.unlink()
    print(json.dumps(dict(site_id=boot['site']['id'], spots=len(boot['spots']),
                         routes=len(boot['routes']), images=len(copied),
                         bundled_bytes=sum(p.stat().st_size for p in destination.iterdir() if p.is_file()))))


if __name__ == '__main__':
    sync()
