"""Live2D identities shared by user preferences, rendering and voice management."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = ROOT / 'assets/live2d/models'
DEFAULT = '导游小灵（Live2D 实时）'
CHITOSE = '千岁（Live2D 实时）'
LEGACY_JIN = 'Jin（Live2D 实时）'
AVATARS = {
    DEFAULT: dict(model='Hiyori', label='导游小灵', gender='女声', poster='xiaoling-call.png'),
    CHITOSE: dict(model='Chitose', label='千岁', gender='男声', poster='chitose-call.png'),
}


def names():
    return [name for name, spec in AVATARS.items()
            if (MODELS_DIR / spec['model'] / (spec['model'] + '.model3.json')).is_file()]


def canonical_name(name):
    return CHITOSE if name == LEGACY_JIN else name


def is_live2d(name):
    return canonical_name(name) in AVATARS


def previews():
    return [(str(ROOT / 'miniprogram/assets/guide' / AVATARS[name]['poster']), name)
            for name in names()]
