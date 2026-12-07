"""
数字人形象管理 — 管理 avatars/ 目录中的预置形象。
"""

import os
import uuid
import shutil
from src.utils import live2d_avatars

# 必须 abspath。原来这里是带 '..' 的相对形态（'.../src/utils/../../avatars'），
# 能跑，但这些路径会被原样塞进 Gradio 组件的 value，而 Gradio 的
# Blocks.async_move_resource_to_block_cache() 会对每个文件路径调
# utils.abspath()。规范化一次，后面流出去的就都是干净路径。
AVATAR_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'avatars'))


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
    """上传新的数字人形象。成功返回 True，任何失败都返回 False（不抛异常）。

    调用方（app_sadtalker.py 的 _edit_avatar）是**先 add、成功了才删旧图**的，
    所以这里的 True 必须是硬保证 —— 一是不能有「新图没进来、旧图已经没了」的
    中间态，二是失败不能靠异常冒泡出去（那会变成 Gradio 的 500，用户只看到
    traceback，而旧图其实还在，提示却是崩了）。

    因此先写 .tmp 再 os.replace：同目录同卷，Windows 上是原子的。哪怕拷贝
    到一半失败（源文件被删、磁盘满、目标被占用），dest 也不会留下半截内容。
    """
    _ensure_dir()
    ext = os.path.splitext(file_path)[1].lower()
    if ext not in ('.png', '.jpg', '.jpeg'):
        return False
    safe_name = name.strip().replace('/', '_').replace('\\', '_')[:30]
    if live2d_avatars.is_live2d(safe_name):
        return False
    if not safe_name:
        safe_name = uuid.uuid4().hex[:8]
    dest = os.path.join(AVATAR_DIR, safe_name + ext)
    tmp = dest + '.tmp'
    try:
        shutil.copy2(file_path, tmp)
        os.replace(tmp, dest)
    except OSError:
        # 源文件不存在/读不了、目标写不进去…… 清掉半截的临时文件再报 False。
        # .tmp 后缀不在 list_avatars 的白名单里，就算没清掉也不会被当成形象。
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False
    return True


def delete_avatar(name: str):
    """删除指定名称的数字人形象"""
    _ensure_dir()
    for f in os.listdir(AVATAR_DIR):
        base = os.path.splitext(f)[0]
        if base == name:
            os.remove(os.path.join(AVATAR_DIR, f))
            return True
    return False


def rename_avatar(old_name: str, new_name: str) -> bool:
    """重命名"""
    _ensure_dir()
    for f in os.listdir(AVATAR_DIR):
        base, ext = os.path.splitext(f)
        if base == old_name:
            safe_new = new_name.strip().replace('/', '_').replace('\\', '_')[:30]
            if live2d_avatars.is_live2d(safe_new):
                return False
            old_p = os.path.join(AVATAR_DIR, f)
            new_p = os.path.join(AVATAR_DIR, safe_new + ext)
            os.rename(old_p, new_p)
            from src.utils.avatar_voices import rename_config
            rename_config(old_name, safe_new)
            return True
    return False


def get_avatar_path(name: str):
    """根据名称获取完整路径；找不到返回 None。

    ⚠️ 找不到时**必须返回 None，绝不能返回 ''**。2026-09-18 查了很久的一个 bug：

    这个返回值会直接进 gr.Image（app_sadtalker.py 的「切换形象时更新预览」）。
    Gradio 的 FileData 会把 '' 当成一个合法的文件路径，postprocess 之后走到
    Blocks.async_move_resource_to_block_cache()，那里对路径调 utils.abspath('')，
    解析出来是**当前工作目录**——也就是项目根目录 SadTalker\\。接着
    processing_utils.hash_file() 用 open(那个目录, 'rb') 去读，Windows 抛
    PermissionError [Errno 13] Permission denied（Linux 上是 IsADirectoryError），
    而那一层只 catch FileNotFoundError，于是整个请求 500。

    报错信息是「Permission denied: ...\\SadTalker」，看起来像目录权限问题，
    实际原因只是这里少返回了一个 None。改成 None 后 Gradio 会直接跳过该组件
    的文件缓存，什么都不做。
    """
    if not name:
        return None
    _ensure_dir()
    for f in os.listdir(AVATAR_DIR):
        if os.path.splitext(f)[0] == name:
            return os.path.join(AVATAR_DIR, f)
    return None
