import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFilter

BG_MUSIC_PATH = Path("assets/bg_music.mp3")
AVATAR_DIR = Path("assets/avatar")
FPS = 25

# Modern editorial palette (RGB)
SLATE_BG_TOP = (15, 23, 42)      # #0F172A
SLATE_BG_BOT = (9, 13, 24)       # #090D18
CORAL_ACCENT = (255, 90, 54)     # #FF5A36
AMBER_ACCENT = (255, 209, 71)    # #FFD147
CYAN_GLOW = (56, 189, 248)       # #38BDF8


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


def _wrap_lines(text: str, max_chars: int) -> List[str]:
    words = text.strip().split()
    if not words:
        return []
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


def _chunk_cues(cues: List[Dict], line_chars: int, max_lines: int = 2) -> List[Dict]:
    """Splits long sentences into punchy timed 1–2 line blocks so big fonts never overflow."""
    out: List[Dict] = []
    for cue in cues:
        lines = _wrap_lines(cue["text"], line_chars)
        if not lines:
            continue
        groups = [lines[i : i + max_lines] for i in range(0, len(lines), max_lines)]
        group_texts = ["\\N".join(g) for g in groups]
        weights = [max(1, sum(len(x) for x in g)) for g in groups]
        total_w = sum(weights)
        span = max(0.25, cue["end"] - cue["start"])
        acc = cue["start"]
        for i, gt in enumerate(group_texts):
            end = cue["end"] if i == len(group_texts) - 1 else acc + span * (weights[i] / total_w)
            out.append({"start": acc, "end": end, "text": gt})
            acc = end
    return out


def _make_modern_bg_png(path: Path, width: int, height: int) -> Path:
    """Clean modern dark slate background with subtle soft ambient glows."""
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(SLATE_BG_TOP[0] * (1 - t) + SLATE_BG_BOT[0] * t)
        g = int(SLATE_BG_TOP[1] * (1 - t) + SLATE_BG_BOT[1] * t)
        b = int(SLATE_BG_TOP[2] * (1 - t) + SLATE_BG_BOT[2] * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-width // 5, -height // 4, int(width * 0.55), int(height * 0.65)), fill=(*CYAN_GLOW, 30))
    gd.ellipse((int(width * 0.52), int(height * 0.25), int(width * 1.2), int(height * 1.15)), fill=(*CORAL_ACCENT, 26))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=90))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    img.save(path, quality=94)
    return path


def _make_long_chrome_png(path: Path) -> Path:
    """Transparent modern floating pill UI layer for 16:9 (rounded cards, dot, soft avatar glow)."""
    W, H = 1920, 1080
    ui = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ui)

    # Soft glow behind bottom-right avatar so character stands out from any photo
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((1365, 360, 1980, 1120), fill=(15, 23, 42, 165))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=55))
    ui = Image.alpha_composite(ui, glow)
    d = ImageDraw.Draw(ui)

    # Top-left modern floating brand pill
    d.rounded_rectangle([58, 26, 670, 96], radius=35, fill=(15, 23, 42, 215), outline=(255, 255, 255, 38), width=2)
    # Coral live-style indicator dot
    d.ellipse([86, 48, 112, 74], fill=(*CORAL_ACCENT, 255))

    # Story headline glass pill under the photo window
    d.rounded_rectangle([58, 748, 1384, 838], radius=22, fill=(15, 23, 42, 224), outline=(255, 255, 255, 35), width=2)
    # Coral vertical accent bar inside pill
    d.rounded_rectangle([74, 764, 86, 822], radius=6, fill=(*CORAL_ACCENT, 255))

    ui.save(path)
    return path


def _make_short_chrome_png(path: Path) -> Path:
    """Transparent modern floating pill UI layer for 9:16 Shorts."""
    W, H = 1080, 1920
    ui = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    # Subtle top & bottom gradient scrims for effortless text legibility
    scrim = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(scrim)
    for y in range(420):
        alpha = int(205 * (1 - y / 420) ** 1.3)
        sd.line([(0, y), (W, y)], fill=(9, 13, 24, alpha))
    for y in range(1180, H):
        alpha = int(190 * ((y - 1180) / (H - 1180)) ** 1.2)
        sd.line([(0, y), (W, y)], fill=(9, 13, 24, alpha))
    ui = Image.alpha_composite(ui, scrim)
    d = ImageDraw.Draw(ui)

    # Top centered rounded pill tag
    d.rounded_rectangle([240, 48, 840, 118], radius=35, fill=(15, 23, 42, 215), outline=(255, 255, 255, 42), width=2)
    d.ellipse([272, 70, 298, 96], fill=(*CORAL_ACCENT, 255))

    ui.save(path)
    return path


def _compose_rounded_photo_canvas(
    src_path: Path,
    out_jpg: Path,
    width: int,
    height: int,
    framed: bool = False,
) -> Path:
    """Modern editorial card: blurred dark slate photo backdrop + rounded uncropped photo."""
    with Image.open(src_path) as raw:
        img = raw.convert("RGB")

    # 1. Atmospheric blurred full-bleed backdrop
    bg_ratio = max(width / img.width, height / img.height)
    bg_w, bg_h = int(img.width * bg_ratio), int(img.height * bg_ratio)
    bg = img.resize((bg_w, bg_h), Image.Resampling.LANCZOS)
    bx, by = (bg_w - width) // 2, (bg_h - height) // 2
    bg = bg.crop((bx, by, bx + width, by + height)).filter(ImageFilter.GaussianBlur(radius=30)).convert("RGBA")
    tint = Image.new("RGBA", (width, height), (9, 13, 24, 155))
    canvas = Image.alpha_composite(bg, tint)

    # 2. Safe rounded photo card area
    if width > height:
        box_x0, box_y0 = 58, 116
        box_w, box_h = 1326, 610
    else:
        box_x0, box_y0 = 56, 398
        box_w, box_h = 968, 612

    fg_ratio = min(box_w / img.width, box_h / img.height)
    fg_w = max(2, int(img.width * fg_ratio))
    fg_h = max(2, int(img.height * fg_ratio))
    fg = img.resize((fg_w, fg_h), Image.Resampling.LANCZOS).convert("RGBA")

    px = box_x0 + (box_w - fg_w) // 2
    py = box_y0 + (box_h - fg_h) // 2
    radius = 28

    # Soft shadow behind rounded card
    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shd = ImageDraw.Draw(shadow)
    shd.rounded_rectangle([px - 4, py + 12, px + fg_w + 4, py + fg_h + 24], radius=radius, fill=(0, 0, 0, 145))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=18))
    canvas = Image.alpha_composite(canvas, shadow)

    # Thin modern outline (amber/gold accent border for cited news article photos)
    pad = 5 if framed else 2
    stroke = (*AMBER_ACCENT, 235) if framed else (255, 255, 255, 110)
    od = ImageDraw.Draw(canvas)
    od.rounded_rectangle(
        [px - pad, py - pad, px + fg_w + pad, py + fg_h + pad],
        radius=radius + pad,
        fill=stroke,
    )

    # Rounded mask for sharp photo
    mask = Image.new("L", (fg_w, fg_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, fg_w - 1, fg_h - 1], radius=radius, fill=255)
    canvas.paste(fg, (px, py), mask)

    canvas.convert("RGB").save(out_jpg, quality=94)
    return out_jpg


def _make_headline_card_png(
    headline: str,
    source_name: str,
    date_hi: str,
    out_jpg: Path,
    width: int,
    height: int,
    work_dir: Path,
) -> Path:
    base_jpg = work_dir / f"hc_base_{out_jpg.stem}.jpg"
    _make_modern_bg_png(base_jpg, width, height)
    bg = Image.open(base_jpg).convert("RGBA")
    d = ImageDraw.Draw(bg)

    if width > height:
        # Rounded modern glass card in the left visual zone
        d.rounded_rectangle([58, 116, 1384, 726], radius=32, fill=(17, 25, 44, 218), outline=(255, 255, 255, 45), width=2)
        d.rounded_rectangle([108, 168, 368, 240], radius=36, fill=(*CORAL_ACCENT, 255))
        bg.convert("RGB").save(base_jpg, quality=94)

        wrapped = "\\N".join(_wrap_lines(_esc_ass(headline), max_chars=21)[:3])
        ass_body = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Kicker,Noto Sans Devanagari,42,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,60,60,0,1
Style: Head,Noto Sans Devanagari,88,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,2,7,108,560,0,1
Style: Src,Noto Sans Devanagari,40,&H00E1D5CB,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,7,108,560,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 1,0:00:00.00,0:00:05.00,Kicker,,0,0,0,,{{\\pos(238,205)}}बड़ी खबर
Dialogue: 1,0:00:00.00,0:00:05.00,Head,,0,0,0,,{{\\pos(108,295)}}{wrapped}
Dialogue: 1,0:00:00.00,0:00:05.00,Src,,0,0,0,,{{\\pos(108,632)}}{_esc_ass(source_name)}   •   {_esc_ass(date_hi)}
"""
    else:
        d.rounded_rectangle([56, 398, 1024, 1010], radius=32, fill=(17, 25, 44, 224), outline=(255, 255, 255, 48), width=2)
        d.rounded_rectangle([395, 448, 685, 522], radius=37, fill=(*CORAL_ACCENT, 255))
        bg.convert("RGB").save(base_jpg, quality=94)

        wrapped = "\\N".join(_wrap_lines(_esc_ass(headline), max_chars=18)[:3])
        ass_body = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Kicker,Noto Sans Devanagari,42,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,60,60,0,1
Style: Head,Noto Sans Devanagari,78,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,2,5,90,90,0,1
Style: Src,Noto Sans Devanagari,38,&H00E1D5CB,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,90,90,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 1,0:00:00.00,0:00:05.00,Kicker,,0,0,0,,{{\\pos(540,486)}}बड़ी खबर
Dialogue: 1,0:00:00.00,0:00:05.00,Head,,0,0,0,,{{\\pos(540,705)}}{wrapped}
Dialogue: 1,0:00:00.00,0:00:05.00,Src,,0,0,0,,{{\\pos(540,938)}}{_esc_ass(source_name)}
"""

    ass_name = f"hc_{out_jpg.stem}.ass"
    (work_dir / ass_name).write_text(ass_body, encoding="utf-8")

    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(base_jpg.resolve()),
            "-vf",
            f"ass={ass_name}",
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(out_jpg.resolve()),
        ],
        cwd=work_dir,
    )
    return out_jpg


def _make_bg_part(
    asset: Optional[Dict],
    duration: float,
    out_mp4: Path,
    width: int,
    height: int,
    date_hi: str,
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

    if asset and asset["type"] in ("image", "article_image"):
        framed_jpg = work_dir / f"tvframe_{out_mp4.stem}.jpg"
        img_path = _compose_rounded_photo_canvas(
            asset["path"],
            framed_jpg,
            width,
            height,
            framed=(asset["type"] == "article_image"),
        )
        zoom_step, zoom_max = 0.0003, 1.04
    elif asset and asset["type"] == "headline_card":
        hc_jpg = work_dir / f"hc_{out_mp4.stem}.jpg"
        img_path = _make_headline_card_png(
            asset["headline"],
            asset.get("source_name", "मुख्य समाचार"),
            date_hi,
            hc_jpg,
            width,
            height,
            work_dir,
        )
        zoom_step, zoom_max = 0.00014, 1.025
    else:
        img_path = work_dir / f"fallback_{width}x{height}.jpg"
        if not img_path.exists():
            _make_modern_bg_png(img_path, width, height)
        zoom_step, zoom_max = 0.0002, 1.04

    vf = (
        f"scale={width}:{height},"
        f"zoompan=z='min(zoom+{zoom_step},{zoom_max})':"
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
            f"[1:a]volume=0.08,afade=t=out:st={fade_start:.2f}:d=2.0[bg];"
            f"[0:a]volume=1.08[vo];"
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
        _run(["ffmpeg", "-y", "-i", str(voice_wav), "-c:a", "aac", "-b:a", "160k", str(out_m4a)])
    return out_m4a


def _write_long_ass(
    ass_path: Path,
    total_dur: float,
    date_hi: str,
    headlines: List[Tuple[float, float, str]],
    subtitles: List[Dict],
    credit_badges: List[Tuple[float, float, str]],
) -> Path:
    # BorderStyle=3 uses OutlineColour as a sleek semi-transparent dark slate box
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Brand,Noto Sans Devanagari,36,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,4,132,20,0,1
Style: Credit,Noto Sans Devanagari,28,&H00E1D5CB,&H00FFFFFF,&H482A170F,&H482A170F,1,0,0,0,100,100,0,0,3,8,0,6,20,58,0,1
Style: Headline,Noto Sans Devanagari,46,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,1,4,106,560,0,1
Style: Sub,Noto Sans Devanagari,58,&H00FFFFFF,&H0047D1FF,&H382A170F,&H382A170F,1,0,0,0,100,100,0,0,3,10,0,2,62,540,48,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    end_all = _fmt_ass_time(total_dur)

    brand_text = f"दैनिक भारत   •   {_esc_ass(date_hi)}"
    lines.append(f"Dialogue: 2,0:00:00.00,{end_all},Brand,,0,0,0,,{{\\pos(130,61)}}{brand_text}\n")

    for t0, t1, credit in credit_badges:
        if credit:
            lines.append(
                f"Dialogue: 2,{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},Credit,,0,0,0,,"
                f"{{\\pos(1862,61)}}{_esc_ass(credit)}\n"
            )

    for t0, t1, head in headlines:
        clean_h = _esc_ass(head)
        size_tag = "\\fs38" if len(clean_h) > 48 else ""
        lines.append(
            f"Dialogue: 2,{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},Headline,,0,0,0,,"
            f"{{\\pos(106,793){size_tag}}}{clean_h}\n"
        )

    for chunk in _chunk_cues(subtitles, line_chars=34, max_lines=2):
        lines.append(
            f"Dialogue: 3,{_fmt_ass_time(chunk['start'])},{_fmt_ass_time(chunk['end'])},Sub,,0,0,0,,"
            f"{_esc_ass(chunk['text'])}\n"
        )

    ass_path.write_text("".join(lines), encoding="utf-8")
    return ass_path


def _write_short_ass(
    ass_path: Path,
    total_dur: float,
    top_headline: str,
    date_hi: str,
    subtitles: List[Dict],
    credit_badges: List[Tuple[float, float, str]],
) -> Path:
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: TopTag,Noto Sans Devanagari,36,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,60,60,0,1
Style: TopHead,Noto Sans Devanagari,70,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,3,5,64,64,0,1
Style: Credit,Noto Sans Devanagari,28,&H00E1D5CB,&H00FFFFFF,&H482A170F,&H482A170F,1,0,0,0,100,100,0,0,3,6,0,5,40,40,0,1
Style: Sub,Noto Sans Devanagari,74,&H0047D1FF,&H00FFFFFF,&H382A170F,&H382A170F,1,0,0,0,100,100,0,0,3,11,0,5,64,64,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    end_all = _fmt_ass_time(total_dur)

    tag_text = f"आज की खबरें   •   {_esc_ass(date_hi)}"
    lines.append(f"Dialogue: 2,0:00:00.00,{end_all},TopTag,,0,0,0,,{{\\pos(560,83)}}{tag_text}\n")

    head_lines = _wrap_lines(_esc_ass(top_headline), max_chars=19)[:2]
    head_text = "\\N".join(head_lines)
    size_tag = "\\fs58" if len(top_headline) > 30 else ""
    lines.append(
        f"Dialogue: 2,0:00:00.00,{end_all},TopHead,,0,0,0,,"
        f"{{\\pos(540,228){size_tag}}}{head_text}\n"
    )

    for t0, t1, credit in credit_badges:
        if credit:
            lines.append(
                f"Dialogue: 2,{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},Credit,,0,0,0,,"
                f"{{\\pos(540,360)}}{_esc_ass(credit)}\n"
            )

    for chunk in _chunk_cues(subtitles, line_chars=18, max_lines=2):
        lines.append(
            f"Dialogue: 3,{_fmt_ass_time(chunk['start'])},{_fmt_ass_time(chunk['end'])},Sub,,0,0,0,,"
            f"{{\\pos(540,1158)}}{_esc_ass(chunk['text'])}\n"
        )

    ass_path.write_text("".join(lines), encoding="utf-8")
    return ass_path


def render_long_bulletin(
    segments_data: List[Dict],
    date_hi: str,
    ticker_items: List[str],  # kept for compatibility; modern layout removes old TV ticker
    out_mp4: Path,
    work_dir: Path,
) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    bg_parts: List[Path] = []
    wav_parts: List[Path] = []
    avatar_parts: List[Path] = []
    headlines: List[Tuple[float, float, str]] = []
    credit_badges: List[Tuple[float, float, str]] = []
    all_subs: List[Dict] = []

    cursor = 0.0
    for idx, seg in enumerate(segments_data):
        dur = seg["duration"]
        wav_parts.append(seg["wav"])
        avatar_parts.append(seg["avatar_mov"])
        headlines.append((cursor, cursor + dur, seg["headline"]))

        for c in seg["cues"]:
            all_subs.append({"start": cursor + c["start"], "end": cursor + c["end"], "text": c["text"]})

        assets = seg["assets"] or [None]
        part_dur = dur / len(assets)
        p_cursor = cursor
        for j, asset in enumerate(assets):
            p_out = work_dir / f"bg_long_{idx}_{j}.mp4"
            _make_bg_part(asset, part_dur, p_out, 1920, 1080, date_hi, work_dir)
            bg_parts.append(p_out)
            if asset and asset.get("credit_short"):
                credit_badges.append((p_cursor, p_cursor + part_dur, asset["credit_short"]))
            p_cursor += part_dur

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

    chrome_png = _make_long_chrome_png(work_dir / "chrome_long.png")
    ass_name = "long_overlays.ass"
    _write_long_ass(work_dir / ass_name, total_dur, date_hi, headlines, all_subs, credit_badges)

    # Modern compositing: photo cards → floating pill chrome → 2D avatar → animated progress bar → big Devanagari text
    fc = (
        f"[0:v][1:v]overlay=0:0[withui];"
        f"[2:v]scale=500:-2[av];"
        f"[withui][av]overlay=x=W-w-18:y='H-h-18+sin(t*2.0)*4':eval=frame[withav];"
        f"color=c=#FF5A36:s=1920x8:r={FPS}[pbar];"
        f"[withav][pbar]overlay=x='-W+(W*t/{total_dur:.3f})':y=1072:shortest=1:eval=frame[withbar];"
        f"[withbar]ass={ass_name}[vout]"
    )

    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(full_bg.resolve()),
            "-i",
            str(chrome_png.resolve()),
            "-i",
            str(full_avatar.resolve()),
            "-i",
            str(full_audio.resolve()),
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            "3:a",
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
    date_hi: str,
    out_mp4: Path,
    work_dir: Path,
) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    target_dur = min(duration, 59.5)
    use_assets = assets or [None]
    part_dur = target_dur / len(use_assets)
    bg_parts: List[Path] = []
    credit_badges: List[Tuple[float, float, str]] = []
    cursor = 0.0
    for idx, asset in enumerate(use_assets):
        p_out = work_dir / f"bg_short_{idx}.mp4"
        _make_bg_part(asset, part_dur, p_out, 1080, 1920, date_hi, work_dir)
        bg_parts.append(p_out)
        if asset and asset.get("credit_short"):
            credit_badges.append((cursor, cursor + part_dur, asset["credit_short"]))
        cursor += part_dur

    full_bg = _concat_files(bg_parts, work_dir / "bg_short.txt", work_dir / "bg_short.mp4", ["-c", "copy"])
    full_audio = _mix_bg_music(wav_path, target_dur, work_dir / "audio_short.m4a")
    chrome_png = _make_short_chrome_png(work_dir / "chrome_short.png")

    ass_name = "short_overlays.ass"
    _write_short_ass(work_dir / ass_name, target_dur, top_headline, date_hi, cues, credit_badges)

    fc = (
        f"[0:v][1:v]overlay=0:0[withui];"
        f"[2:v]scale=520:-2[av];"
        f"[withui][av]overlay=x=(W-w)/2:y='H-h-175+sin(t*2.2)*4':eval=frame[withav];"
        f"color=c=#FF5A36:s=1080x10:r={FPS}[pbar];"
        f"[withav][pbar]overlay=x='-W+(W*t/{target_dur:.3f})':y=0:shortest=1:eval=frame[withbar];"
        f"[withbar]ass={ass_name}[vout]"
    )

    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(full_bg.resolve()),
            "-i",
            str(chrome_png.resolve()),
            "-i",
            str(avatar_mov.resolve()),
            "-i",
            str(full_audio.resolve()),
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            "3:a",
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
    W, H = 1280, 720
    work_dir.mkdir(parents=True, exist_ok=True)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)

    if bg_image and bg_image.exists():
        bg = Image.open(bg_image).convert("RGB")
        ratio = max(W / bg.width, H / bg.height)
        nw, nh = int(bg.width * ratio), int(bg.height * ratio)
        bg = bg.resize((nw, nh), Image.Resampling.LANCZOS)
        left, top = (nw - W) // 2, (nh - H) // 2
        bg = bg.crop((left, top, left + W, top + H)).convert("RGBA")
    else:
        tmp = work_dir / "thumb_grad.jpg"
        _make_modern_bg_png(tmp, W, H)
        bg = Image.open(tmp).convert("RGBA")

    scrim = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(scrim)
    for x in range(W):
        alpha = int(242 * max(0.0, 1.0 - (x / (W * 0.90))))
        sdraw.line([(x, 0), (x, H)], fill=(10, 14, 26, alpha))
    bg = Image.alpha_composite(bg, scrim)

    # Rounded modern coral tag pill
    pd = ImageDraw.Draw(bg)
    pd.rounded_rectangle([60, 56, 480, 132], radius=38, fill=(*CORAL_ACCENT, 255))

    body_path = AVATAR_DIR / "body.png"
    mouth_path = AVATAR_DIR / "mouth_A.png"
    if body_path.exists():
        av = Image.open(body_path).convert("RGBA")
        if mouth_path.exists():
            m = Image.open(mouth_path).convert("RGBA").resize(av.size, Image.Resampling.LANCZOS)
            av = Image.alpha_composite(av, m)
        target_h = int(H * 0.90)
        target_w = int(av.width * (target_h / av.height))
        av = av.resize((target_w, target_h), Image.Resampling.LANCZOS)
        bg.alpha_composite(av, (W - target_w - 8, H - target_h))

    base_png = work_dir / "thumb_base.png"
    bg.convert("RGB").save(base_png)

    wrapped = "\\N".join(_wrap_lines(_esc_ass(headline_hi), max_chars=12)[:3])
    ass_text = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Tag,Noto Sans Devanagari,42,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,60,60,0,1
Style: Main,Noto Sans Devanagari,112,&H00FFFFFF,&H00FFFFFF,&H00000000,&HCC000000,1,0,0,0,100,100,0,0,1,7,4,7,62,480,0,1
Style: Date,Noto Sans Devanagari,40,&H0047D1FF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,4,2,7,62,480,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 1,0:00:00.00,0:00:05.00,Tag,,0,0,0,,{{\\pos(270,95)}}आज की 5 बड़ी खबरें
Dialogue: 1,0:00:00.00,0:00:05.00,Main,,0,0,0,,{{\\pos(62,175)}}{wrapped}
Dialogue: 1,0:00:00.00,0:00:05.00,Date,,0,0,0,,{{\\pos(62,616)}}{_esc_ass(date_hi)}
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
            f"ass={ass_name}",
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(out_jpg.resolve()),
        ],
        cwd=work_dir,
    )
    return out_jpg