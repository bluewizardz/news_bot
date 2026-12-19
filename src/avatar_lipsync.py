import audioop
import json
import os
import random
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from PIL import Image

AVATAR_DIR = Path("assets/avatar")
MOUTH_KEYS = ("A", "B", "C", "D", "E", "F", "G", "H", "X")


def _find_rhubarb() -> Optional[str]:
    env_bin = os.getenv("RHUBARB_BIN", "").strip()
    if env_bin and Path(env_bin).exists():
        return env_bin
    found = shutil.which("rhubarb")
    if found:
        return found
    for candidate in ("/usr/local/bin/rhubarb", "rhubarb/rhubarb"):
        if Path(candidate).exists():
            return candidate
    return None


def _energy_fallback_cues(wav_path: Path, fps: int = 25) -> List[Dict]:
    """Simple amplitude-based lip-sync fallback if Rhubarb is unavailable."""
    cues: List[Dict] = []
    with wave.open(str(wav_path), "rb") as wf:
        rate = wf.getframerate()
        sampwidth = wf.getsampwidth()
        nch = wf.getnchannels()
        step_frames = max(1, rate // fps)
        idx = 0
        while True:
            raw = wf.readframes(step_frames)
            if not raw:
                break
            if nch > 1:
                raw = audioop.tomono(raw, sampwidth, 0.5, 0.5)
            rms = audioop.rms(raw, sampwidth)
            if rms < 450:
                m = "X"
            elif rms < 1600:
                m = "B"
            elif rms < 3400:
                m = "C"
            else:
                m = "D"
            cues.append({"start": idx / fps, "end": (idx + 1) / fps, "value": m})
            idx += 1
    return cues


def extract_mouth_cues(wav_path: Path, json_out: Path) -> List[Dict]:
    rhubarb = _find_rhubarb()
    if rhubarb:
        try:
            subprocess.run(
                [
                    rhubarb,
                    "-r",
                    "phonetic",
                    "-f",
                    "json",
                    "--quiet",
                    "-o",
                    str(json_out),
                    str(wav_path),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            data = json.loads(json_out.read_text(encoding="utf-8"))
            cues = data.get("mouthCues", [])
            if cues:
                return cues
        except Exception as e:
            print(f"[avatar_lipsync] Rhubarb failed ({e}), using audio-energy fallback.")
    else:
        print("[avatar_lipsync] Rhubarb binary not found, using audio-energy fallback.")
    return _energy_fallback_cues(wav_path)


def _load_layer(path: Path, target_size: Tuple[int, int]) -> Image.Image:
    img = Image.open(path).convert("RGBA")
    if img.size != target_size:
        print(f"[avatar_lipsync] Warning: resizing {path.name} from {img.size} to {target_size}")
        img = img.resize(target_size, Image.Resampling.LANCZOS)
    return img


def _build_state_cache(avatar_dir: Path) -> Tuple[Tuple[int, int], Dict[Tuple[str, bool], bytes]]:
    body_path = avatar_dir / "body.png"
    if not body_path.exists():
        raise FileNotFoundError(f"Missing avatar base layer: {body_path}")

    body = Image.open(body_path).convert("RGBA")
    size = body.size

    mouths: Dict[str, Image.Image] = {}
    for key in MOUTH_KEYS:
        p = avatar_dir / f"mouth_{key}.png"
        if p.exists():
            mouths[key] = _load_layer(p, size)

    if "A" not in mouths:
        raise FileNotFoundError(f"Missing required mouth layer: {avatar_dir / 'mouth_A.png'}")

    fallback_map = {
        "B": "A",
        "C": "B",
        "D": "C",
        "E": "F",
        "F": "A",
        "G": "B",
        "H": "C",
        "X": "A",
    }
    for key in MOUTH_KEYS:
        if key not in mouths:
            fb = fallback_map.get(key, "A")
            while fb not in mouths and fb != "A":
                fb = fallback_map.get(fb, "A")
            mouths[key] = mouths.get(fb, mouths["A"])

    # Support either blink.png or eyes_blink.png
    blink_path = avatar_dir / "blink.png"
    if not blink_path.exists():
        blink_path = avatar_dir / "eyes_blink.png"
    eyes_blink = _load_layer(blink_path, size) if blink_path.exists() else None

    cache: Dict[Tuple[str, bool], bytes] = {}
    for key, mouth_img in mouths.items():
        base = Image.alpha_composite(body, mouth_img)
        cache[(key, False)] = base.tobytes()
        if eyes_blink is not None:
            blinked = Image.alpha_composite(base, eyes_blink)
            cache[(key, True)] = blinked.tobytes()
        else:
            cache[(key, True)] = cache[(key, False)]

    return size, cache


def _build_blink_windows(duration: float, seed: int) -> List[Tuple[float, float]]:
    rng = random.Random(seed)
    windows: List[Tuple[float, float]] = []
    t = rng.uniform(1.2, 2.8)
    while t < duration - 0.3:
        windows.append((t, t + 0.16))
        t += rng.uniform(2.8, 4.9)
    return windows


def render_avatar_overlay(
    wav_path: Path,
    duration: float,
    out_mov: Path,
    avatar_dir: Path = AVATAR_DIR,
    fps: int = 25,
    render_size: Optional[int] = 540,
) -> Path:
    """
    Renders a transparent PNG-in-MOV overlay of your 2D avatar lip-synced to `wav_path`.
    Uses raw frame piping from pre-composited layer bytes (very fast on CPU).
    """
    out_mov.parent.mkdir(parents=True, exist_ok=True)
    cues_json = out_mov.with_suffix(".cues.json")
    err_log = out_mov.with_suffix(".ffmpeg.log")

    cues = extract_mouth_cues(wav_path, cues_json)
    (w, h), state_cache = _build_state_cache(avatar_dir)

    total_frames = max(1, int(round(duration * fps)))
    blinks = _build_blink_windows(duration, seed=hash(str(wav_path)) & 0xFFFF)

    vf_args: List[str] = []
    if render_size and max(w, h) > render_size:
        vf_args = ["-vf", f"scale={render_size}:-2"]

    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgba",
        "-s",
        f"{w}x{h}",
        "-r",
        str(fps),
        "-i",
        "-",
        *vf_args,
        "-c:v",
        "png",
        "-pix_fmt",
        "rgba",
        str(out_mov),
    ]

    with err_log.open("wb") as err_f:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err_f)
        cue_idx = 0
        blink_idx = 0
        n_cues = len(cues)
        n_blinks = len(blinks)

        try:
            assert proc.stdin is not None
            for frame in range(total_frames):
                t = frame / fps
                while cue_idx < n_cues and cues[cue_idx]["end"] <= t:
                    cue_idx += 1
                if cue_idx < n_cues and cues[cue_idx]["start"] <= t < cues[cue_idx]["end"]:
                    mouth = cues[cue_idx]["value"]
                    if mouth not in MOUTH_KEYS:
                        mouth = "A"
                else:
                    mouth = "X"

                while blink_idx < n_blinks and blinks[blink_idx][1] <= t:
                    blink_idx += 1
                is_blink = (
                    blink_idx < n_blinks
                    and blinks[blink_idx][0] <= t < blinks[blink_idx][1]
                )
                proc.stdin.write(state_cache[(mouth, is_blink)])
        except BrokenPipeError:
            pass
        finally:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()

        returncode = proc.wait()

    if returncode != 0:
        err_text = err_log.read_text(encoding="utf-8", errors="ignore")[-1500:]
        raise RuntimeError(f"FFmpeg avatar render failed:\n{err_text}")

    return out_mov
