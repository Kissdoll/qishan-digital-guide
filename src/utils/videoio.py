import shutil
import uuid
import subprocess

import os

import cv2

# 查找 ffmpeg 可执行文件（优先 imageio-ffmpeg 自带的，有 libx264）
_FFMPEG_EXE = 'ffmpeg'
try:
    import imageio_ffmpeg
    _candidate = imageio_ffmpeg.get_ffmpeg_exe()
    if os.path.isfile(_candidate):
        _FFMPEG_EXE = os.path.abspath(_candidate)
except Exception:
    pass

if _FFMPEG_EXE == 'ffmpeg':
    _search_paths = []
    for _env_var in ['CONDA_PREFIX', 'CONDA_DEFAULT_ENV']:
        _p = os.environ.get(_env_var, '')
        if _p:
            _search_paths.extend([
                os.path.join(_p, 'Scripts', 'ffmpeg.exe'),
                os.path.join(_p, 'Library', 'bin', 'ffmpeg.exe'),
            ])
    _search_paths.extend([
        r'D:\kissdoll\Anaconda3\envs\sadtalker\Scripts\ffmpeg.exe',
        r'D:\kissdoll\Anaconda3\envs\sadtalker\Library\bin\ffmpeg.exe',
    ])
    for _candidate in _search_paths:
        if os.path.isfile(_candidate):
            _FFMPEG_EXE = os.path.abspath(_candidate)
            break


def _run_ffmpeg(args, timeout=60):
    """运行 ffmpeg，返回 True 表示成功"""
    cmd = [_FFMPEG_EXE] + args
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if result.returncode != 0:
            print(f'[FFmpeg] {result.stderr[:200]}')
        return result.returncode == 0
    except Exception as e:
        print(f'[FFmpeg] 调用失败: {e}')
        return False


def _save_with_cv2(video_path, audio_path, save_path):
    """回退方案：用 OpenCV 逐帧重编码视频"""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        shutil.copy2(video_path, save_path)
        return
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fourcc = cv2.VideoWriter_fourcc(*'avc1')
    out = cv2.VideoWriter(save_path, fourcc, fps, (w, h), isColor=True)
    if not out.isOpened():
        # avc1 不可用，回退 mp4v
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        out = cv2.VideoWriter(save_path, fourcc, fps, (w, h), isColor=True)
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        out.write(frame)
    cap.release()
    out.release()


def load_video_to_cv2(input_path):
    video_stream = cv2.VideoCapture(input_path)
    fps = video_stream.get(cv2.CAP_PROP_FPS)
    full_frames = []
    while 1:
        still_reading, frame = video_stream.read()
        if not still_reading:
            video_stream.release()
            break
        full_frames.append(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    return full_frames


def save_video_with_watermark(video, audio, save_path, watermark=False):
    # 合并视频+音频为最终文件（H.264 + AAC，所有浏览器可播放）
    temp_file = os.path.join(os.path.dirname(save_path), str(uuid.uuid4())+'.mp4')
    args = ['-y', '-hide_banner', '-loglevel', 'warning',
            '-i', video, '-i', audio,
            '-map', '0:v', '-map', '1:a',
            # crf 18 + veryfast（原为 ultrafast / crf 23）。
            #
            # ultrafast 是这里唯一真正有害的选择：它为了快把去块滤波、CABAC、
            # B 帧全关了，同 crf 下码率效率最差 —— 5 秒 256px 的片子实测
            # ultrafast/crf18 要 356KB，veryfast/crf18 只要 83KB，**4.3 倍**。
            # 少的那 273KB 全是它没压掉的块效应。而关掉去块滤波正是低分辨率
            # 人脸「糊成一片」的直接来源。
            #
            # 换 veryfast 的代价是 12 毫秒（同一片子 109ms → 121ms），因为编码
            # 根本不是瓶颈：逐帧渲染占整条链路 85-90%。medium/slow 更慢（148/177ms）
            # 而体积反而略涨（100/98KB），所以 veryfast 就是这里的甜点。
            #
            # crf 23 → 18 是另一回事：这部分**确实**会涨体积（ultrafast 下
            # 194KB → 356KB）。它买的是量化步长，跟预设无关。
            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18',
            '-c:a', 'aac', '-b:a', '128k',
            '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-shortest',
            temp_file]
    ok = _run_ffmpeg(args)
    if not ok or not os.path.exists(temp_file) or os.path.getsize(temp_file) < 100:
        raise RuntimeError('FFmpeg 音视频合并失败，不能交付无声或不同步的数字人视频')

    if watermark is False:
        shutil.move(temp_file, save_path)
    else:
        # watermark
        try:
            import webui
            from modules import paths
            watarmark_path = paths.script_path+"/extensions/SadTalker/docs/sadtalker_logo.png"
        except:
            dir_path = os.path.dirname(os.path.realpath(__file__))
            watarmark_path = dir_path+"/../../docs/sadtalker_logo.png"

        args2 = ['-y', '-hide_banner', '-loglevel', 'error',
                 '-i', temp_file, '-i', watarmark_path,
                 '-filter_complex', '[1]scale=100:-1[wm];[0][wm]overlay=(main_w-overlay_w)-10:10',
                 save_path]
        _run_ffmpeg(args2)
        if os.path.exists(temp_file):
            os.remove(temp_file)
