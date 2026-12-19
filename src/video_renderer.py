import math
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFilter

BG_MUSIC_PATH = Path("assets/bg_music.mp3")
AVATAR_DIR = Path("assets/avatar")
FPS = 30
SS = 2  # Supersampling scale for crisp, anti-aliased shapes

# Navy + glowing amber-orange broadcast theme
NAVY_TOP = (3, 24, 56)           # #031838
NAVY_MID = (7, 45, 97)           # #072D61
NAVY_BOT = (2, 16, 38)           # #021026
GOLD_BRIGHT = (255, 206, 86)     # #FFCE56
ORANGE_GLOW = (255, 138, 0)      # #FF8A00
ORANGE_DEEP = (228, 98, 0)       # #E46200


def _s(v: float) -> int:
    return int(round(v * SS))


def _sbox(box: List[float]) -> List[int]:
    return [_s(v) for v in box]


def _spts(pts: List[Tuple[float, float]]) -> List[Tuple[int, int]]:
    return [(_s(x), _s(y)) for x, y in pts]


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
    """Splits long sentences into punchy timed blocks (ASS-escaped BEFORE joining with \\N)."""
    out: List[Dict] = []
    for cue in cues:
        lines = _wrap_lines(cue["text"], line_chars)
        if not lines:
            continue
        groups = [lines[i : i + max_lines] for i in range(0, len(lines), max_lines)]
        group_texts = ["\\N".join(_esc_ass(x) for x in g) for g in groups]
        weights = [max(1, sum(len(x) for x in g)) for g in groups]
        total_w = sum(weights)
        span = max(0.25, cue["end"] - cue["start"])
        acc = cue["start"]
        for i, gt in enumerate(group_texts):
            end = cue["end"] if i == len(group_texts) - 1 else acc + span * (weights[i] / total_w)
            out.append({"start": acc, "end": end, "text": gt})
            acc = end
    return out


def _make_studio_bg(width: int, height: int) -> Image.Image:
    """2x supersampled deep navy studio background with smooth gradients, crisp dot grid & sharp ribbons."""
    W, H = width * SS, height * SS
    img = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(img)
    for y in range(H):
        t = y / max(1, H - 1)
        if t < 0.45:
            u = t / 0.45
            c = tuple(int(NAVY_TOP[i] * (1 - u) + NAVY_MID[i] * u) for i in range(3))
        else:
            u = (t - 0.45) / 0.55
            c = tuple(int(NAVY_MID[i] * (1 - u) + NAVY_BOT[i] * u) for i in range(3))
        draw.line([(0, y), (W, y)], fill=c)

    rgba = img.convert("RGBA")

    # Soft blue ambient glow behind avatar area
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    if width > height:
        gd.ellipse(_sbox([1250, 100, 1980, 820]), fill=(18, 86, 175, 80))
        gd.ellipse(_sbox([0, 0, 560, 420]), fill=(255, 130, 0, 42))
    else:
        gd.ellipse(_sbox([160, 620, 920, 1320]), fill=(18, 86, 175, 80))
        gd.ellipse(_sbox([-80, -80, 420, 320]), fill=(255, 130, 0, 38))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=_s(85)))
    rgba = Image.alpha_composite(rgba, glow)

    # Crisp halftone dot-matrix behind avatar area
    dots = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dots)
    step = 18
    if width > height:
        x0, x1, y0, y1, cx, cy = 1260, 1920, 120, 740, 1600, 430
    else:
        x0, x1, y0, y1, cx, cy = 40, 1040, 700, 1220, 540, 950
    for y in range(y0, y1, step):
        for x in range(x0, x1, step):
            dist = math.hypot((x - cx) / 360.0, (y - cy) / 300.0)
            if dist < 1.15:
                alpha = int(50 * max(0.0, 1.0 - dist / 1.15))
                if alpha > 4:
                    dd.ellipse(_sbox([x - 2, y - 2, x + 2, y + 2]), fill=(95, 170, 255, alpha))
    rgba = Image.alpha_composite(rgba, dots)

    # Razor-sharp diagonal orange-amber corner ribbons (anti-aliased via 2x supersampling)
    rib = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rib)
    if width > height:
        rd.polygon(_spts([(0, 0), (140, 0), (0, 165)]), fill=(*ORANGE_DEEP, 240))
        rd.polygon(_spts([(140, 0), (220, 0), (0, 260), (0, 165)]), fill=(*ORANGE_GLOW, 220))
        rd.polygon(_spts([(220, 0), (242, 0), (0, 286), (0, 260)]), fill=(*GOLD_BRIGHT, 160))

        rd.polygon(_spts([(1650, 1080), (1920, 760), (1920, 860), (1735, 1080)]), fill=(*ORANGE_GLOW, 225))
        rd.polygon(_spts([(1735, 1080), (1920, 860), (1920, 1080)]), fill=(*ORANGE_DEEP, 240))
        rd.polygon(_spts([(1560, 1080), (1920, 650), (1920, 710), (1610, 1080)]), fill=(*GOLD_BRIGHT, 150))
    else:
        rd.polygon(_spts([(0, 0), (185, 0), (0, 195)]), fill=(*ORANGE_DEEP, 235))
        rd.polygon(_spts([(185, 0), (255, 0), (0, 270), (0, 195)]), fill=(*ORANGE_GLOW, 215))
        rd.polygon(_spts([(780, 1920), (1080, 1580), (1080, 1660), (850, 1920)]), fill=(*ORANGE_GLOW, 215))
        rd.polygon(_spts([(850, 1920), (1080, 1660), (1080, 1920)]), fill=(*ORANGE_DEEP, 235))
    rgba = Image.alpha_composite(rgba, rib)

    return rgba.resize((width, height), Image.Resampling.LANCZOS)


def _get_cached_studio_bg(width: int, height: int, work_dir: Path) -> Image.Image:
    cache_png = work_dir / f"studio_bg_cache_{width}x{height}.png"
    if not cache_png.exists():
        _make_studio_bg(width, height).save(cache_png)
    return Image.open(cache_png).convert("RGBA")


def _make_rounded_mask(bw: int, bh: int, radius: int) -> Image.Image:
    hi_m = Image.new("L", (bw * SS, bh * SS), 0)
    ImageDraw.Draw(hi_m).rounded_rectangle(
        [0, 0, bw * SS - 1, bh * SS - 1], radius=radius * SS, fill=255
    )
    return hi_m.resize((bw, bh), Image.Resampling.LANCZOS)


def _make_circle_mask(diameter: int, out_png: Path) -> Path:
    """4x supersampled circular mask for zero-jagged avatar clipping."""
    hi = diameter * 4
    m = Image.new("L", (hi, hi), 0)
    ImageDraw.Draw(m).ellipse([2, 2, hi - 3, hi - 3], fill=255)
    m = m.resize((diameter, diameter), Image.Resampling.LANCZOS)
    m.save(out_png)
    return out_png


def _make_avatar_disc(diameter: int, out_png: Path) -> Path:
    """Smooth dark-blue radial vignette disc (120 steps, zero banding, 2x supersampled)."""
    hi = diameter * SS
    disc = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    d = ImageDraw.Draw(disc)
    cx = cy = hi // 2
    steps = 120
    for step in range(steps, 0, -1):
        frac = step / float(steps)
        r = (hi // 2 - 2) * frac
        col = (
            int(2 + 13 * (1 - frac)),
            int(24 + 44 * (1 - frac)),
            int(58 + 70 * (1 - frac)),
            255,
        )
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
    disc = disc.resize((diameter, diameter), Image.Resampling.LANCZOS)
    disc.save(out_png)
    return out_png


def _draw_crisp_gold_rounded_border(
    canvas: Image.Image, box: List[float], radius: float, width: float = 3.0
) -> None:
    """Draws border on an already-2x-supersampled canvas with tight, clean bloom (zero blur blob)."""
    glow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle(
        _sbox(box), radius=_s(radius), outline=(*ORANGE_GLOW, 130), width=_s(width + 2.5)
    )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=_s(2.8)))
    canvas.alpha_composite(glow)
    ImageDraw.Draw(canvas).rounded_rectangle(
        _sbox(box), radius=_s(radius), outline=(*GOLD_BRIGHT, 255), width=_s(width)
    )


def _draw_crisp_gold_circle_ring(
    canvas: Image.Image, cx: float, cy: float, r: float, thickness: float = 11.0
) -> None:
    """Uniform, razor-sharp concentric amber-gold ring on a 2x canvas—NO offset blur glint spot."""
    outer_box = _sbox([cx - r, cy - r, cx + r, cy + r])
    glow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse(outer_box, outline=(*ORANGE_GLOW, 115), width=_s(thickness + 4))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=_s(3.2)))
    canvas.alpha_composite(glow)

    d = ImageDraw.Draw(canvas)
    # Deep amber outer rim
    d.ellipse(outer_box, outline=(*ORANGE_DEEP, 255), width=_s(thickness))
    # Main vibrant amber-orange band
    mid_r = r - 1.2
    d.ellipse(_sbox([cx - mid_r, cy - mid_r, cx + mid_r, cy + mid_r]), outline=(*ORANGE_GLOW, 255), width=_s(thickness - 2.4))
    # Crisp bright gold inner accent line
    in_r = r - 2.8
    d.ellipse(_sbox([cx - in_r, cy - in_r, cx + in_r, cy + in_r]), outline=(*GOLD_BRIGHT, 255), width=_s(3.2))


def _add_thin_specular_line(canvas: Image.Image, cx: float, cy: float, length: float) -> None:
    """Subtle razor-thin gleam on horizontal box borders (much cleaner than a wide blurry flare)."""
    fl = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(fl)
    fd.line(_spts([(cx - length / 2, cy), (cx + length / 2, cy)]), fill=(255, 240, 185, 210), width=_s(2.5))
    fl = fl.filter(ImageFilter.GaussianBlur(radius=_s(1.6)))
    canvas.alpha_composite(fl)


def _make_long_chrome_over(out_png: Path) -> Path:
    W, H = 1920, 1080
    ui = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(ui)

    # Connecting horizontal gold line
    d.line(_spts([(708, 62), (1532, 62)]), fill=(*GOLD_BRIGHT, 220), width=_s(2))

    # Top-left pill (Brand + Date)
    d.rounded_rectangle(_sbox([72, 28, 708, 96]), radius=_s(34), fill=(3, 25, 59, 242))
    _draw_crisp_gold_rounded_border(ui, [72, 28, 708, 96], radius=34, width=3)
    d = ImageDraw.Draw(ui)
    d.ellipse(_sbox([100, 45, 134, 79]), fill=(*ORANGE_GLOW, 255))

    # Top-right source credit pill
    d.rounded_rectangle(
        _sbox([1532, 28, 1868, 96]),
        radius=_s(34),
        fill=(4, 24, 54, 220),
        outline=(165, 200, 235, 180),
        width=_s(2),
    )

    # Photo card crisp border (photo slot x=74..1326, y=126..704)
    _draw_crisp_gold_rounded_border(ui, [74, 126, 1326, 704], radius=28, width=3.5)

    # Circular avatar clean sharp gold ring (center 1625, 445, r=226)
    _draw_crisp_gold_circle_ring(ui, cx=1625, cy=445, r=226, thickness=11)

    # Bottom wide dark-navy subtitle panel (x=58..1862, y=792..1030)
    d = ImageDraw.Draw(ui)
    d.rounded_rectangle(_sbox([58, 792, 1862, 1030]), radius=_s(28), fill=(2, 21, 48, 244))
    _draw_crisp_gold_rounded_border(ui, [58, 792, 1862, 1030], radius=28, width=3)

    # Crisp angled orange trapezoid tab on top-left lip
    d = ImageDraw.Draw(ui)
    tab_poly = _spts([(62, 798), (76, 738), (470, 738), (508, 798)])
    d.polygon(tab_poly, fill=(*ORANGE_GLOW, 255))
    d.polygon(_spts([(76, 738), (470, 738), (484, 759), (70, 759)]), fill=(*GOLD_BRIGHT, 170))
    d.line(_spts([(76, 738), (470, 738)]), fill=(255, 242, 185, 235), width=_s(2))

    # Subtle crisp highlights on bottom card border
    _add_thin_specular_line(ui, 1695, 792, 170)
    _add_thin_specular_line(ui, 315, 1030, 190)

    ui = ui.resize((W, H), Image.Resampling.LANCZOS)
    ui.save(out_png)
    return out_png


def _make_short_chrome_over(out_png: Path) -> Path:
    W, H = 1080, 1920
    ui = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(ui)

    # Top pill (Brand + Date)
    d.rounded_rectangle(_sbox([150, 48, 930, 118]), radius=_s(35), fill=(3, 25, 59, 242))
    _draw_crisp_gold_rounded_border(ui, [150, 48, 930, 118], radius=35, width=3)
    d = ImageDraw.Draw(ui)
    d.ellipse(_sbox([182, 66, 216, 100]), fill=(*ORANGE_GLOW, 255))

    # Photo card crisp border (x=56..1024, y=194..724)
    _draw_crisp_gold_rounded_border(ui, [56, 194, 1024, 724], radius=28, width=3.5)

    # Centered circular avatar crisp ring (cx=540, cy=946, r=184)
    _draw_crisp_gold_circle_ring(ui, cx=540, cy=946, r=184, thickness=10)

    # Bottom dark-navy subtitle panel (leaves bottom ~290px free for Shorts UI)
    d = ImageDraw.Draw(ui)
    d.rounded_rectangle(_sbox([54, 1228, 1026, 1630]), radius=_s(28), fill=(2, 21, 48, 244))
    _draw_crisp_gold_rounded_border(ui, [54, 1228, 1026, 1630], radius=28, width=3)

    d = ImageDraw.Draw(ui)
    d.polygon(_spts([(58, 1234), (72, 1172), (465, 1172), (502, 1234)]), fill=(*ORANGE_GLOW, 255))
    d.polygon(_spts([(72, 1172), (465, 1172), (478, 1194), (66, 1194)]), fill=(*GOLD_BRIGHT, 170))
    d.line(_spts([(72, 1172), (465, 1172)]), fill=(255, 242, 185, 235), width=_s(2))

    _add_thin_specular_line(ui, 865, 1228, 150)
    _add_thin_specular_line(ui, 260, 1630, 160)

    ui = ui.resize((W, H), Image.Resampling.LANCZOS)
    ui.save(out_png)
    return out_png


def _compose_photo_in_studio(
    src_path: Path, out_png: Path, width: int, height: int, work_dir: Path
) -> Path:
    canvas = _get_cached_studio_bg(width, height, work_dir).copy()
    if width > height:
        bx, by, bw, bh = 74, 126, 1252, 578
    else:
        bx, by, bw, bh = 56, 194, 968, 530

    with Image.open(src_path) as raw:
        img = raw.convert("RGB")

    src_ratio = img.width / max(1, img.height)
    box_ratio = bw / bh
    if 0.62 <= src_ratio / box_ratio <= 1.65:
        r = max(bw / img.width, bh / img.height)
        nw, nh = int(img.width * r), int(img.height * r)
        card = img.resize((nw, nh), Image.Resampling.LANCZOS)
        left, top = (nw - bw) // 2, (nh - bh) // 2
        card = card.crop((left, top, left + bw, top + bh)).convert("RGBA")
    else:
        bg_r = max(bw / img.width, bh / img.height)
        bg = img.resize((int(img.width * bg_r), int(img.height * bg_r)), Image.Resampling.LANCZOS)
        l, t = (bg.width - bw) // 2, (bg.height - bh) // 2
        card = bg.crop((l, t, l + bw, t + bh)).filter(ImageFilter.GaussianBlur(radius=24)).convert("RGBA")
        card = Image.alpha_composite(card, Image.new("RGBA", (bw, bh), (3, 18, 42, 130)))
        fg_r = min(bw / img.width, bh / img.height)
        fw, fh = max(2, int(img.width * fg_r)), max(2, int(img.height * fg_r))
        fg = img.resize((fw, fh), Image.Resampling.LANCZOS).convert("RGBA")
        card.alpha_composite(fg, ((bw - fw) // 2, (bh - fh) // 2))

    # Crisp 2x supersampled rounded mask
    mask = _make_rounded_mask(bw, bh, radius=28)
    canvas.paste(card, (bx, by), mask)
    canvas.convert("RGB").save(out_png, format="PNG")
    return out_png


def _make_headline_card_png(
    headline: str,
    source_name: str,
    date_hi: str,
    out_png: Path,
    width: int,
    height: int,
    work_dir: Path,
) -> Path:
    canvas = _get_cached_studio_bg(width, height, work_dir).copy()
    hi_overlay = Image.new("RGBA", (width * SS, height * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(hi_overlay)

    if width > height:
        d.rounded_rectangle(_sbox([74, 126, 1326, 704]), radius=_s(28), fill=(4, 24, 58, 232))
        d.rounded_rectangle(_sbox([120, 174, 385, 242]), radius=_s(34), fill=(*ORANGE_GLOW, 255))
        wrapped = "\\N".join(_esc_ass(x) for x in _wrap_lines(headline, max_chars=23)[:3])
        ass_body = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Kicker,Noto Sans Devanagari,38,&H00281404,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,60,60,0,1
Style: Head,Noto Sans Devanagari,74,&H00FFFFFF,&H00FFFFFF,&H001A0A01,&H35000000,1,0,0,0,100,100,0,0,1,2,3,7,120,620,0,1
Style: Src,Noto Sans Devanagari,34,&H0056CEFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,7,120,620,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 1,0:00:00.00,0:00:05.00,Kicker,,0,0,0,,{{\\pos(252,208)}}बड़ी खबर
Dialogue: 1,0:00:00.00,0:00:05.00,Head,,0,0,0,,{{\\pos(120,282)}}{wrapped}
Dialogue: 1,0:00:00.00,0:00:05.00,Src,,0,0,0,,{{\\pos(120,618)}}{_esc_ass(source_name)}   •   {_esc_ass(date_hi)}
"""
    else:
        d.rounded_rectangle(_sbox([56, 194, 1024, 724]), radius=_s(28), fill=(4, 24, 58, 232))
        d.rounded_rectangle(_sbox([395, 236, 685, 302]), radius=_s(33), fill=(*ORANGE_GLOW, 255))
        wrapped = "\\N".join(_esc_ass(x) for x in _wrap_lines(headline, max_chars=20)[:3])
        ass_body = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Kicker,Noto Sans Devanagari,38,&H00281404,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,60,60,0,1
Style: Head,Noto Sans Devanagari,64,&H00FFFFFF,&H00FFFFFF,&H001A0A01,&H35000000,1,0,0,0,100,100,0,0,1,2,3,5,90,90,0,1
Style: Src,Noto Sans Devanagari,32,&H0056CEFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,90,90,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 1,0:00:00.00,0:00:05.00,Kicker,,0,0,0,,{{\\pos(540,269)}}बड़ी खबर
Dialogue: 1,0:00:00.00,0:00:05.00,Head,,0,0,0,,{{\\pos(540,468)}}{wrapped}
Dialogue: 1,0:00:00.00,0:00:05.00,Src,,0,0,0,,{{\\pos(540,656)}}{_esc_ass(source_name)}
"""

    canvas = Image.alpha_composite(canvas, hi_overlay.resize((width, height), Image.Resampling.LANCZOS))
    base_png = work_dir / f"hc_base_{out_png.stem}.png"
    canvas.convert("RGB").save(base_png, format="PNG")

    ass_name = f"hc_{out_png.stem}.ass"
    (work_dir / ass_name).write_text(ass_body, encoding="utf-8")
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
            str(out_png.resolve()),
        ],
        cwd=work_dir,
    )
    return out_png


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
    fade_in = min(0.32, duration * 0.25)
    fade_out_d = min(0.20, duration * 0.20)
    fade_out_st = max(fade_in, duration - fade_out_d)
    fade_vf = f"fade=t=in:st=0:d={fade_in:.2f},fade=t=out:st={fade_out_st:.2f}:d={fade_out_d:.2f}"

    if asset and asset["type"] == "video":
        vf = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height},fps={FPS},{fade_vf},setsar=1,format=yuv420p"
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
                "18",
                "-video_track_timescale",
                "15360",
                str(out_mp4),
            ]
        )
        return out_mp4

    if asset and asset["type"] in ("image", "article_image"):
        img_path = _compose_photo_in_studio(
            asset["path"], work_dir / f"studio_{out_mp4.stem}.png", width, height, work_dir
        )
    elif asset and asset["type"] == "headline_card":
        img_path = _make_headline_card_png(
            asset["headline"],
            asset.get("source_name", "मुख्य समाचार"),
            date_hi,
            work_dir / f"hc_{out_mp4.stem}.png",
            width,
            height,
            work_dir,
        )
    else:
        img_path = work_dir / f"fallback_{width}x{height}.png"
        if not img_path.exists():
            _get_cached_studio_bg(width, height, work_dir).convert("RGB").save(img_path, format="PNG")

    _run(
        [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-framerate",
            str(FPS),
            "-i",
            str(img_path),
            "-t",
            f"{duration:.3f}",
            "-vf",
            f"scale={width}:{height}:flags=lanczos,{fade_vf},setsar=1,format=yuv420p",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-video_track_timescale",
            "15360",
            str(out_mp4),
        ]
    )
    return out_mp4


def _concat_files(paths: List[Path], list_file: Path, out_file: Path, extra_args: List[str]) -> Path:
    lines = [f"file '{str(p.resolve()).replace(chr(39), chr(39)+chr(92)+chr(39)+chr(39))}'\n" for p in paths]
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
    tab_labels: List[Tuple[float, float, str]],
    subtitles: List[Dict],
    credit_badges: List[Tuple[float, float, str]],
) -> Path:
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Brand,Noto Sans Devanagari,36,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,4,148,20,0,1
Style: Credit,Noto Sans Devanagari,24,&H00F2F5FA,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,20,20,0,1
Style: Tab,Noto Sans Devanagari,36,&H00281404,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,20,20,0,1
Style: Sub,Noto Sans Devanagari,66,&H00FFFFFF,&H0056CEFF,&H001A0A01,&H35000000,1,0,0,0,100,100,0,0,1,3,0,5,90,90,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    end_all = _fmt_ass_time(total_dur)

    brand_text = f"दैनिक भारत  •  {_esc_ass(date_hi)}"
    lines.append(f"Dialogue: 2,0:00:00.00,{end_all},Brand,,0,0,0,,{{\\pos(150,62)}}{brand_text}\n")

    for t0, t1, credit in credit_badges:
        if credit:
            c = _esc_ass(credit)[:30]
            sz = "\\fs20" if len(c) > 22 else ""
            lines.append(
                f"Dialogue: 2,{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},Credit,,0,0,0,,"
                f"{{\\pos(1700,62){sz}}}{c}\n"
            )

    for t0, t1, label in tab_labels:
        lbl = _esc_ass(label)[:24]
        sz = "\\fs28" if len(lbl) > 16 else ""
        lines.append(
            f"Dialogue: 2,{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},Tab,,0,0,0,,"
            f"{{\\pos(278,768){sz}}}{lbl}\n"
        )

    for chunk in _chunk_cues(subtitles, line_chars=44, max_lines=2):
        lines.append(
            f"Dialogue: 3,{_fmt_ass_time(chunk['start'])},{_fmt_ass_time(chunk['end'])},Sub,,0,0,0,,"
            f"{{\\pos(960,912)\\xshad-2\\yshad-3}}{chunk['text']}\n"
        )

    ass_path.write_text("".join(lines), encoding="utf-8")
    return ass_path


def _write_short_ass(
    ass_path: Path,
    total_dur: float,
    date_hi: str,
    tab_label: str,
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
Style: Brand,Noto Sans Devanagari,36,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,40,40,0,1
Style: Credit,Noto Sans Devanagari,26,&H00E1D5CB,&H00FFFFFF,&H00090D18,&H33000000,1,0,0,0,100,100,0,0,1,2,1,5,40,40,0,1
Style: Tab,Noto Sans Devanagari,34,&H00281404,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,20,20,0,1
Style: Sub,Noto Sans Devanagari,64,&H00FFFFFF,&H0056CEFF,&H001A0A01,&H35000000,1,0,0,0,100,100,0,0,1,3,0,5,80,80,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    end_all = _fmt_ass_time(total_dur)

    brand_text = f"दैनिक भारत  •  {_esc_ass(date_hi)}"
    lines.append(f"Dialogue: 2,0:00:00.00,{end_all},Brand,,0,0,0,,{{\\pos(562,83)}}{brand_text}\n")

    for t0, t1, credit in credit_badges:
        if credit:
            lines.append(
                f"Dialogue: 2,{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},Credit,,0,0,0,,"
                f"{{\\pos(540,156)}}{_esc_ass(credit)[:34]}\n"
            )

    lines.append(
        f"Dialogue: 2,0:00:00.00,{end_all},Tab,,0,0,0,,{{\\pos(274,1203)}}{_esc_ass(tab_label)[:22]}\n"
    )

    for chunk in _chunk_cues(subtitles, line_chars=23, max_lines=3):
        lines.append(
            f"Dialogue: 3,{_fmt_ass_time(chunk['start'])},{_fmt_ass_time(chunk['end'])},Sub,,0,0,0,,"
            f"{{\\pos(540,1430)\\xshad-2\\yshad-3}}{chunk['text']}\n"
        )

    ass_path.write_text("".join(lines), encoding="utf-8")
    return ass_path


def render_long_bulletin(
    segments_data: List[Dict],
    date_hi: str,
    ticker_items: List[str],
    out_mp4: Path,
    work_dir: Path,
) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    bg_parts: List[Path] = []
    wav_parts: List[Path] = []
    avatar_parts: List[Path] = []
    tab_labels: List[Tuple[float, float, str]] = []
    credit_badges: List[Tuple[float, float, str]] = []
    all_subs: List[Dict] = []

    cursor = 0.0
    for idx, seg in enumerate(segments_data):
        dur = seg["duration"]
        wav_parts.append(seg["wav"])
        avatar_parts.append(seg["avatar_mov"])
        tab_labels.append((cursor, cursor + dur, seg.get("tab_label") or date_hi))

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

    d_av = 448
    mask_png = _make_circle_mask(d_av, work_dir / "av_mask_long.png")
    disc_png = _make_avatar_disc(d_av, work_dir / "av_disc_long.png")
    chrome_over = _make_long_chrome_over(work_dir / "chrome_long_over.png")
    ass_name = "long_overlays.ass"
    _write_long_ass(work_dir / ass_name, total_dur, date_hi, tab_labels, all_subs, credit_badges)

    fc = (
        f"[0:v][1:v]overlay=x=1401:y=221[withdisc];"
        f"[2:v]fps={FPS},scale={d_av}:{d_av}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"pad={d_av}:{d_av}:(ow-iw)/2:oh-ih:color=0x00000000,format=rgba,split[av1][av2];"
        f"[av1]alphaextract,format=gray[ava];"
        f"[3:v]format=gray[cm];"
        f"[ava][cm]blend=all_mode=multiply:shortest=1[fa];"
        f"[av2][fa]alphamerge=eof_action=endall[avcirc];"
        f"[withdisc][avcirc]overlay=x=1401:y=221[withav];"
        f"[withav][4:v]overlay=0:0[withui];"
        f"[withui]ass={ass_name}[vout]"
    )

    _run(
        [
            "ffmpeg",
            "-y",
            "-i", str(full_bg.resolve()),
            "-i", str(disc_png.resolve()),
            "-i", str(full_avatar.resolve()),
            "-loop", "1", "-framerate", str(FPS), "-t", f"{total_dur:.3f}", "-i", str(mask_png.resolve()),
            "-i", str(chrome_over.resolve()),
            "-i", str(full_audio.resolve()),
            "-filter_complex", fc,
            "-map", "[vout]",
            "-map", "5:a",
            "-t", f"{total_dur:.3f}",
            "-r", str(FPS),
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            "-movflags", "+faststart",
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

    d_av = 364
    mask_png = _make_circle_mask(d_av, work_dir / "av_mask_short.png")
    disc_png = _make_avatar_disc(d_av, work_dir / "av_disc_short.png")
    chrome_over = _make_short_chrome_over(work_dir / "chrome_short_over.png")
    ass_name = "short_overlays.ass"
    _write_short_ass(work_dir / ass_name, target_dur, date_hi, "TOP 3 NEWS", cues, credit_badges)

    fc = (
        f"[0:v][1:v]overlay=x=358:y=764[withdisc];"
        f"[2:v]fps={FPS},scale={d_av}:{d_av}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"pad={d_av}:{d_av}:(ow-iw)/2:oh-ih:color=0x00000000,format=rgba,split[av1][av2];"
        f"[av1]alphaextract,format=gray[ava];"
        f"[3:v]format=gray[cm];"
        f"[ava][cm]blend=all_mode=multiply:shortest=1[fa];"
        f"[av2][fa]alphamerge=eof_action=endall[avcirc];"
        f"[withdisc][avcirc]overlay=x=358:y=764[withav];"
        f"[withav][4:v]overlay=0:0[withui];"
        f"[withui]ass={ass_name}[vout]"
    )

    _run(
        [
            "ffmpeg",
            "-y",
            "-i", str(full_bg.resolve()),
            "-i", str(disc_png.resolve()),
            "-i", str(avatar_mov.resolve()),
            "-loop", "1", "-framerate", str(FPS), "-t", f"{target_dur:.3f}", "-i", str(mask_png.resolve()),
            "-i", str(chrome_over.resolve()),
            "-i", str(full_audio.resolve()),
            "-filter_complex", fc,
            "-map", "[vout]",
            "-map", "5:a",
            "-t", f"{target_dur:.3f}",
            "-r", str(FPS),
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            "-movflags", "+faststart",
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

    bg = _make_studio_bg(W, H)
    if bg_image and bg_image.exists():
        with Image.open(bg_image) as raw:
            photo = raw.convert("RGB")
        r = max(W / photo.width, H / photo.height)
        nw, nh = int(photo.width * r), int(photo.height * r)
        photo = photo.resize((nw, nh), Image.Resampling.LANCZOS)
        l, t = (nw - W) // 2, (nh - H) // 2
        photo = photo.crop((l, t, l + W, t + H)).convert("RGBA")
        bg = Image.alpha_composite(photo, Image.new("RGBA", (W, H), (3, 20, 48, 175)))

    # 2x supersampled thumbnail shapes (ribbons, ring, orange date tab)
    hi = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    rd = ImageDraw.Draw(hi)
    rd.polygon(_spts([(0, 0), (125, 0), (0, 145)]), fill=(*ORANGE_DEEP, 235))
    rd.polygon(_spts([(1080, H), (W, 470), (W, H)]), fill=(*ORANGE_GLOW, 225))
    rd.polygon(_spts([(62, 134), (76, 70), (430, 70), (464, 134)]), fill=(*ORANGE_GLOW, 255))
    rd.line(_spts([(76, 70), (430, 70)]), fill=(255, 242, 185, 235), width=_s(2))
    bg = Image.alpha_composite(bg, hi.resize((W, H), Image.Resampling.LANCZOS))

    d_av = 380
    cx, cy = 1015, 365
    disc = Image.open(_make_avatar_disc(d_av, work_dir / "thumb_disc.png")).convert("RGBA")
    bg.alpha_composite(disc, (cx - d_av // 2, cy - d_av // 2))

    body_path = AVATAR_DIR / "body.png"
    mouth_path = AVATAR_DIR / "mouth_A.png"
    if body_path.exists():
        av = Image.open(body_path).convert("RGBA")
        if mouth_path.exists():
            m = Image.open(mouth_path).convert("RGBA").resize(av.size, Image.Resampling.LANCZOS)
            av = Image.alpha_composite(av, m)
        ratio = min(d_av / av.width, d_av / av.height)
        nw, nh = max(2, int(av.width * ratio)), max(2, int(av.height * ratio))
        av = av.resize((nw, nh), Image.Resampling.LANCZOS)
        padded = Image.new("RGBA", (d_av, d_av), (0, 0, 0, 0))
        padded.alpha_composite(av, ((d_av - nw) // 2, d_av - nh))
        cm = Image.open(_make_circle_mask(d_av, work_dir / "thumb_cm.png")).convert("L")
        bg.paste(
            padded,
            (cx - d_av // 2, cy - d_av // 2),
            Image.composite(padded.split()[3], Image.new("L", (d_av, d_av), 0), cm),
        )

    # Crisp 2x supersampled gold ring on top (no blurry glint dot)
    ring_hi = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    _draw_crisp_gold_circle_ring(ring_hi, cx, cy, d_av // 2 + 2, thickness=10)
    bg = Image.alpha_composite(bg, ring_hi.resize((W, H), Image.Resampling.LANCZOS))

    base_png = work_dir / "thumb_base.png"
    bg.convert("RGB").save(base_png, format="PNG")

    wrapped = "\\N".join(_esc_ass(x) for x in _wrap_lines(headline_hi, max_chars=13)[:3])
    ass_text = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Tag,Noto Sans Devanagari,36,&H00281404,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,40,40,0,1
Style: Main,Noto Sans Devanagari,104,&H00FFFFFF,&H00FFFFFF,&H001A0A01,&H35000000,1,0,0,0,100,100,0,0,1,5,4,7,64,490,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 1,0:00:00.00,0:00:05.00,Tag,,0,0,0,,{{\\pos(262,102)}}{_esc_ass(date_hi)}
Dialogue: 1,0:00:00.00,0:00:05.00,Main,,0,0,0,,{{\\pos(64,196)}}{wrapped}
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