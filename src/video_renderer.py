import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFilter

from diagram_renderer import render_diagram_clip
from sound_fx import build_sfx_track, generate_ambient_bed

BG_MUSIC_PATH = Path("assets/bg_music.mp3")
AVATAR_DIR = Path("assets/avatar")
FPS = 30
SS = 2

# Minimal White + Black + Crimson Red editorial palette
WHITE = (255, 255, 255)
OFFWHITE = (248, 247, 244)
BORDER_GRAY = (224, 221, 214)
DOT_GRAY = (226, 224, 218)
BLACK = (17, 17, 17)
RED = (220, 38, 38)          # #DC2626

ASS_BLACK = "&H00111111"
ASS_RED = "&H002626DC"       # BGR of #DC2626


def _s(v: float) -> int:
    return int(round(v * SS))


def _sbox(box: List[float]) -> List[int]:
    return [_s(v) for v in box]


def _run(cmd: List[str], cwd: Optional[Path] = None) -> None:
    proc = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        err = proc.stderr.decode(errors="ignore")[-1600:]
        raise RuntimeError(f"Command failed ({cmd[0]}):\n{err}")


def _fmt_ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _esc_ass(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def _highlight_keywords_ass(raw_line: str, keywords: List[str], base_col: str = ASS_BLACK) -> str:
    """Highlights keywords in crisp crimson red without corrupting ASS tags or Indic matras."""
    esc = _esc_ass(raw_line)
    if not keywords:
        return esc
    cleaned = sorted(
        {k.strip() for k in keywords if k and len(k.strip()) >= 3},
        key=len,
        reverse=True,
    )
    for kw in cleaned[:8]:
        ek = _esc_ass(kw)
        if not ek or "{" in ek or "\\" in ek:
            continue
        is_ascii = all(ord(ch) < 128 for ch in ek)
        if is_ascii:
            pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(ek)}(?![A-Za-z0-9])", re.I)
        else:
            pat = re.compile(re.escape(ek))
        esc = pat.sub(lambda m: f"{{\\c{ASS_RED}&}}{m.group(0)}{{\\c{base_col}&}}", esc)
    return esc


def _wrap_lines(text: str, max_chars: int) -> List[str]:
    words = (text or "").strip().split()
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


def _chunk_cues(cues: List[Dict], line_chars: int, max_lines: int, keywords: List[str]) -> List[Dict]:
    out: List[Dict] = []
    for cue in cues:
        kws = cue.get("keywords") or keywords
        lines = _wrap_lines(cue["text"], line_chars)
        if not lines:
            continue
        groups = [lines[i : i + max_lines] for i in range(0, len(lines), max_lines)]
        group_texts = ["\\N".join(_highlight_keywords_ass(x, kws) for x in g) for g in groups]
        weights = [max(1, sum(len(x) for x in g)) for g in groups]
        total_w = sum(weights)
        span = max(0.25, cue["end"] - cue["start"])
        acc = cue["start"]
        for i, gt in enumerate(group_texts):
            end = cue["end"] if i == len(group_texts) - 1 else acc + span * (weights[i] / total_w)
            out.append({"start": acc, "end": end, "text": gt})
            acc = end
    return out


def _make_white_bg(width: int, height: int) -> Image.Image:
    W, H = width * SS, height * SS
    canvas = Image.new("RGBA", (W, H), (*WHITE, 255))
    d = ImageDraw.Draw(canvas)
    for y in range(24, height, 32):
        for x in range(24, width, 32):
            d.ellipse(_sbox([x - 1, y - 1, x + 1, y + 1]), fill=(*DOT_GRAY, 255))
    return canvas.resize((width, height), Image.Resampling.LANCZOS)


def _get_cached_bg(width: int, height: int, work_dir: Path) -> Image.Image:
    p = work_dir / f"white_bg_{width}x{height}.png"
    if not p.exists():
        _make_white_bg(width, height).save(p)
    return Image.open(p).convert("RGBA")


def _make_rounded_mask(bw: int, bh: int, radius: int) -> Image.Image:
    hi = Image.new("L", (bw * SS, bh * SS), 0)
    ImageDraw.Draw(hi).rounded_rectangle([0, 0, bw * SS - 1, bh * SS - 1], radius=radius * SS, fill=255)
    return hi.resize((bw, bh), Image.Resampling.LANCZOS)


def _make_circle_mask(diameter: int, out_png: Path) -> Path:
    hi = diameter * 4
    m = Image.new("L", (hi, hi), 0)
    ImageDraw.Draw(m).ellipse([2, 2, hi - 3, hi - 3], fill=255)
    m.resize((diameter, diameter), Image.Resampling.LANCZOS).save(out_png)
    return out_png


def _make_avatar_disc(diameter: int, out_png: Path) -> Path:
    hi = diameter * SS
    disc = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    ImageDraw.Draw(disc).ellipse([2, 2, hi - 3, hi - 3], fill=(*OFFWHITE, 255))
    disc.resize((diameter, diameter), Image.Resampling.LANCZOS).save(out_png)
    return out_png


def _make_long_chrome(out_png: Path) -> Path:
    W, H = 1920, 1080
    ui = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(ui)

    # Top crisp hairline divider
    d.line([(_s(68), _s(98)), (_s(1852), _s(98))], fill=(*BORDER_GRAY, 255), width=_s(2))
    # Small red live dot on top-left
    d.ellipse(_sbox([68, 42, 92, 66]), fill=(*RED, 255))

    # Crisp red ring around circular avatar (cx=1628, cy=420, r=226)
    cx, cy, r = 1628, 420, 226
    d.ellipse(_sbox([cx - r, cy - r, cx + r, cy + r]), outline=(*RED, 255), width=_s(8))
    d.ellipse(_sbox([cx - r - 8, cy - r - 8, cx + r + 8, cy + r + 8]), outline=(*BORDER_GRAY, 255), width=_s(2))

    # Clean bottom editorial divider (ZERO box behind subtitles — pure white bg!)
    d.line([(_s(68), _s(746)), (_s(1852), _s(746))], fill=(*BORDER_GRAY, 255), width=_s(2))
    # Red accent bar above headline/story tag on left
    d.rectangle(_sbox([68, 743, 210, 749]), fill=(*RED, 255))

    ui.resize((W, H), Image.Resampling.LANCZOS).save(out_png)
    return out_png


def _make_short_chrome(out_png: Path) -> Path:
    W, H = 1080, 1920
    ui = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(ui)

    # Top crisp bar
    d.line([(_s(54), _s(128)), (_s(1026), _s(128))], fill=(*BORDER_GRAY, 255), width=_s(2))
    d.ellipse(_sbox([54, 66, 78, 90]), fill=(*RED, 255))

    # Crisp red ring around centered circular avatar (cx=540, cy=990, r=182)
    cx, cy, r = 540, 990, 182
    d.ellipse(_sbox([cx - r, cy - r, cx + r, cy + r]), outline=(*RED, 255), width=_s(8))
    d.ellipse(_sbox([cx - r - 8, cy - r - 8, cx + r + 8, cy + r + 8]), outline=(*BORDER_GRAY, 255), width=_s(2))

    # Clean divider above captions (0% box opacity!)
    d.line([(_s(54), _s(1218)), (_s(1026), _s(1218))], fill=(*BORDER_GRAY, 255), width=_s(2))
    d.rectangle(_sbox([460, 1215, 620, 1221]), fill=(*RED, 255))

    ui.resize((W, H), Image.Resampling.LANCZOS).save(out_png)
    return out_png


def _compose_photo_card(src_path: Path, out_png: Path, width: int, height: int, work_dir: Path) -> Path:
    canvas = _get_cached_bg(width, height, work_dir).copy()
    if width > height:
        bx, by, bw, bh = 68, 118, 1272, 602
    else:
        bx, by, bw, bh = 54, 188, 972, 570

    with Image.open(src_path) as raw:
        img = raw.convert("RGB")

    src_ratio = img.width / max(1, img.height)
    box_ratio = bw / bh
    if 0.62 <= src_ratio / box_ratio <= 1.65:
        r = max(bw / img.width, bh / img.height)
        nw, nh = int(img.width * r), int(img.height * r)
        card = img.resize((nw, nh), Image.Resampling.LANCZOS)
        l, t = (nw - bw) // 2, (nh - bh) // 2
        card = card.crop((l, t, l + bw, t + bh)).convert("RGBA")
    else:
        bg_r = max(bw / img.width, bh / img.height)
        bg = img.resize((int(img.width * bg_r), int(img.height * bg_r)), Image.Resampling.LANCZOS)
        l, t = (bg.width - bw) // 2, (bg.height - bh) // 2
        card = bg.crop((l, t, l + bw, t + bh)).filter(ImageFilter.GaussianBlur(radius=24)).convert("RGBA")
        card = Image.alpha_composite(card, Image.new("RGBA", (bw, bh), (255, 255, 255, 165)))
        fg_r = min(bw / img.width, bh / img.height)
        fw, fh = max(2, int(img.width * fg_r)), max(2, int(img.height * fg_r))
        card.alpha_composite(img.resize((fw, fh), Image.Resampling.LANCZOS).convert("RGBA"), ((bw - fw) // 2, (bh - fh) // 2))

    # Subtle shadow + crisp light frame border
    sh = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([bx + 2, by + 8, bx + bw - 2, by + bh + 10], radius=22, fill=(0, 0, 0, 26))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=10))
    canvas = Image.alpha_composite(canvas, sh)

    mask = _make_rounded_mask(bw, bh, radius=20)
    canvas.paste(card, (bx, by), mask)

    border = Image.new("RGBA", (width * SS, height * SS), (0, 0, 0, 0))
    ImageDraw.Draw(border).rounded_rectangle(_sbox([bx, by, bx + bw, by + bh]), radius=_s(20), outline=(*BORDER_GRAY, 255), width=_s(2))
    canvas = Image.alpha_composite(canvas, border.resize((width, height), Image.Resampling.LANCZOS))

    canvas.convert("RGB").save(out_png, format="PNG")
    return out_png


def _make_asset_clip(
    asset: Optional[Dict],
    duration: float,
    out_mp4: Path,
    width: int,
    height: int,
    date_display: str,
    cfg: Dict,
    work_dir: Path,
) -> Path:
    duration = max(0.5, duration)
    if asset and asset["type"] == "diagram":
        return render_diagram_clip(asset["diagram"], duration, out_mp4, width, height, cfg, work_dir, fps=FPS)

    if asset and asset["type"] == "video":
        vf = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height},fps={FPS},setsar=1,format=yuv420p"
        )
        _run([
            "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(asset["path"]),
            "-t", f"{duration:.3f}", "-vf", vf, "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
            "-video_track_timescale", "15360", str(out_mp4),
        ])
        return out_mp4

    if asset and asset["type"] in ("image", "article_image"):
        img_path = _compose_photo_card(asset["path"], work_dir / f"card_{out_mp4.stem}.png", width, height, work_dir)
    else:
        # Clean white headline explainer card
        headline = (asset or {}).get("headline") or cfg["brand"]
        src_name = (asset or {}).get("source_name") or cfg["brand"]
        diag = {
            "diagram_type": "stat_callout" if len(headline) <= 22 else "bullet_flow",
            "title": src_name,
            "items": [{"label": headline, "detail": f"{src_name}  •  {date_display}"}],
        }
        return render_diagram_clip(diag, duration, out_mp4, width, height, cfg, work_dir, fps=FPS)

    _run([
        "ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-i", str(img_path),
        "-t", f"{duration:.3f}", "-vf", f"scale={width}:{height}:flags=lanczos,setsar=1,format=yuv420p",
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-video_track_timescale", "15360", str(out_mp4),
    ])
    return out_mp4


def _join_with_xfade(clips: List[Path], target_durs: List[float], out_mp4: Path, transition_d: float = 0.35) -> Path:
    """
    Smooth float-precision FFmpeg xfade transitions between visuals within one story!
    Each non-final clip was rendered with `target_dur + transition_d` so total duration is EXACT.
    """
    if len(clips) == 1:
        _run([
            "ffmpeg", "-y", "-i", str(clips[0]),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
            "-video_track_timescale", "15360", str(out_mp4),
        ])
        return out_mp4

    inputs = []
    for c in clips:
        inputs += ["-i", str(c)]

    transitions = ["smoothleft", "fade", "wipeleft"]
    fc_parts = []
    prev_label = "[0:v]"
    offset = 0.0
    for i in range(1, len(clips)):
        offset += target_durs[i - 1]
        out_label = f"[v{i}]" if i < len(clips) - 1 else "[vout]"
        tr = transitions[(i - 1) % len(transitions)]
        fc_parts.append(
            f"{prev_label}[{i}:v]xfade=transition={tr}:duration={transition_d:.2f}:offset={offset:.3f}{out_label}"
        )
        prev_label = out_label

    _run([
        "ffmpeg", "-y", *inputs,
        "-filter_complex", ";".join(fc_parts),
        "-map", "[vout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p", "-video_track_timescale", "15360",
        str(out_mp4),
    ])
    return out_mp4


def _concat_files(paths: List[Path], list_file: Path, out_file: Path, extra_args: List[str]) -> Path:
    lines = [f"file '{str(p.resolve()).replace(chr(39), chr(39)+chr(92)+chr(39)+chr(39))}'\n" for p in paths]
    list_file.write_text("".join(lines), encoding="utf-8")
    _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file), *extra_args, str(out_file)])
    return out_file


def _mix_audio_with_sfx(voice_wav: Path, sfx_wav: Path, ambient_wav: Path, duration: float, out_m4a: Path) -> Path:
    bed = BG_MUSIC_PATH if (BG_MUSIC_PATH.exists() and BG_MUSIC_PATH.stat().st_size > 10_000) else ambient_wav
    fade_start = max(0.0, duration - 2.0)
    fc = (
        f"[1:a]volume=0.14,afade=t=out:st={fade_start:.2f}:d=2.0[bg];"
        f"[2:a]volume=0.55[sfx];"
        f"[0:a]volume=1.08[vo];"
        f"[vo][bg][sfx]amix=inputs=3:duration=first:dropout_transition=2:normalize=0,"
        f"alimiter=limit=0.95[aout]"
    )
    _run([
        "ffmpeg", "-y",
        "-i", str(voice_wav),
        "-stream_loop", "-1", "-i", str(bed),
        "-i", str(sfx_wav),
        "-t", f"{duration:.3f}",
        "-filter_complex", fc,
        "-map", "[aout]",
        "-c:a", "aac", "-b:a", "160k",
        str(out_m4a),
    ])
    return out_m4a


def _write_long_ass(
    ass_path: Path,
    total_dur: float,
    date_display: str,
    cfg: Dict,
    tab_labels: List[Tuple[float, float, str]],
    subtitles: List[Dict],
    credit_badges: List[Tuple[float, float, str]],
) -> Path:
    font = cfg["font"]
    brand_fs = 30 if cfg["lang"] == "ml" else 34
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Brand,{font},{brand_fs},{ASS_BLACK},{ASS_BLACK},&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,4,108,20,0,1
Style: Date,{font},26,&H00665E5A,&H00665E5A,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,6,20,68,0,1
Style: Credit,{font},24,&H00665E5A,&H00665E5A,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,6,20,68,0,1
Style: Tag,{font},28,{ASS_RED},{ASS_RED},&H00000000,&H00000000,1,0,0,0,100,100,1,0,1,0,0,7,68,20,0,1
Style: Sub,{font},{cfg['long_font_size']},{ASS_BLACK},{ASS_RED},&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,80,80,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    end_all = _fmt_ass_time(total_dur)

    lines.append(f"Dialogue: 2,0:00:00.00,{end_all},Brand,,0,0,0,,{{\\pos(108,54)}}{_esc_ass(cfg['brand'])}\n")
    lines.append(f"Dialogue: 2,0:00:00.00,{end_all},Date,,0,0,0,,{{\\pos(1852,54)}}{_esc_ass(date_display)}\n")

    for t0, t1, credit in credit_badges:
        if credit:
            lines.append(
                f"Dialogue: 2,{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},Credit,,0,0,0,,"
                f"{{\\pos(1852,695)}}{_esc_ass(credit)[:34]}\n"
            )

    for t0, t1, label in tab_labels:
        lines.append(
            f"Dialogue: 2,{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},Tag,,0,0,0,,"
            f"{{\\pos(68,764)}}{_esc_ass(label)[:32]}\n"
        )

    for chunk in _chunk_cues(subtitles, line_chars=cfg["long_line_chars"], max_lines=2, keywords=[]):
        lines.append(
            f"Dialogue: 3,{_fmt_ass_time(chunk['start'])},{_fmt_ass_time(chunk['end'])},Sub,,0,0,0,,"
            f"{{\\pos(960,916)\\fad(110,70)}}{chunk['text']}\n"
        )

    ass_path.write_text("".join(lines), encoding="utf-8")
    return ass_path


def _write_short_ass(
    ass_path: Path,
    total_dur: float,
    date_display: str,
    cfg: Dict,
    tab_labels: List[Tuple[float, float, str]],
    subtitles: List[Dict],
    credit_badges: List[Tuple[float, float, str]],
) -> Path:
    font = cfg["font"]
    brand_fs = 30 if cfg["lang"] == "ml" else 34
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Brand,{font},{brand_fs},{ASS_BLACK},{ASS_BLACK},&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,4,92,20,0,1
Style: Date,{font},26,&H00665E5A,&H00665E5A,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,6,20,54,0,1
Style: Credit,{font},24,&H00665E5A,&H00665E5A,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,40,40,0,1
Style: Tag,{font},28,{ASS_RED},{ASS_RED},&H00000000,&H00000000,1,0,0,0,100,100,1,0,1,0,0,5,40,40,0,1
Style: Sub,{font},{cfg['short_font_size']},{ASS_BLACK},{ASS_RED},&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,68,68,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    end_all = _fmt_ass_time(total_dur)

    lines.append(f"Dialogue: 2,0:00:00.00,{end_all},Brand,,0,0,0,,{{\\pos(92,78)}}{_esc_ass(cfg['brand'])}\n")
    lines.append(f"Dialogue: 2,0:00:00.00,{end_all},Date,,0,0,0,,{{\\pos(1026,78)}}{_esc_ass(date_display)}\n")

    for t0, t1, credit in credit_badges:
        if credit:
            lines.append(
                f"Dialogue: 2,{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},Credit,,0,0,0,,"
                f"{{\\pos(540,158)}}{_esc_ass(credit)[:34]}\n"
            )

    for t0, t1, label in tab_labels:
        lines.append(
            f"Dialogue: 2,{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},Tag,,0,0,0,,"
            f"{{\\pos(540,1258)}}{_esc_ass(label)[:28]}\n"
        )

    for chunk in _chunk_cues(subtitles, line_chars=cfg["short_line_chars"], max_lines=3, keywords=[]):
        lines.append(
            f"Dialogue: 3,{_fmt_ass_time(chunk['start'])},{_fmt_ass_time(chunk['end'])},Sub,,0,0,0,,"
            f"{{\\pos(540,1455)\\fad(100,60)}}{chunk['text']}\n"
        )

    ass_path.write_text("".join(lines), encoding="utf-8")
    return ass_path


def render_long_bulletin(
    segments_data: List[Dict],
    date_display: str,
    cfg: Dict,
    out_mp4: Path,
    work_dir: Path,
) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    seg_bgs, wav_parts, avatar_parts = [], [], []
    tab_labels, credit_badges, all_subs = [], [], []
    sfx_events: List[Tuple[float, str]] = [(0.0, "chime")]
    tr_d = 0.35

    cursor = 0.0
    for idx, seg in enumerate(segments_data):
        dur = seg["duration"]
        if idx > 0:
            sfx_events.append((cursor, "chime" if idx == len(segments_data) - 1 else "whoosh"))

        wav_parts.append(seg["wav"])
        avatar_parts.append(seg["avatar_mov"])
        tab_labels.append((cursor, cursor + dur, seg.get("tab_label") or date_display))

        kws = seg.get("keywords") or []
        for c in seg["cues"]:
            all_subs.append({"start": cursor + c["start"], "end": cursor + c["end"], "text": c["text"], "keywords": kws})

        assets = seg["assets"] or [None]
        part_durs = [dur / len(assets)] * len(assets)
        sub_clips: List[Path] = []
        p_cursor = cursor

        for j, asset in enumerate(assets):
            render_d = part_durs[j] + (tr_d if j < len(assets) - 1 else 0.0)
            c_out = work_dir / f"seg_{idx}_p_{j}.mp4"
            _make_asset_clip(asset, render_d, c_out, 1920, 1080, date_display, cfg, work_dir)
            sub_clips.append(c_out)
            if j > 0:
                sfx_events.append((p_cursor, "pop" if (asset and asset.get("type") == "diagram") else "whoosh"))
            elif asset and asset.get("type") == "diagram" and idx > 0:
                sfx_events.append((p_cursor + 0.12, "pop"))
            if asset and asset.get("credit_short"):
                credit_badges.append((p_cursor, p_cursor + part_durs[j], asset["credit_short"]))
            p_cursor += part_durs[j]

        # Smooth xfade inside this story + crisp white flash transition between stories
        seg_joined = work_dir / f"seg_joined_{idx}.mp4"
        _join_with_xfade(sub_clips, part_durs, seg_joined, transition_d=tr_d)
        seg_faded = work_dir / f"seg_faded_{idx}.mp4"
        fo_st = max(0.25, dur - 0.18)
        _run([
            "ffmpeg", "-y", "-i", str(seg_joined),
            "-vf", f"fade=t=in:st=0:d=0.22:color=white,fade=t=out:st={fo_st:.2f}:d=0.18:color=white",
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
            "-video_track_timescale", "15360", str(seg_faded),
        ])
        seg_bgs.append(seg_faded)
        cursor += dur

    total_dur = cursor
    full_bg = _concat_files(seg_bgs, work_dir / "bg_long.txt", work_dir / "bg_long.mp4", ["-c", "copy"])
    full_wav = _concat_files(wav_parts, work_dir / "wav_long.txt", work_dir / "wav_long.wav", ["-c:a", "pcm_s16le"])
    full_avatar = _concat_files(avatar_parts, work_dir / "av_long.txt", work_dir / "av_long.mov", ["-c", "copy"])

    ambient_wav = generate_ambient_bed(work_dir / "ambient.wav")
    sfx_wav = build_sfx_track(total_dur, sfx_events, work_dir / "sfx_long.wav")
    full_audio = _mix_audio_with_sfx(full_wav, sfx_wav, ambient_wav, total_dur, work_dir / "audio_long.m4a")

    d_av = 446
    mask_png = _make_circle_mask(d_av, work_dir / "av_mask_long.png")
    disc_png = _make_avatar_disc(d_av, work_dir / "av_disc_long.png")
    chrome_png = _make_long_chrome(work_dir / "chrome_long.png")
    ass_name = "long_overlays.ass"
    _write_long_ass(work_dir / ass_name, total_dur, date_display, cfg, tab_labels, all_subs, credit_badges)

    # White editorial background + smooth red bottom progress bar + crisp avatar medallion + zero-box black/red text
    fc = (
        f"[0:v][1:v]overlay=x=1405:y=197[withdisc];"
        f"[2:v]fps={FPS},scale={d_av}:{d_av}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"pad={d_av}:{d_av}:(ow-iw)/2:oh-ih:color=0x00000000,format=rgba,split[av1][av2];"
        f"[av1]alphaextract,format=gray[ava];"
        f"[3:v]format=gray[cm];"
        f"[ava][cm]blend=all_mode=multiply:shortest=1[fa];"
        f"[av2][fa]alphamerge=eof_action=endall[avcirc];"
        f"[withdisc][avcirc]overlay=x=1405:y=197[withav];"
        f"[withav][4:v]overlay=0:0[withui];"
        f"color=c=#DC2626:s=1920x6:r={FPS}[pbar];"
        f"[withui][pbar]overlay=x='-W+(W*t/{total_dur:.3f})':y=1074:shortest=1:eval=frame[withbar];"
        f"[withbar]ass={ass_name}[vout]"
    )

    _run([
        "ffmpeg", "-y",
        "-i", str(full_bg.resolve()),
        "-i", str(disc_png.resolve()),
        "-i", str(full_avatar.resolve()),
        "-loop", "1", "-framerate", str(FPS), "-t", f"{total_dur:.3f}", "-i", str(mask_png.resolve()),
        "-i", str(chrome_png.resolve()),
        "-i", str(full_audio.resolve()),
        "-filter_complex", fc,
        "-map", "[vout]", "-map", "5:a",
        "-t", f"{total_dur:.3f}", "-r", str(FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart",
        str(out_mp4.resolve()),
    ], cwd=work_dir)
    return out_mp4


def render_short_video(
    short_segments_data: List[Dict],
    date_display: str,
    cfg: Dict,
    out_mp4: Path,
    work_dir: Path,
) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    bg_parts, wav_parts, avatar_parts = [], [], []
    tab_labels, credit_badges, all_subs = [], [], []
    sfx_events: List[Tuple[float, str]] = [(0.0, "chime")]

    cursor = 0.0
    for idx, seg in enumerate(short_segments_data):
        dur = seg["duration"]
        if idx > 0:
            sfx_events.append((cursor, "whoosh"))
        wav_parts.append(seg["wav"])
        avatar_parts.append(seg["avatar_mov"])
        tab_labels.append((cursor, cursor + dur, seg.get("tab_label") or cfg["short_tab"]))

        kws = seg.get("keywords") or []
        for c in seg["cues"]:
            all_subs.append({"start": cursor + c["start"], "end": cursor + c["end"], "text": c["text"], "keywords": kws})

        asset = seg.get("asset")
        raw_p = work_dir / f"short_raw_{idx}.mp4"
        _make_asset_clip(asset, dur, raw_p, 1080, 1920, date_display, cfg, work_dir)
        faded_p = work_dir / f"short_faded_{idx}.mp4"
        fo_st = max(0.25, dur - 0.16)
        _run([
            "ffmpeg", "-y", "-i", str(raw_p),
            "-vf", f"fade=t=in:st=0:d=0.20:color=white,fade=t=out:st={fo_st:.2f}:d=0.16:color=white",
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
            "-video_track_timescale", "15360", str(faded_p),
        ])
        bg_parts.append(faded_p)
        if asset and asset.get("credit_short"):
            credit_badges.append((cursor, cursor + dur, asset["credit_short"]))
        cursor += dur

    total_dur = min(cursor, 59.5)
    full_bg = _concat_files(bg_parts, work_dir / "bg_short.txt", work_dir / "bg_short.mp4", ["-c", "copy"])
    full_wav = _concat_files(wav_parts, work_dir / "wav_short.txt", work_dir / "wav_short.wav", ["-c:a", "pcm_s16le"])
    full_avatar = _concat_files(avatar_parts, work_dir / "av_short.txt", work_dir / "av_short.mov", ["-c", "copy"])

    ambient_wav = generate_ambient_bed(work_dir / "ambient_short.wav")
    sfx_wav = build_sfx_track(total_dur, sfx_events, work_dir / "sfx_short.wav")
    full_audio = _mix_audio_with_sfx(full_wav, sfx_wav, ambient_wav, total_dur, work_dir / "audio_short.m4a")

    d_av = 360
    mask_png = _make_circle_mask(d_av, work_dir / "av_mask_short.png")
    disc_png = _make_avatar_disc(d_av, work_dir / "av_disc_short.png")
    chrome_png = _make_short_chrome(work_dir / "chrome_short.png")
    ass_name = "short_overlays.ass"
    _write_short_ass(work_dir / ass_name, total_dur, date_display, cfg, tab_labels, all_subs, credit_badges)

    fc = (
        f"[0:v][1:v]overlay=x=360:y=810[withdisc];"
        f"[2:v]fps={FPS},scale={d_av}:{d_av}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"pad={d_av}:{d_av}:(ow-iw)/2:oh-ih:color=0x00000000,format=rgba,split[av1][av2];"
        f"[av1]alphaextract,format=gray[ava];"
        f"[3:v]format=gray[cm];"
        f"[ava][cm]blend=all_mode=multiply:shortest=1[fa];"
        f"[av2][fa]alphamerge=eof_action=endall[avcirc];"
        f"[withdisc][avcirc]overlay=x=360:y=810[withav];"
        f"[withav][4:v]overlay=0:0[withui];"
        f"color=c=#DC2626:s=1080x8:r={FPS}[pbar];"
        f"[withui][pbar]overlay=x='-W+(W*t/{total_dur:.3f})':y=0:shortest=1:eval=frame[withbar];"
        f"[withbar]ass={ass_name}[vout]"
    )

    _run([
        "ffmpeg", "-y",
        "-i", str(full_bg.resolve()),
        "-i", str(disc_png.resolve()),
        "-i", str(full_avatar.resolve()),
        "-loop", "1", "-framerate", str(FPS), "-t", f"{total_dur:.3f}", "-i", str(mask_png.resolve()),
        "-i", str(chrome_png.resolve()),
        "-i", str(full_audio.resolve()),
        "-filter_complex", fc,
        "-map", "[vout]", "-map", "5:a",
        "-t", f"{total_dur:.3f}", "-r", str(FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart",
        str(out_mp4.resolve()),
    ], cwd=work_dir)
    return out_mp4


def render_thumbnail(
    headline: str,
    highlights: List[str],
    date_display: str,
    cfg: Dict,
    bg_image: Optional[Path],
    out_jpg: Path,
    work_dir: Path,
) -> Path:
    W, H = 1280, 720
    font = cfg["font"]
    work_dir.mkdir(parents=True, exist_ok=True)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)

    bg = _make_white_bg(W, H)
    if bg_image and bg_image.exists():
        with Image.open(bg_image) as raw:
            photo = raw.convert("RGB")
        r = max(W / photo.width, H / photo.height)
        nw, nh = int(photo.width * r), int(photo.height * r)
        photo = photo.resize((nw, nh), Image.Resampling.LANCZOS)
        l, t = (nw - W) // 2, (nh - H) // 2
        photo = photo.crop((l, t, l + W, t + H)).convert("RGBA")
        # Clean bright white editorial fade so black/red headline pops massively!
        fade = Image.new("RGBA", (W, H), (255, 255, 255, 205))
        bg = Image.alpha_composite(photo, fade)

    hi = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(hi)
    d.rectangle(_sbox([0, 0, W, 12]), fill=(*RED, 255))
    d.rounded_rectangle(_sbox([62, 66, 420, 126]), radius=_s(30), fill=(*RED, 255))
    bg = Image.alpha_composite(bg, hi.resize((W, H), Image.Resampling.LANCZOS))

    d_av = 368
    cx, cy = 1020, 380
    disc = Image.open(_make_avatar_disc(d_av, work_dir / "thumb_disc.png")).convert("RGBA")
    bg.alpha_composite(disc, (cx - d_av // 2, cy - d_av // 2))

    body_path = AVATAR_DIR / "body.png"
    mouth_path = AVATAR_DIR / "mouth_A.png"
    if body_path.exists():
        av = Image.open(body_path).convert("RGBA")
        if mouth_path.exists():
            av = Image.alpha_composite(av, Image.open(mouth_path).convert("RGBA").resize(av.size, Image.Resampling.LANCZOS))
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

    ring_hi = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    ImageDraw.Draw(ring_hi).ellipse(_sbox([cx - d_av // 2, cy - d_av // 2, cx + d_av // 2, cy + d_av // 2]), outline=(*RED, 255), width=_s(10))
    bg = Image.alpha_composite(bg, ring_hi.resize((W, H), Image.Resampling.LANCZOS))

    base_png = work_dir / "thumb_base.png"
    bg.convert("RGB").save(base_png, format="PNG")

    wrapped = "\\N".join(_highlight_keywords_ass(x, highlights) for x in _wrap_lines(headline, max_chars=cfg["thumb_chars"])[:3])
    tag_fs = 26 if cfg["lang"] == "ml" else 30
    ass_text = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Tag,{font},{tag_fs},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,20,20,0,1
Style: Main,{font},{cfg['thumb_size']},{ASS_BLACK},{ASS_RED},&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,7,62,480,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 1,0:00:00.00,0:00:05.00,Tag,,0,0,0,,{{\\pos(241,96)}}{_esc_ass(date_display)}
Dialogue: 1,0:00:00.00,0:00:05.00,Main,,0,0,0,,{{\\pos(62,175)}}{wrapped}
"""
    ass_name = "thumb.ass"
    (work_dir / ass_name).write_text(ass_text, encoding="utf-8")

    _run([
        "ffmpeg", "-y", "-i", str(base_png.resolve()),
        "-vf", f"ass={ass_name}", "-frames:v", "1", "-q:v", "2", str(out_jpg.resolve()),
    ], cwd=work_dir)
    return out_jpg
