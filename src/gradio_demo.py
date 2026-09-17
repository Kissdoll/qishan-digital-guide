import torch, uuid
import os, sys, shutil
from src.utils.preprocess import CropAndExtract
from src.test_audio2coeff import Audio2Coeff  
from src.facerender.animate import AnimateFromCoeff
from src.generate_batch import get_data
from src.generate_facerender_batch import get_facerender_data

from src.utils.init_path import init_path

from pydub import AudioSegment


def mp3_to_wav(mp3_filename,wav_filename,frame_rate):
    mp3_file = AudioSegment.from_file(file=mp3_filename)
    mp3_file.set_frame_rate(frame_rate).export(wav_filename,format="wav")


class SadTalker():

    def __init__(self, checkpoint_path='checkpoints', config_path='src/config',
                 lazy_load=False, preload=False):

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

        # 预处理缓存：{image_path: (first_coeff_path, crop_pic_path, crop_info)}
        self._preprocess_cache = {}

        if preload:
            print('[SadTalker] 启动时预加载模型...')
            self._sadtalker_paths = init_path(self.checkpoint_path, self.config_path,
                                               256, False, 'crop')
            self.audio_to_coeff = Audio2Coeff(self._sadtalker_paths, self.device)
            self.preprocess_model = CropAndExtract(self._sadtalker_paths, self.device)
            self.animate_from_coeff = AnimateFromCoeff(self._sadtalker_paths, self.device)
            print('[SadTalker] 模型预加载完成')

    def _ensure_models_loaded(self, size=256, preprocess='crop'):
        """确保模型已加载（如已预加载则复用）。"""
        paths = init_path(self.checkpoint_path, self.config_path, size, False, preprocess)
        if self.audio_to_coeff is None:
            self.audio_to_coeff = Audio2Coeff(paths, self.device)
        if self.preprocess_model is None:
            self.preprocess_model = CropAndExtract(paths, self.device)
        if self.animate_from_coeff is None:
            self.animate_from_coeff = AnimateFromCoeff(paths, self.device)
        self._sadtalker_paths = paths
      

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
        cache_key = os.path.abspath(pic_path) if os.path.exists(pic_path) else str(pic_path)
        if cache_key in self._preprocess_cache:
            print('[SadTalker] 使用缓存的预处理结果')
            first_coeff_path, crop_pic_path, crop_info = self._preprocess_cache[cache_key]
        else:
            first_frame_dir = os.path.join(save_dir, 'first_frame_dir')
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

    