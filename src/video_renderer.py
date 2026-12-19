import math
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from PIL import Image, ImageDraw

BG_MUSIC_PATH = Path("assets/bg_music.mp3")
AVATAR_DIR = Path("assets/avatar")
FPS = 25


def _run(cmd: List[str], cwd: Optional[Path] = None) -> None:
    proc = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        err = proc.stderr.decode(errors="ignore")[-1500:]
        raise RuntimeError(f"Command failed ({cmd[0]}):\n{err}")


def _fmt_ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _esc_ass(text: str) -> str:
    return (
        (text or "")
        .replace("\\", "\\\\")
        .replace("{", "(")
        .replace("}", ")")
        .replace("\n", " ")
        .strip()
    )


def _split_caption(text: str, max_chars: int) -> List[str]:
    text = text.strip()
    if len(text) <= max_chars:
        return [text]
    words = text.split()
    lines, cur, cur_len = [], [], 0
    for w in words:
        add = len(w) + (1 if cur else 0)
        if cur and cur_len + add > max_chars:
            lines.append(" ".join(cur))
            cur, cur_len = [w], len(w)
        else:
            cur.append(w)
            cur_len += add
    if cur:
        lines.append(" ".join(cur))
    return lines


def _make_gradient_png(path: Path, width: int, height: int) -> Path:
    """Clean dark broadcast studio gradient (no text—Hindi text is drawn via libass)."""
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(10 + 18 * (1 - t))
        g = int(20 + 28 * (1 - t))
        b = int(48 + 52 * (1 - t))
        draw.line([(0, y), (width, y)], fill=(r, g, b))
    # Subtle red corner accent glow
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse((-width // 4, -height // 4, width // 2, height // 2), fill=(184, 0, 31, 45))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    img.save(path, quality=92)
    return path


def _make_bg_part(
    asset: Optional[Dict],
    duration: float,
    out_mp4: Path,
    width: int,
    height: int,
    work_dir: Path,
) -> Path:
    duration = max(0.5, duration)
    frames = max(1, int(round(duration * FPS)))

    if asset and asset["type"] == "video":
        vf = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps={FPS},setsar=1,format=yuv420p"
        )
        _run(
            [
                "ffmpeg",
                "-y",
                "-stream_loop",
                "-1",
                "-i",
                str(asset["path"]),
                "-t",
                f"{duration:.3f}",
                "-vf",
                vf,
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-video_track_timescale",
                "12800",
                str(out_mp4),
            ]
        )
        return out_mp4

    if asset and asset["type"] == "image":
        img_path = asset["path"]
    else:
        img_path = work_dir / f"fallback_{width}x{height}.jpg"
        if not img_path.exists():
            _make_gradient_png(img_path, width, height)

    up_w = int(width * 1.15)
    up_h = int(height * 1.15)
    vf = (
        f"scale={up_w}:{up_h}:force_original_aspect_ratio=increase,"
        f"crop={up_w}:{up_h},"
        f"zoompan=z='min(zoom+0.0005,1.12)':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={frames}:s={width}x{height}:fps={FPS},"
        f"setsar=1,format=yuv420p"
    )
    _run(
        [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-i",
            str(img_path),
            "-t",
            f"{duration:.3f}",
            "-vf",
            vf,
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-video_track_timescale",
            "12800",
            str(out_mp4),
        ]
    )
    return out_mp4


def _concat_files(paths: List[Path], list_file: Path, out_file: Path, extra_args: List[str]) -> Path:
    # Absolute POSIX paths with escaped quotes work reliably even if parent dirs contain spaces
    lines = []
    for p in paths:
        safe = str(p.resolve()).replace("'", "'\\''")
        lines.append(f"file '{safe}'\n")
    list_file.write_text("".join(lines), encoding="utf-8")
    _run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            *extra_args,
            str(out_file),
        ]
    )
    return out_file


def _mix_bg_music(voice_wav: Path, duration: float, out_m4a: Path) -> Path:
    if BG_MUSIC_PATH.exists() and BG_MUSIC_PATH.stat().st_size > 10_000:
        fade_start = max(0.0, duration - 2.0)
        fc = (
            f"[1:a]volume=0.09,afade=t=out:st={fade_start:.2f}:d=2.0[bg];"
            f"[0:a]volume=1.05[vo];"
            f"[vo][bg]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
        )
        _run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(voice_wav),
                "-stream_loop",
                "-1",
                "-i",
                str(BG_MUSIC_PATH),
                "-t",
                f"{duration:.3f}",
                "-filter_complex",
                fc,
                "-map",
                "[aout]",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                str(out_m4a),
            ]
        )
    else:
        _run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(voice_wav),
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                str(out_m4a),
            ]
        )
    return out_m4a


def _write_long_ass(
    ass_path: Path,
    total_dur: float,
    date_hi: str,
    headlines: List[Tuple[float, float, str]],
    subtitles: List[Dict],
    ticker_items: List[str],
) -> Path:
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Badge,Noto Sans Devanagari,32,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,4,52,20,20,1
Style: Date,Noto Sans Devanagari,28,&H00FFFFFF,&H00FFFFFF,&H00000000,&H99000000,1,0,0,0,100,100,0,0,1,2,0,6,20,44,20,1
Style: Headline,Noto Sans Devanagari,40,&H0000D7FF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,1,0,4,48,500,0,1
Style: Ticker,Noto Sans Devanagari,32,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,4,0,0,0,1
Style: Sub,Noto Sans Devanagari,42,&H00FFFFFF,&H00FFFFFF,&H00000000,&HCC000000,1,0,0,0,100,100,0,0,1,3,1,2,90,480,162,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    end_all = _fmt_ass_time(total_dur)

    # Persistent channel badge & IST date
    lines.append(
        f"Dialogue: 2,0:00:00.00,{end_all},Badge,,0,0,0,,{{\\pos(52,58)}}दैनिक भारत न्यूज़\n"
    )
    lines.append(
        f"Dialogue: 2,0:00:00.00,{end_all},Date,,0,0,0,,{{\\pos(1876,58)}}{_esc_ass(date_hi)}\n"
    )

    # Per-segment headline in lower-third desk band
    for t0, t1, head in headlines:
        lines.append(
            f"Dialogue: 2,{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},Headline,,0,0,0,,"
            f"{{\\pos(48,980)}}{_esc_ass(head)}\n"
        )

    # Synced Hindi captions (clear of avatar on bottom-right)
    for cue in subtitles:
        parts = _split_caption(cue["text"], max_chars=52)
        total_chars = max(1, sum(len(p) for p in parts))
        span = max(0.2, cue["end"] - cue["start"])
        acc = cue["start"]
        for i, p in enumerate(parts):
            c_end = cue["end"] if i == len(parts) - 1 else acc + span * (len(p) / total_chars)
            lines.append(
                f"Dialogue: 3,{_fmt_ass_time(acc)},{_fmt_ass_time(c_end)},Sub,,0,0,0,,{_esc_ass(p)}\n"
            )
            acc = c_end

    # Scrolling breaking-news ticker across bottom red band
    ticker_str = "   ●   ".join(_esc_ass(x) for x in ticker_items if x.strip())
    if ticker_str:
        est_width = max(1400, len(ticker_str) * 20)
        cycle_sec = max(20.0, (1980 + est_width) / 135.0)
        t = 0.0
        while t < total_dur:
            t_end = min(total_dur + 1.0, t + cycle_sec)
            end_x = -est_width
            lines.append(
                f"Dialogue: 2,{_fmt_ass_time(t)},{_fmt_ass_time(t_end)},Ticker,,0,0,0,,"
                f"{{\\move(1960,1050,{end_x},1050)}}{ticker_str}\n"
            )
            t += cycle_sec - 2.0

    ass_path.write_text("".join(lines), encoding="utf-8")
    return ass_path


def _write_short_ass(
    ass_path: Path,
    total_dur: float,
    top_headline: str,
    subtitles: List[Dict],
) -> Path:
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: TopTag,Noto Sans Devanagari,36,&H0000D7FF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,2,0,5,60,60,0,1
Style: TopHead,Noto Sans Devanagari,56,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,3,1,5,60,60,0,1
Style: Sub,Noto Sans Devanagari,58,&H0000D7FF,&H00FFFFFF,&H00000000,&HCC000000,1,0,0,0,100,100,0,0,1,4,2,5,75,75,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    end_all = _fmt_ass_time(total_dur)
    lines.append(
        f"Dialogue: 2,0:00:00.00,{end_all},TopTag,,0,0,0,,{{\\pos(540,95)}}आज की बड़ी खबरें\n"
    )
    lines.append(
        f"Dialogue: 2,0:00:00.00,{end_all},TopHead,,0,0,0,,{{\\pos(540,185)}}{_esc_ass(top_headline)}\n"
    )

    for cue in subtitles:
        parts = _split_caption(cue["text"], max_chars=26)
        total_chars = max(1, sum(len(p) for p in parts))
        span = max(0.2, cue["end"] - cue["start"])
        acc = cue["start"]
        for i, p in enumerate(parts):
            c_end = cue["end"] if i == len(parts) - 1 else acc + span * (len(p) / total_chars)
            lines.append(
                f"Dialogue: 3,{_fmt_ass_time(acc)},{_fmt_ass_time(c_end)},Sub,,0,0,0,,"
                f"{{\\pos(540,1080)}}{_esc_ass(p)}\n"
            )
            acc = c_end

    ass_path.write_text("".join(lines), encoding="utf-8")
    return ass_path


def render_long_bulletin(
    segments_data: List[Dict],
    date_hi: str,
    ticker_items: List[str],
    out_mp4: Path,
    work_dir: Path,
) -> Path:
    """
    segments_data item keys:
      wav (Path), duration (float), cues (List[Dict]), avatar_mov (Path),
      assets (List[Dict]), headline (str)
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    bg_parts: List[Path] = []
    wav_parts: List[Path] = []
    avatar_parts: List[Path] = []
    headlines: List[Tuple[float, float, str]] = []
    all_subs: List[Dict] = []

    cursor = 0.0
    for idx, seg in enumerate(segments_data):
        dur = seg["duration"]
        wav_parts.append(seg["wav"])
        avatar_parts.append(seg["avatar_mov"])
        headlines.append((cursor, cursor + dur, seg["headline"]))

        for c in seg["cues"]:
            all_subs.append(
                {
                    "start": cursor + c["start"],
                    "end": cursor + c["end"],
                    "text": c["text"],
                }
            )

        assets = seg["assets"] or [None]
        part_dur = dur / len(assets)
        for j, asset in enumerate(assets):
            p_out = work_dir / f"bg_long_{idx}_{j}.mp4"
            _make_bg_part(asset, part_dur, p_out, 1920, 1080, work_dir)
            bg_parts.append(p_out)

        cursor += dur

    total_dur = cursor
    full_bg = _concat_files(bg_parts, work_dir / "bg_long.txt", work_dir / "bg_long.mp4", ["-c", "copy"])
    full_wav = _concat_files(
        wav_parts, work_dir / "wav_long.txt", work_dir / "wav_long.wav", ["-c:a", "pcm_s16le"]
    )
    full_avatar = _concat_files(
        avatar_parts, work_dir / "av_long.txt", work_dir / "av_long.mov", ["-c", "copy"]
    )
    full_audio = _mix_bg_music(full_wav, total_dur, work_dir / "audio_long.m4a")

    ass_name = "long_overlays.ass"
    _write_long_ass(work_dir / ass_name, total_dur, date_hi, headlines, all_subs, ticker_items)

    # Studio layout: B-roll → slight dim → 2D avatar behind desk bar → newsroom bars → libass Hindi text
    fc = (
        f"[0:v]drawbox=x=0:y=0:w=1920:h=1080:color=black@0.12:t=fill[bgdim];"
        f"[1:v]scale=480:-2[av];"
        f"[bgdim][av]overlay=x=W-w-28:y='H-h-126+sin(t*2.0)*3':eval=frame[withav];"
        f"[withav]"
        f"drawbox=x=28:y=30:w=360:h=56:color=0xB8001F@0.95:t=fill,"
        f"drawbox=x=1595:y=34:w=300:h=48:color=0x0B1426@0.82:t=fill,"
        f"drawbox=x=0:y=940:w=1920:h=80:color=0x0B1426@0.93:t=fill,"
        f"drawbox=x=0:y=940:w=18:h=80:color=0xFFD700@1.0:t=fill,"
        f"drawbox=x=0:y=1020:w=1920:h=60:color=0xB8001F@0.96:t=fill,"
        f"ass={ass_name}"
        f"[vout]"
    )

    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(full_bg.resolve()),
            "-i",
            str(full_avatar.resolve()),
            "-i",
            str(full_audio.resolve()),
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            "2:a",
            "-t",
            f"{total_dur:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "22",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out_mp4.resolve()),
        ],
        cwd=work_dir,
    )
    return out_mp4


def render_short_video(
    wav_path: Path,
    duration: float,
    cues: List[Dict],
    avatar_mov: Path,
    assets: List[Dict],
    top_headline: str,
    out_mp4: Path,
    work_dir: Path,
) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    # Cap Short strictly below 59.5 seconds for YouTube Shorts
    target_dur = min(duration, 59.5)

    use_assets = assets or [None]
    part_dur = target_dur / len(use_assets)
    bg_parts: List[Path] = []
    for idx, asset in enumerate(use_assets):
        p_out = work_dir / f"bg_short_{idx}.mp4"
        _make_bg_part(asset, part_dur, p_out, 1080, 1920, work_dir)
        bg_parts.append(p_out)

    full_bg = _concat_files(bg_parts, work_dir / "bg_short.txt", work_dir / "bg_short.mp4", ["-c", "copy"])
    full_audio = _mix_bg_music(wav_path, target_dur, work_dir / "audio_short.m4a")

    ass_name = "short_overlays.ass"
    _write_short_ass(work_dir / ass_name, target_dur, top_headline, cues)

    fc = (
        f"[0:v]drawbox=x=0:y=0:w=1080:h=1920:color=black@0.26:t=fill[bgdim];"
        f"[1:v]scale=500:-2[av];"
        f"[bgdim][av]overlay=x=(W-w)/2:y='H-h-210+sin(t*2.2)*4':eval=frame[withav];"
        f"[withav]"
        f"drawbox=x=0:y=0:w=1080:h=265:color=0x0B1426@0.90:t=fill,"
        f"drawbox=x=0:y=265:w=1080:h=12:color=0xB8001F@1.0:t=fill,"
        f"ass={ass_name}"
        f"[vout]"
    )

    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(full_bg.resolve()),
            "-i",
            str(avatar_mov.resolve()),
            "-i",
            str(full_audio.resolve()),
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            "2:a",
            "-t",
            f"{target_dur:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "22",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out_mp4.resolve()),
        ],
        cwd=work_dir,
    )
    return out_mp4


def render_thumbnail(
    headline_hi: str,
    date_hi: str,
    bg_image: Optional[Path],
    out_jpg: Path,
    work_dir: Path,
) -> Path:
    """1280x720 thumbnail with Pillow image compositing + libass Devanagari typography."""
    W, H = 1280, 720
    work_dir.mkdir(parents=True, exist_ok=True)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)

    if bg_image and bg_image.exists():
        bg = Image.open(bg_image).convert("RGB")
        # Cover-crop to 1280x720
        ratio = max(W / bg.width, H / bg.height)
        nw, nh = int(bg.width * ratio), int(bg.height * ratio)
        bg = bg.resize((nw, nh), Image.Resampling.LANCZOS)
        left, top = (nw - W) // 2, (nh - H) // 2
        bg = bg.crop((left, top, left + W, top + H)).convert("RGBA")
    else:
        tmp = work_dir / "thumb_grad.jpg"
        _make_gradient_png(tmp, W, H)
        bg = Image.open(tmp).convert("RGBA")

    # Left dark scrim for punchy text contrast
    scrim = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(scrim)
    for x in range(W):
        alpha = int(235 * max(0.0, 1.0 - (x / (W * 0.92))))
        sdraw.line([(x, 0), (x, H)], fill=(10, 18, 40, alpha))
    bg = Image.alpha_composite(bg, scrim)

    # Place 2D avatar on right side
    body_path = AVATAR_DIR / "body.png"
    mouth_path = AVATAR_DIR / "mouth_A.png"
    if body_path.exists():
        av = Image.open(body_path).convert("RGBA")
        if mouth_path.exists():
            m = Image.open(mouth_path).convert("RGBA").resize(av.size, Image.Resampling.LANCZOS)
            av = Image.alpha_composite(av, m)
        target_h = int(H * 0.88)
        target_w = int(av.width * (target_h / av.height))
        av = av.resize((target_w, target_h), Image.Resampling.LANCZOS)
        bg.alpha_composite(av, (W - target_w - 10, H - target_h))

    base_png = work_dir / "thumb_base.png"
    bg.convert("RGB").save(base_png)

    # Draw Hindi text with libass (guaranteed proper Devanagari rendering)
    wrapped = "\\N".join(_split_caption(_esc_ass(headline_hi), max_chars=14)[:3])
    ass_text = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Tag,Noto Sans Devanagari,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,7,65,20,20,1
Style: Main,Noto Sans Devanagari,96,&H0000D7FF,&H00FFFFFF,&H00000000,&HCC000000,1,0,0,0,100,100,0,0,1,6,3,7,65,520,20,1
Style: Date,Noto Sans Devanagari,34,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,3,1,7,65,20,20,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 1,0:00:00.00,0:00:05.00,Tag,,0,0,0,,{{\\pos(78,76)}}आज की बड़ी खबरें
Dialogue: 1,0:00:00.00,0:00:05.00,Main,,0,0,0,,{{\\pos(65,190)}}{wrapped}
Dialogue: 1,0:00:00.00,0:00:05.00,Date,,0,0,0,,{{\\pos(65,610)}}{_esc_ass(date_hi)}
"""
    ass_name = "thumb.ass"
    (work_dir / ass_name).write_text(ass_text, encoding="utf-8")

    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(base_png.resolve()),
            "-vf",
            f"drawbox=x=58:y=62:w=370:h=74:color=0xB8001F@1.0:t=fill,ass={ass_name}",
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(out_jpg.resolve()),
        ],
        cwd=work_dir,
    )
    return out_jpg
