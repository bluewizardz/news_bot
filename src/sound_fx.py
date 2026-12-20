import array
import math
import random
import wave
from pathlib import Path
from typing import List, Tuple

SR = 24000  # Clean, lightweight sample rate


def _write_wav(path: Path, samples: List[float]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = array.array("h")
    for x in samples:
        v = max(-1.0, min(1.0, x))
        pcm.append(int(v * 32767.0))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    return path


def _make_whoosh(duration: float = 0.36) -> List[float]:
    rng = random.Random(42)
    n = int(SR * duration)
    out = [0.0] * n
    lp = 0.0
    lp2 = 0.0
    for i in range(n):
        t = i / n
        env = math.sin(math.pi * t) ** 1.7
        # Sweep smoothing coefficient up then down for a velvety air whoosh
        cutoff = 0.03 + 0.22 * math.sin(math.pi * t)
        noise = rng.uniform(-1.0, 1.0)
        lp += cutoff * (noise - lp)
        lp2 += cutoff * (lp - lp2)
        out[i] = lp2 * env * 0.42
    return out


def _make_chime(duration: float = 0.85) -> List[float]:
    """Soft modern two-note editorial news sting (D5 -> A5)."""
    n = int(SR * duration)
    out = [0.0] * n
    notes = [(0.0, 587.33, 0.20), (0.14, 880.0, 0.16)]
    for start_s, freq, amp in notes:
        s0 = int(start_s * SR)
        for i in range(s0, n):
            dt = (i - s0) / SR
            attack = min(1.0, dt / 0.012)
            decay = math.exp(-dt * 4.8)
            tone = math.sin(2 * math.pi * freq * dt) + 0.25 * math.sin(2 * math.pi * freq * 2 * dt)
            out[i] += tone * attack * decay * amp
    return out


def _make_pop(duration: float = 0.09) -> List[float]:
    """Gentle minimalist pop when a diagram card appears."""
    n = int(SR * duration)
    out = [0.0] * n
    phase = 0.0
    for i in range(n):
        t = i / n
        dt = i / SR
        freq = 440.0 * (1.0 - 0.52 * t)
        phase += 2 * math.pi * freq / SR
        env = min(1.0, dt / 0.004) * math.exp(-dt * 38.0)
        out[i] = math.sin(phase) * env * 0.22
    return out


def generate_ambient_bed(out_wav: Path, duration: float = 16.0) -> Path:
    """Clean, subtle, seamlessly loopable editorial news pulse bed (100 BPM)."""
    n = int(SR * duration)
    out = [0.0] * n
    # Soft warm Fmaj7 / Dm ambient chord progression (4 sec each)
    chords = [
        (174.61, 220.00, 261.63),  # F3 A3 C4
        (146.83, 174.61, 220.00),  # D3 F3 A3
        (130.81, 164.81, 196.00),  # C3 E3 G3
        (146.83, 220.00, 261.63),  # D3 A3 C4
    ]
    beat_sec = 0.60  # 100 BPM subtle soft muted tick

    for i in range(n):
        t = i / SR
        ci = int(t // 4.0) % len(chords)
        ct = t % 4.0
        # Gentle crossfade envelope per chord
        env = min(1.0, ct / 0.35) * min(1.0, (4.0 - ct) / 0.35)
        pad = 0.0
        for f in chords[ci]:
            pad += math.sin(2 * math.pi * f * t)
        pad = (pad / 3.0) * (0.045 + 0.015 * env)

        # Very gentle muted newsroom pulse on beats
        bt = t % beat_sec
        pulse = math.sin(2 * math.pi * 110.0 * bt) * math.exp(-bt * 24.0) * 0.04
        sub_tick = math.sin(2 * math.pi * 900.0 * bt) * math.exp(-bt * 65.0) * 0.008

        # Smooth loop fade on edges
        edge = min(1.0, t / 0.25) * min(1.0, (duration - t) / 0.25)
        out[i] = (pad + pulse + sub_tick) * edge

    return _write_wav(out_wav, out)


def build_sfx_track(
    total_duration: float,
    events: List[Tuple[float, str]],
    out_wav: Path,
) -> Path:
    """
    Mixes timestamped SFX cues directly into a single WAV track.
    events: list of (timestamp_sec, kind) where kind in {"whoosh", "chime", "pop"}
    """
    n_total = max(1, int(round(total_duration * SR)))
    buf = [0.0] * n_total
    bank = {
        "whoosh": _make_whoosh(),
        "chime": _make_chime(),
        "pop": _make_pop(),
    }

    for ts, kind in events:
        clip = bank.get(kind)
        if not clip:
            continue
        start = int(max(0.0, ts) * SR)
        for j, s in enumerate(clip):
            pos = start + j
            if pos >= n_total:
                break
            buf[pos] += s

    return _write_wav(out_wav, buf)
