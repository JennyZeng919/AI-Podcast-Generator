# pip install google-genai
# 用法：
#   python geminiTTS.py
#   python geminiTTS.py <input_txt> <output_wav> [voice_name]
# 例子：
#   python geminiTTS.py podcast_10min.txt out.wav Leda

import os
import sys
import wave
import base64
from typing import List

# ========= 1) 在这里写入你的 API Key（优先使用这个；留空则回退到环境变量） =========
API_KEY_HARDCODED = "AIzaSyB4Adc0uB0nqGmFAYmqteGpU2zg4SVaQp8"  # 比如 "AIzaSy........" 仅限个人本机使用；谨慎别上传到仓库
# ============================================================================

# TTS 输出参数（Gemini 2.5 TTS 默认：24kHz/16bit/单声道）
SAMPLE_RATE = 24000
CHANNELS = 1
SAMPLE_WIDTH = 2  # 16-bit PCM

# 模型与默认声音
MODEL_NAME = "gemini-2.5-flash-preview-tts"
DEFAULT_VOICE = "Leda"

# -------- 依赖检查并导入 google-genai ----------
try:
    from google import genai
    from google.genai import types
except ImportError:
    print("缺少依赖：google-genai\n请先安装：pip install google-genai")
    sys.exit(1)


def load_text(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read().strip()


def split_into_chunks(text: str, max_chars: int = 4000) -> List[str]:
    """
    简单的按段落优先的分块策略，超长再硬切。
    这样更稳、更容易恢复出自然的停顿。
    """
    if len(text) <= max_chars:
        return [text]

    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    chunks, current = [], ""

    for p in paragraphs:
        if len(current) + len(p) + 1 <= max_chars:
            current = (current + "\n" + p).strip()
        else:
            if current:
                chunks.append(current)
            if len(p) > max_chars:
                # 单段过长，硬切
                start = 0
                while start < len(p):
                    chunks.append(p[start:start + max_chars])
                    start += max_chars
                current = ""
            else:
                current = p
    if current:
        chunks.append(current)
    return chunks


def decode_audio_part(data) -> bytes:
    """
    兼容两种返回：
    - 原始 PCM 字节
    - base64 编码字符串
    也兼容直接返回完整 WAV（以 RIFF 开头）
    """
    # 统一转 bytes
    if isinstance(data, str):
        raw = data.encode("utf-8", errors="ignore")
    else:
        raw = bytes(data)

    # 尝试当作 base64 解码（validate=True 能过滤掉非标准 base64）
    try:
        decoded = base64.b64decode(raw, validate=True)
        # 如果解码成功且明显更像二进制，就用解码后的
        if decoded and len(decoded) > 0:
            return decoded
        return raw
    except Exception:
        return raw


def write_pcm_as_wav(filename: str, pcm_list: List[bytes]):
    """把多段 PCM 拼接成一个 WAV 文件"""
    with wave.open(filename, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        for pcm in pcm_list:
            wf.writeframes(pcm)


def synthesize_chunk(ai_client, text: str, voice_name: str) -> bytes:
    """
    调用 Gemini 2.5 TTS，返回音频二进制（原始 PCM 或 WAV）。
    """
    resp = ai_client.models.generate_content(
        model=MODEL_NAME,
        contents=text,
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=voice_name
                    )
                )
            ),
        ),
    )
    part = resp.candidates[0].content.parts[0]

    # 优先 inline_data；如返回的是 file_data/url，可自行扩展下载
    if hasattr(part, "inline_data") and part.inline_data and part.inline_data.data:
        blob = decode_audio_part(part.inline_data.data)
        return blob
    else:
        raise RuntimeError("TTS 返回数据为空或不支持的格式（非 inline_data）。")


def main():
    # -------- 参数与默认值 --------
    if len(sys.argv) == 1:
        input_txt = "/Users/vgtbdgxt/Pod/Gemini/podcast_1min.txt"
        output_wav = "out.wav"
        voice_name = DEFAULT_VOICE
        print(f"[提示] 未传参，使用默认：input='{input_txt}', output='{output_wav}', voice='{voice_name}'")
    else:
        if len(sys.argv) < 3:
            print("Usage: python geminiTTS.py <input_txt> <output_wav> [voice_name]")
            print("Example: python geminiTTS.py podcast_10min.txt out.wav Leda")
            sys.exit(1)
        input_txt = sys.argv[1]
        output_wav = sys.argv[2]
        voice_name = sys.argv[3] if len(sys.argv) >= 4 else DEFAULT_VOICE

    # -------- 读取 API Key（优先用硬编码，其次环境变量） --------
    api_key = API_KEY_HARDCODED or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        print("缺少 API Key：请在代码顶部 API_KEY_HARDCODED 写入，或设置环境变量 GOOGLE_API_KEY")
        sys.exit(1)

    # -------- 初始化客户端 --------
    ai = genai.Client(api_key=api_key)

    # -------- 读取文本与分块 --------
    if not os.path.exists(input_txt):
        print(f"找不到输入文件：{input_txt}")
        sys.exit(1)

    script = load_text(input_txt)
    if not script:
        print("输入文本为空。")
        sys.exit(1)

    chunks = split_into_chunks(script, max_chars=4000)
    print(f"[TTS] Model={MODEL_NAME}  Voice={voice_name}  Chunks={len(chunks)}")

    # -------- 合成并拼接 --------
    pcm_parts: List[bytes] = []
    for idx, ch in enumerate(chunks, 1):
        print(f"[TTS] 合成分块 {idx}/{len(chunks)} (chars={len(ch)})...")
        blob = synthesize_chunk(ai, ch, voice_name)

        # 如果服务直接返回了完整 WAV（以 RIFF 开头），需要去掉 WAV 头只取数据区，以便拼接
        if blob[:4] == b"RIFF":
            # 简单解析：跳过 44 字节 WAV 头（常见 PCM WAV 头长度为 44）
            # 更严谨可用 wave 模块读帧再拿数据，这里做轻量处理
            # 保险起见用 wave 模块提取
            import io
            with wave.open(io.BytesIO(blob), "rb") as r:
                if r.getnchannels() != CHANNELS or r.getsampwidth() != SAMPLE_WIDTH or r.getframerate() != SAMPLE_RATE:
                    raise RuntimeError(
                        f"WAV 头参数不匹配（期望 {CHANNELS}ch/{SAMPLE_WIDTH*8}bit/{SAMPLE_RATE}Hz，"
                        f"实际 {r.getnchannels()}ch/{r.getsampwidth()*8}bit/{r.getframerate()}Hz）"
                    )
                frames = r.readframes(r.getnframes())
                pcm_parts.append(frames)
        else:
            # 认为是原始 PCM（L16 24kHz 单声道）
            pcm_parts.append(blob)

    # -------- 写出一个统一的 WAV 文件 --------
    write_pcm_as_wav(output_wav, pcm_parts)
    print(f"[OK] 已保存：{output_wav}")


if __name__ == "__main__":
    main()
