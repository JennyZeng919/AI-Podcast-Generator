# dual_tts.py — 缓存 + 限速退避 + 自动提速1.3x/+6dB
# 用法：
#   python3 dual_tts.py podcast_5min.txt out_dual.wav leda zephyr

import os, sys, wave, base64, time, json
from io import BytesIO
from typing import List, Tuple
from pydub import AudioSegment
from pydub.effects import speedup

# ===== API Key（推荐用环境变量）=====
HARDCODED_API_KEY = "AIzaSyB4Adc0uB0nqGmFAYmqteGpU2zg4SVaQp8"  # 临时可填 "AIza..."；长期建议留空，使用环境变量 GOOGLE_API_KEY
# ===================================

SAMPLE_RATE  = 24000
CHANNELS     = 1
SAMPLE_WIDTH = 2
# 两个模型交替用，降低“每模型每分钟”限速触发概率
MODEL_A = "gemini-2.5-flash-preview-tts"
MODEL_B = "gemini-2.5-flash-preview-tts"


# free tier 常见 3 req/min/模型，这里每次请求后主动sleep，叠加退避
BASE_SLEEP = 25  # 每次成功请求后的基本间隔（秒）
MAX_RETRIES = 6  # 单次调用的最大重试次数
CACHE_DIR = "cache_tts"

# ---- 依赖 ----
try:
    from google import genai
    from google.genai import types
    from google.genai.errors import ClientError
except ImportError:
    print("缺少依赖：google-genai  →  python3 -m pip install google-genai")
    sys.exit(1)

# 尝试绑定 ffmpeg（pydub 需要；没有也能处理 L16/WAV）
try:
    from imageio_ffmpeg import get_ffmpeg_exe
    AudioSegment.converter = get_ffmpeg_exe()
except Exception:
    pass


def parse_dialogue_lines(path: str) -> List[Tuple[str, str]]:
    items = []
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = (raw or "").strip()
            if not line:
                continue
            if line.startswith("Alex:"):
                items.append(("Alex", line[5:].strip()))
            elif line.startswith("Jamie:"):
                items.append(("Jamie", line[6:].strip()))
            else:
                items.append(("NARRATOR", line))
    return items


def silence_pcm_ms(ms: int) -> bytes:
    total_samples = int(SAMPLE_RATE * ms / 1000)
    return b"\x00" * (total_samples * SAMPLE_WIDTH * CHANNELS)


def decode_audio_part(data) -> bytes:
    if isinstance(data, str):
        raw = data.encode("utf-8", errors="ignore")
    else:
        raw = bytes(data)
    try:
        dec = base64.b64decode(raw, validate=True)
        return dec or raw
    except Exception:
        return raw


def choose_model(turn_idx: int) -> str:
    return MODEL_A  # 固定用 preview-tts，避免 404



def synthesize_text(client, model_name: str, text: str, voice_name: str) -> Tuple[bytes, str]:
    """
    返回 (blob, mime)。命中429时读取服务端 RetryInfo 的秒数退避；没有就指数退避。
    """
    last_exc = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=text,
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                        )
                    ),
                ),
            )
            part = resp.candidates[0].content.parts[0]
            mime = getattr(getattr(part, "inline_data", None), "mime_type", None)
            print(f"[debug] model={model_name} mime={mime}")
            if hasattr(part, "inline_data") and part.inline_data and part.inline_data.data:
                blob = decode_audio_part(part.inline_data.data)
                return blob, (mime or "")
            raise RuntimeError("TTS 返回为空或不支持的格式（非 inline_data）")
        except ClientError as e:
            last_exc = e
            # 解析 429 的 retryDelay（如果服务端给了）
            try:
                detail = e.args[0] if e.args else ""
                # e.response_json 里通常有 details，找 RetryInfo
                resp_json = getattr(e, "response_json", None)
                delay_sec = None
                if resp_json and "error" in resp_json:
                    for d in resp_json["error"].get("details", []):
                        if d.get("@type","").endswith("RetryInfo"):
                            rd = d.get("retryDelay", "0s").rstrip("s")
                            delay_sec = int(float(rd))
                            break
                # 没有明确 retryDelay，用指数退避
                if delay_sec is None:
                    delay_sec = BASE_SLEEP + (attempt * 10)
                print(f"[warn] 429/配额受限：等待 {delay_sec}s 后重试 ({attempt}/{MAX_RETRIES})")
                time.sleep(delay_sec)
                continue
            except Exception:
                # 兜底退避
                delay_sec = BASE_SLEEP + (attempt * 10)
                print(f"[warn] 受限或错误：等待 {delay_sec}s 后重试 ({attempt}/{MAX_RETRIES})")
                time.sleep(delay_sec)
                continue
    # 重试仍失败
    raise last_exc if last_exc else RuntimeError("TTS 重试失败")


def to_pcm_24k16_mono(blob: bytes, mime: str) -> bytes:
    m = (mime or "").lower()
    if "l16" in m or "pcm" in m or "audio/raw" in m:
        return blob
    if blob[:4] == b"RIFF" or "wav" in m:
        seg = AudioSegment.from_wav(BytesIO(blob))
    else:
        fmt = None
        if "mpeg" in m or "mp3" in m: fmt = "mp3"
        elif "ogg" in m or "opus" in m: fmt = "ogg"
        seg = AudioSegment.from_file(BytesIO(blob), format=fmt)
    seg = seg.set_frame_rate(SAMPLE_RATE).set_channels(CHANNELS).set_sample_width(SAMPLE_WIDTH)
    return seg.raw_data


def write_pcm_as_wav(filename: str, pcm_list: List[bytes]):
    with wave.open(filename, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        for pcm in pcm_list:
            wf.writeframes(pcm)


def cache_path(turn_idx: int, speaker: str) -> str:
    os.makedirs(CACHE_DIR, exist_ok=True)
    return os.path.join(CACHE_DIR, f"turn_{turn_idx:03d}_{speaker}.wav")


def save_turn_cache(turn_idx: int, speaker: str, pcm: bytes):
    path = cache_path(turn_idx, speaker)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)
    return path


def load_turn_cache(turn_idx: int, speaker: str) -> bytes:
    path = cache_path(turn_idx, speaker)
    if os.path.exists(path):
        with wave.open(path, "rb") as wf:
            return wf.readframes(wf.getnframes())
    return b""


def main():
    if len(sys.argv) < 2:
        print("用法：python3 dual_tts.py <input_txt> [output_wav] [voice_alex] [voice_jamie]")
        sys.exit(1)

    input_txt  = sys.argv[1]
    output_wav = sys.argv[2] if len(sys.argv) >= 3 else "out_dual.wav"
    voice_alex = sys.argv[3] if len(sys.argv) >= 4 else "leda"
    voice_jamie= sys.argv[4] if len(sys.argv) >= 5 else "zephyr"

    if not os.path.exists(input_txt):
        print(f"[错误] 找不到输入文件：{input_txt}")
        sys.exit(1)

    api_key = HARDCODED_API_KEY or os.getenv("GOOGLE_API_KEY", "")
    if not api_key.startswith("AIza"):
        print("[错误] 未读取到有效 GOOGLE_API_KEY。")
        sys.exit(1)

    client = genai.Client(api_key=api_key)
    turns = parse_dialogue_lines(input_txt)
    if not turns:
        print("[错误] 文本为空或格式不对（需要 Alex:/Jamie: 前缀）")
        sys.exit(1)

    print(f"[TTS] 轮数：{len(turns)}  Alex={voice_alex}  Jamie={voice_jamie}")
    pcm_parts: List[bytes] = []

    for idx, (speaker, text) in enumerate(turns, 1):
        if text.startswith("[") and text.endswith("]"):
            pcm_parts.append(silence_pcm_ms(400))
            continue

        voice = voice_alex if speaker in ("Alex", "NARRATOR") else voice_jamie
        model = choose_model(idx)
        print(f"[TTS] {idx}/{len(turns)}  speaker={speaker}  voice={voice}  model={model}")

        cached = load_turn_cache(idx, speaker)
        if cached:
            print(f"[cache] 命中：turn {idx}")
            pcm = cached
        else:
            blob, mime = synthesize_text(client, model, text, voice)
            pcm = to_pcm_24k16_mono(blob, mime)
            save_turn_cache(idx, speaker, pcm)
            # 成功一次后，基础等待，避免踩秒级限速
            time.sleep(BASE_SLEEP)

        pcm_parts.append(pcm)
        pcm_parts.append(silence_pcm_ms(250))

    write_pcm_as_wav(output_wav, pcm_parts)
    print(f"[OK] 原始文件已保存：{output_wav}")

    # ===== 自动提速 1.3x + 增音 6dB =====
    print("[post] 生成提速版 (1.3x) + 增音 (+6dB)…")
    seg = AudioSegment.from_wav(output_wav)
    seg = speedup(seg, playback_speed=1.15)
    seg += 6  # dB
    fast_path = output_wav.replace(".wav", "_fast.wav")
    seg.export(fast_path, format="wav")
    print(f"[OK] 提速版已保存：{fast_path}")
    print(f"[info] 分段缓存目录：./{CACHE_DIR}/  （需要重跑请删除该目录）")


if __name__ == "__main__":
    main()
