"""调度图片独立存放；经会话授权读取后内嵌显示，不开放文件下载路径。"""
import base64
import io
import re
import uuid
from pathlib import Path

from PIL import Image, ImageOps
from src.utils import data_store as store, scenic_sites

MAX_IMAGES = 4
MAX_BYTES = 8 * 1024 * 1024


def prepare(paths):
    if len(paths or []) > MAX_IMAGES:
        raise ValueError('每条消息最多附带 4 张图片。')
    prepared = []
    for raw in paths or []:
        path = Path(raw)
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise ValueError('请选择有效图片，每张图片不能超过 8 MB。')
        try:
            with Image.open(path) as source:
                if source.width * source.height > 20_000_000:
                    raise ValueError('图片像素过大，请缩小至 2000 万像素以内。')
                image = ImageOps.exif_transpose(source).convert('RGB')
                image.thumbnail((1600, 1600))
                output = io.BytesIO()
                image.save(output, 'JPEG', quality=85)
                prepared.append((dict(id=uuid.uuid4().hex, width=image.width, height=image.height), output.getvalue()))
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValueError('图片无法读取，请选择 JPG、PNG 等有效图片。') from exc
    return prepared


def root():
    return scenic_sites.scoped_path(Path(store.DATA_DIR) / 'volunteer_images')


def save(prepared):
    folder = root()
    if prepared:
        folder.mkdir(parents=True, exist_ok=True)
    for metadata, data in prepared:
        (folder / (metadata['id'] + '.jpg')).write_bytes(data)
    return [metadata for metadata, _ in prepared]


def data_uri(metadata):
    image_id = str(metadata.get('id', ''))
    if not re.fullmatch(r'[a-f0-9]{32}', image_id):
        return ''
    path = root() / (image_id + '.jpg')
    try:
        return 'data:image/jpeg;base64,' + base64.b64encode(path.read_bytes()).decode('ascii')
    except OSError:
        return ''
