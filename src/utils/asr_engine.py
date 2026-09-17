"""
语音识别引擎 — 阿里云 DashScope Paraformer 实时识别（无需 HuggingFace / 本地模型）

管线:  语音输入 → DashScope Recognition API（WebSocket）→ 文本预处理 → LLM
       纯文本 → 直通
"""

import os
import re
import wave
from typing import Optional


# ---------- DashScope ASR 配置 ----------
ASR_MODEL = "paraformer-realtime-v2"  # Recognition API 用实时模型，非 Transcription 的文件模型


def _get_dashscope_key():
    """获取 DashScope API Key，复用 LLM 的环境变量"""
    key = os.environ.get("DASHSCOPE_API_KEY", "")
    if not key:
        raise RuntimeError(
            "未配置 DashScope API Key。"
            "请执行：set DASHSCOPE_API_KEY=sk-xxx"
        )
    return key


def _detect_audio_info(audio_path: str):
    """检测音频文件的格式和采样率"""
    fmt = "wav"
    sr = 16000
    try:
        with wave.open(audio_path, "rb") as wf:
            sr = wf.getframerate()
            fmt = "wav"
    except Exception:
        pass  # 回退到默认值
    return fmt, sr


# ---------- 文本预处理管道 ----------
def _preprocess(text: str) -> str:
    """清洗 ASR 输出：去除冗余填充、修正标点、统一格式"""
    text = text.strip()
    # 移除重复的填充词
    text = re.sub(r'\b(嗯|啊|呃|那个|这个)\b', '', text)
    # 合并多余空格
    text = re.sub(r'\s+', ' ', text)
    # 补全中文句号
    if text and text[-1] not in '。！？.!?…':
        text += '。'
    return text


# ---------- UIR：统一意图表示 ----------
UIR_SYSTEM_PROMPT = """你是一个景区导游助手。无论用户输入来自语音还是文字，请：
1. 忽略口语中的填充词和重复
2. 提取核心问题意图
3. 用简洁中文回答（50字以内）"""


def transcribe(audio_path: str) -> str:
    """将音频文件转录为文本，经预处理后返回。使用 DashScope Recognition（WebSocket）。

    关键：Recognition.call() 原生支持本地文件路径，无需上传 OSS。
    """
    if not audio_path or not os.path.exists(audio_path):
        return ""

    try:
        import dashscope
        from dashscope.audio.asr import Recognition, RecognitionCallback
    except ImportError:
        print("[ASR] dashscope 未安装，无法使用语音识别")
        return ""

    try:
        api_key = _get_dashscope_key()
        dashscope.api_key = api_key

        # 检测音频参数
        audio_fmt, sample_rate = _detect_audio_info(audio_path)
        file_size = os.path.getsize(audio_path)
        print(f"[ASR] 音频: {file_size / 1024:.0f} KB, {audio_fmt}, {sample_rate} Hz → Paraformer...")

        # Recognition 原生支持本地文件，通过 WebSocket 流式传输
        recognizer = Recognition(
            model=ASR_MODEL,
            callback=RecognitionCallback(),  # call() 同步模式不需要实际回调
            format=audio_fmt,
            sample_rate=sample_rate,
        )
        result = recognizer.call(file=audio_path)

        if result.status_code == 200:
            sentence = result.get_sentence()
            if sentence:
                # sentence 可能是 dict（单句）或 list（多句）
                if isinstance(sentence, list):
                    text = " ".join([s.get("text", "") for s in sentence if s.get("text")])
                elif isinstance(sentence, dict):
                    text = sentence.get("text", "")
                else:
                    text = str(sentence) if sentence else ""
                if text:
                    print(f"[ASR] 识别结果: {text[:50]}...")
                    return _preprocess(text)
            print("[ASR] 未检测到语音")
            return ""
        else:
            print(f"[ASR] API 返回错误: {result.status_code} {result.message}")
            return ""

    except Exception as e:
        print(f"[ASR] 转录失败: {e}")
        return ""


def transcribe_and_format(audio_path: str) -> Optional[str]:
    """转录 + 预处理 + UIR 格式化"""
    text = transcribe(audio_path)
    if not text:
        return None
    return text


def get_uir_system_prompt() -> str:
    return UIR_SYSTEM_PROMPT
