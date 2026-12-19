import asyncio
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple
import edge_tts

# Male anchor: hi-IN-MadhurNeural | Female anchor: hi-IN-SwaraNeural
DEFAULT_VOICE = os.getenv("TTS_VOICE", "hi-IN-MadhurNeural")
DEFAULT_RATE = os.getenv("TTS_RATE", "+5%")


def _run_cmd(cmd: List[str]) -> None:
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def get_audio_duration(audio_path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        text=True,
    ).strip()
    return float(out)


def _clean_for_tts(text: str) -> str:
    text = re.sub(r"[*_`#~]", " ", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


async def _synthesize_async(
    text: str,
    mp3_path: Path,
    voice: str,
    rate: str,
) -> List[Dict]:
    communicate = edge_tts.Communicate(
        text,
        voice,
        rate=rate,
        boundary="SentenceBoundary",
    )
    cues: List[Dict] = []
    with mp3_path.open("wb") as audio_file:
        async for chunk in communicate.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                audio_file.write(chunk["data"])
            elif ctype == "SentenceBoundary":
                # offset & duration are in 100-nanosecond ticks
                start = chunk["offset"] / 10_000_000.0
                dur = chunk["duration"] / 10_000_000.0
                cues.append(
                    {
                        "start": start,
                        "end": start + dur,
                        "text": chunk.get("text", "").strip(),
                    }
                )
    return cues


def _split_long_cue(cue: Dict, max_chars: int = 58) -> List[Dict]:
    """Splits long sentences proportionally by character count so captions stay readable."""
    text = cue["text"].strip()
    if len(text) <= max_chars:
        return [cue]

    words = text.split()
    parts: List[str] = []
    cur: List[str] = []
    cur_len = 0
    for w in words:
        add = len(w) + (1 if cur else 0)
        if cur and cur_len + add > max_chars:
            parts.append(" ".join(cur))
            cur = [w]
            cur_len = len(w)
        else:
            cur.append(w)
            cur_len += add
    if cur:
        parts.append(" ".join(cur))

    total_chars = max(1, sum(len(p) for p in parts))
    t0, t1 = cue["start"], cue["end"]
    span = max(0.2, t1 - t0)
    out = []
    acc = t0
    for i, p in enumerate(parts):
        share = span * (len(p) / total_chars)
        end = t1 if i == len(parts) - 1 else acc + share
        out.append({"start": acc, "end": end, "text": p})
        acc = end
    return out


def synthesize_segment(
    text: str,
    out_dir: Path,
    stem: str,
    voice: str = DEFAULT_VOICE,
    rate: str = DEFAULT_RATE,
    retries: int = 3,
) -> Dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    mp3_path = out_dir / f"{stem}.mp3"
    wav_path = out_dir / f"{stem}.wav"
    clean_text = _clean_for_tts(text)

    last_err = None
    cues: List[Dict] = []
    for attempt in range(1, retries + 1):
        try:
            cues = asyncio.run(_synthesize_async(clean_text, mp3_path, voice, rate))
            if mp3_path.exists() and mp3_path.stat().st_size > 1000:
                break
            raise RuntimeError("edge-tts returned an empty MP3 file.")
        except Exception as e:
            last_err = e
            print(f"[tts_engine] Attempt {attempt}/{retries} failed for {stem}: {e}")
            if attempt < retries:
                import time
                time.sleep(2 * attempt)
    else:
        raise RuntimeError(f"TTS failed for {stem}: {last_err}")

    # Convert to 16kHz mono PCM WAV for Rhubarb Lip Sync
    _run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(mp3_path),
            "-ar",
            "16000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(wav_path),
        ]
    )

    duration = get_audio_duration(wav_path)
    if not cues:
        cues = [{"start": 0.0, "end": duration, "text": clean_text}]

    return {
        "mp3": mp3_path,
        "wav": wav_path,
        "duration": duration,
        "cues": cues,
    }


def _fmt_ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _esc_ass(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")


def write_ass_subtitles(
    cues: List[Dict],
    ass_path: Path,
    width: int = 1920,
    height: int = 1080,
    is_short: bool = False,
) -> Path:
    font_size = 64 if is_short else 44
    margin_v = 560 if is_short else 118
    margin_lr = 70 if is_short else 210
    max_chars = 28 if is_short else 58

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Noto Sans Devanagari,{font_size},&H00FFFFFF,&H0000FFFF,&H00000000,&H99000000,1,0,0,0,100,100,0,0,1,3,1,2,{margin_lr},{margin_lr},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    for cue in cues:
        for chunk in _split_long_cue(cue, max_chars=max_chars):
            start = _fmt_ass_time(chunk["start"])
            end = _fmt_ass_time(chunk["end"])
            txt = _esc_ass(chunk["text"])
            lines.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{txt}\n")

    ass_path.write_text("".join(lines), encoding="utf-8")
    return ass_path
