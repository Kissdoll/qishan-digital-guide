"""
数字人形象管理 — 管理 avatars/ 目录中的预置形象。
"""

import os
import uuid
import shutil

AVATAR_DIR = os.path.join(os.path.dirname(__file__), '..', '..', 'avatars')


def _ensure_dir():
    os.makedirs(AVATAR_DIR, exist_ok=True)


def list_avatars():
    """返回所有可用的数字人形象列表 [(name, path), ...]"""
    _ensure_dir()
    result = []
    for f in sorted(os.listdir(AVATAR_DIR)):
        if f.lower().endswith(('.png', '.jpg', '.jpeg')):
            name = os.path.splitext(f)[0]
            path = os.path.join(AVATAR_DIR, f)
            result.append((name, path))
    return result


def add_avatar(name: str, file_path: str) -> bool:
    """上传新的数字人形象"""
    _ensure_dir()
    ext = os.path.splitext(file_path)[1].lower()
    if ext not in ('.png', '.jpg', '.jpeg'):
        return False
    safe_name = name.strip().replace('/', '_').replace('\\', '_')[:30]
    if not safe_name:
        safe_name = uuid.uuid4().hex[:8]
    dest = os.path.join(AVATAR_DIR, safe_name + ext)
    shutil.copy2(file_path, dest)
    return True


def delete_avatar(name: str):
    """删除指定名称的数字人形象"""
    for f in os.listdir(AVATAR_DIR):
        base = os.path.splitext(f)[0]
        if base == name:
            os.remove(os.path.join(AVATAR_DIR, f))
            return True
    return False


def rename_avatar(old_name: str, new_name: str) -> bool:
    """重命名"""
    for f in os.listdir(AVATAR_DIR):
        base, ext = os.path.splitext(f)
        if base == old_name:
            safe_new = new_name.strip().replace('/', '_').replace('\\', '_')[:30]
            old_p = os.path.join(AVATAR_DIR, f)
            new_p = os.path.join(AVATAR_DIR, safe_new + ext)
            os.rename(old_p, new_p)
            return True
    return False


def get_avatar_path(name: str) -> str:
    """根据名称获取完整路径"""
    for f in os.listdir(AVATAR_DIR):
        if os.path.splitext(f)[0] == name:
            return os.path.join(AVATAR_DIR, f)
    return ''
