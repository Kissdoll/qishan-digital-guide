import torch, uuid
import os, sys, shutil, hashlib
from src.utils.preprocess import CropAndExtract
from src.test_audio2coeff import Audio2Coeff  
from src.facerender.animate import AnimateFromCoeff
from src.generate_batch import get_data
from src.generate_facerender_batch import get_facerender_data

from src.utils.init_path import init_path

from pydub import AudioSegment


def _image_content_key(path, chunk=1 << 20):
    """按图像的**内容**算缓存键，供预处理缓存使用。

    不能用路径：调用方每次传进来的形象图路径都不同（app 侧会先把它复制成
    %TEMP%\\sadtalker_chat_img_<uuid>.png），test() 自己还会把图 move 进带
    uuid 的 save_dir。按路径做键的结果就是缓存永远不命中 —— 这正是这个缓存
    一直是死代码的原因。
    也不能用 mtime：shutil.copy2 会保留 mtime，同名换脸时不会失效。
    """
    try:
        h = hashlib.sha256()
        with open(path, 'rb') as f:
            for block in iter(lambda: f.read(chunk), b''):
                h.update(block)
        return h.hexdigest()[:16]
    except OSError:
        # 读不到文件就退回路径做键：缓存退化成不命中，只是白算一次，不影响正确性。
        return 'path_' + hashlib.sha256(os.path.abspath(path).encode('utf-8')).hexdigest()[:16]


def mp3_to_wav(mp3_filename,wav_filename,frame_rate):
    mp3_file = AudioSegment.from_file(file=mp3_filename)
    mp3_file.set_frame_rate(frame_rate).export(wav_filename,format="wav")


class SadTalker():

    def __init__(self, checkpoint_path='checkpoints', config_path='src/config',
                 lazy_load=False, preload=False, size=256):

        # 自动检测 GPU 是否真正可用（conv2d 测试）
        device = "cpu"
        if torch.cuda.is_available():
            try:
                t = torch.zeros(1, 3, 64, 64).cuda()
                conv = torch.nn.Conv2d(3, 16, 3, padding=1).cuda()
                _ = conv(t)
                device = "cuda"
            except Exception:
                print(f'[SadTalker] GPU 检测到但卷积测试失败 (PyTorch {torch.__version__}), 使用 CPU')

        self.device = device

        os.environ['TORCH_HOME']= checkpoint_path

        self.checkpoint_path = checkpoint_path
        self.config_path = config_path

        # 模型引用（preload 时填充）
        self.audio_to_coeff = None
        self.preprocess_model = None
        self.animate_from_coeff = None
        self._sadtalker_paths = None

        # 当前这三套权重是按哪个 (size, preprocess) 建的。**必须记这个**，
        # 不能靠 `is None` 判断要不要重新加载 —— 见 _ensure_models_loaded。
        self._loaded = None

        # 预处理缓存：{image_path: (first_coeff_path, crop_pic_path, crop_info)}
        self._preprocess_cache = {}

        if preload:
            print(f'[SadTalker] 启动时预加载模型（size={size}）...')
            self._sadtalker_paths = init_path(self.checkpoint_path, self.config_path,
                                               size, False, 'crop')
            self.audio_to_coeff = Audio2Coeff(self._sadtalker_paths, self.device)
            self.preprocess_model = CropAndExtract(self._sadtalker_paths, self.device)
            self.animate_from_coeff = AnimateFromCoeff(self._sadtalker_paths, self.device)
            self._loaded = (size, 'crop')
            print(f'[SadTalker] 模型预加载完成  '
                  f'checkpoint={os.path.basename(self._sadtalker_paths["checkpoint"])}')

    def _ensure_models_loaded(self, size=256, preprocess='crop'):
        """确保**当前 size/preprocess** 对应的权重已加载，不一致就换掉。

        这里**不能**写成「三个模型只在 `is None` 时构造」。那样一来，启动时按 256
        预加载过之后，再传 size=512 会被静默忽略：权重还是 256 的，只是最后把输出
        `cv2.resize` 到 512 —— 又糊又慢，而且不报任何错。改 PRESET['size'] 却没
        生效，踩的就是这个坑。所以要显式记住 `_loaded` 并按它比对。

        换 size 是真的换一整套权重，旧的必须显式释放：8G 卡上两套并存会直接顶到
        显存上限（512 单独跑峰值已 3.38G）。
        """
        want = (size, preprocess)
        if self._loaded == want and self.audio_to_coeff is not None:
            return
        if self.audio_to_coeff is not None:
            print(f'[SadTalker] 分辨率/预处理 {self._loaded} → {want}，重新加载模型')
            del self.audio_to_coeff, self.preprocess_model, self.animate_from_coeff
            self.audio_to_coeff = None
            self.preprocess_model = None
            self.animate_from_coeff = None
            if self.device == 'cuda':
                torch.cuda.empty_cache()

        paths = init_path(self.checkpoint_path, self.config_path, size, False, preprocess)
        self.audio_to_coeff = Audio2Coeff(paths, self.device)
        self.preprocess_model = CropAndExtract(paths, self.device)
        self.animate_from_coeff = AnimateFromCoeff(paths, self.device)
        self._sadtalker_paths = paths
        self._loaded = want
        print(f'[SadTalker] 模型就绪  checkpoint={os.path.basename(paths["checkpoint"])}')
      

    def test(self, source_image, driven_audio, preprocess='crop',
        still_mode=False,  use_enhancer=False, batch_size=1, size=256,
        pose_style = 0, exp_scale=1.0,
        use_ref_video = False,
        ref_video = None,
        ref_info = None,
        use_idle_mode = False,
        length_of_audio = 0, use_blink=True,
        result_dir='./results/'):

        # 确保模型已加载（如已 preload 则跳过）
        self._ensure_models_loaded(size, preprocess)
        print(self._sadtalker_paths)

        time_tag = str(uuid.uuid4())
        save_dir = os.path.join(result_dir, time_tag)
        os.makedirs(save_dir, exist_ok=True)

        input_dir = os.path.join(save_dir, 'input')
        os.makedirs(input_dir, exist_ok=True)

        print(source_image)
        pic_path = os.path.join(input_dir, os.path.basename(source_image))
        shutil.move(source_image, input_dir)

        if driven_audio is not None and os.path.isfile(driven_audio):
            audio_path = os.path.join(input_dir, os.path.basename(driven_audio))

            if '.mp3' in audio_path:
                mp3_to_wav(driven_audio, audio_path.replace('.mp3', '.wav'), 16000)
                audio_path = audio_path.replace('.mp3', '.wav')
            else:
                shutil.move(driven_audio, input_dir)

        elif use_idle_mode:
            audio_path = os.path.join(input_dir, 'idlemode_'+str(length_of_audio)+'.wav')
            from pydub import AudioSegment
            one_sec_segment = AudioSegment.silent(duration=1000*length_of_audio)
            one_sec_segment.export(audio_path, format="wav")
        else:
            print(use_ref_video, ref_info)
            assert use_ref_video == True and ref_info == 'all'

        if use_ref_video and ref_info == 'all':
            ref_video_videoname = os.path.basename(ref_video)
            audio_path = os.path.join(save_dir, ref_video_videoname+'.wav')
            print('new audiopath:',audio_path)
            import subprocess
            subprocess.run(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
                           '-i', ref_video, audio_path], capture_output=True)

        os.makedirs(save_dir, exist_ok=True)

        # --- 预处理（带缓存）---
        # 键 = 图像内容 + preprocess + size。
        #  - 用内容而不是路径：pic_path 落在 save_dir/input/ 下，而 save_dir 带本次
        #    新生成的 uuid（见上面 time_tag），按路径做键永远命中不了。
        #  - 必须带上 preprocess 和 size：同一张图在 256 与 512 下裁出的区域不同，
        #    只按内容做键的话，改了分辨率会静默复用旧尺寸的裁切图。
        cache_key = '%s_%s_%d' % (_image_content_key(pic_path), preprocess, size)
        if cache_key in self._preprocess_cache:
            print('[SadTalker] 使用缓存的预处理结果')
            first_coeff_path, crop_pic_path, crop_info = self._preprocess_cache[cache_key]
        else:
            # 缓存产物必须落在**与本次调用无关**的目录里。留在 save_dir 下的话，
            # 下次调用换了 uuid 就找不到这些文件，缓存等于白做。
            first_frame_dir = os.path.join(os.path.abspath(result_dir),
                                           '_preprocess', cache_key, 'first_frame_dir')
            os.makedirs(first_frame_dir, exist_ok=True)
            first_coeff_path, crop_pic_path, crop_info = self.preprocess_model.generate(
                pic_path, first_frame_dir, preprocess, True, size)
            if first_coeff_path is not None:
                self._preprocess_cache[cache_key] = (first_coeff_path, crop_pic_path, crop_info)
                print('[SadTalker] 预处理结果已缓存')

        if first_coeff_path is None:
            raise AttributeError("No face is detected")

        if use_ref_video:
            print('using ref video for genreation')
            ref_video_videoname = os.path.splitext(os.path.split(ref_video)[-1])[0]
            ref_video_frame_dir = os.path.join(save_dir, ref_video_videoname)
            os.makedirs(ref_video_frame_dir, exist_ok=True)
            print('3DMM Extraction for the reference video providing pose')
            ref_video_coeff_path, _, _ =  self.preprocess_model.generate(ref_video, ref_video_frame_dir, preprocess, source_image_flag=False)
        else:
            ref_video_coeff_path = None

        if use_ref_video:
            if ref_info == 'pose':
                ref_pose_coeff_path = ref_video_coeff_path
                ref_eyeblink_coeff_path = None
            elif ref_info == 'blink':
                ref_pose_coeff_path = None
                ref_eyeblink_coeff_path = ref_video_coeff_path
            elif ref_info == 'pose+blink':
                ref_pose_coeff_path = ref_video_coeff_path
                ref_eyeblink_coeff_path = ref_video_coeff_path
            elif ref_info == 'all':
                ref_pose_coeff_path = None
                ref_eyeblink_coeff_path = None
            else:
                raise('error in refinfo')
        else:
            ref_pose_coeff_path = None
            ref_eyeblink_coeff_path = None

        #audio2ceoff
        if use_ref_video and ref_info == 'all':
            coeff_path = ref_video_coeff_path
        else:
            batch = get_data(first_coeff_path, audio_path, self.device, ref_eyeblink_coeff_path=ref_eyeblink_coeff_path, still=still_mode, idlemode=use_idle_mode, length_of_audio=length_of_audio, use_blink=use_blink)
            coeff_path = self.audio_to_coeff.generate(batch, save_dir, pose_style, ref_pose_coeff_path)

        #coeff2video
        data = get_facerender_data(coeff_path, crop_pic_path, first_coeff_path, audio_path, batch_size, still_mode=still_mode, preprocess=preprocess, size=size, expression_scale = exp_scale)
        # still_mode 下跳帧渲染（每 3 帧只渲 1 帧，其余复制，约 3x 提速）
        if still_mode:
            data['frame_skip'] = 3
        return_path = self.animate_from_coeff.generate(data, save_dir,  pic_path, crop_info, enhancer='gfpgan' if use_enhancer else None, preprocess=preprocess, img_size=size)
        video_name = data['video_name']
        print(f'The generated video is named {video_name} in {save_dir}')

        # 模型保持常驻，不卸载
        return return_path

    