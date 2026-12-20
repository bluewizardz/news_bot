import subprocess
from pathlib import Path
from typing import Dict, List, Optional
from PIL import Image, ImageDraw

SS = 2
BG_WHITE = (255, 255, 255)
CARD_OFFWHITE = (248, 247, 244)
BORDER_LIGHT = (224, 221, 214)
INK_BLACK = (17, 17, 17)
RED = (220, 38, 38)       # #DC2626
RED_SOFT = (254, 226, 226)
GRAY_DARK = (90, 94, 102)
BAR_MUTED = (38, 38, 42)


def _s(v: float) -> int:
    return int(round(v * SS))


def _sbox(box: List[float]) -> List[int]:
    return [_s(v) for v in box]


def _esc_ass(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def _wrap(text: str, max_chars: int) -> List[str]:
    words = (text or "").strip().split()
    lines, cur, cl = [], [], 0
    for w in words:
        add = len(w) + (1 if cur else 0)
        if cur and cl + add > max_chars:
            lines.append(" ".join(cur))
            cur, cl = [w], len(w)
        else:
            cur.append(w)
            cl += add
    if cur:
        lines.append(" ".join(cur))
    return lines


def _run(cmd: List[str], cwd: Optional[Path] = None) -> None:
    proc = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(f"Diagram render failed:\n{proc.stderr.decode(errors='ignore')[-1200:]}")


def _new_card_canvas(w: int, h: int, pad_box: List[float]) -> Image.Image:
    canvas = Image.new("RGBA", (w * SS, h * SS), (*BG_WHITE, 255))
    d = ImageDraw.Draw(canvas)
    # Subtle editorial dot texture outside card
    for y in range(24, h, 32):
        for x in range(24, w, 32):
            d.ellipse(_sbox([x - 1, y - 1, x + 1, y + 1]), fill=(230, 228, 222, 255))
    x0, y0, x1, y1 = pad_box
    d.rounded_rectangle(_sbox([x0, y0, x1, y1]), radius=_s(20), fill=(*CARD_OFFWHITE, 255), outline=(*BORDER_LIGHT, 255), width=_s(2))
    # Crisp red top rule
    d.rectangle(_sbox([x0, y0, x0 + 180, y0 + 7]), fill=(*RED, 255))
    return canvas


def _ass_header(w: int, h: int, font: str) -> str:
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Kicker,{font},26,&H002626DC,&H002626DC,&H00000000,&H00000000,1,0,0,0,100,100,1,0,1,0,0,7,0,0,0,1
Style: Title,{font},44,&H00111111,&H00111111,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
Style: BigStat,{font},116,&H002626DC,&H002626DC,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
Style: Body,{font},34,&H00111111,&H00111111,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,4,0,0,0,1
Style: BodyC,{font},32,&H00111111,&H00111111,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
Style: Muted,{font},27,&H00665E5A,&H00665E5A,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,4,0,0,0,1
Style: Num,{font},40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
Style: Val,{font},30,&H002626DC,&H002626DC,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,4,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _ease_out_cubic(t: float) -> float:
    return 1.0 - (1.0 - max(0.0, min(1.0, t))) ** 3


def render_diagram_clip(
    diagram: Dict,
    duration: float,
    out_mp4: Path,
    width: int,
    height: int,
    cfg: Dict,
    work_dir: Path,
    fps: int = 30,
) -> Path:
    """
    Renders a crisp white/black/red editorial explainer diagram video clip.
    Supports: stat_callout, bar_chart (smooth animated growing bars!), timeline, comparison, bullet_flow.
    """
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    dtype = (diagram.get("diagram_type") or "bullet_flow").strip().lower()
    title = (diagram.get("title") or cfg["kicker"]).strip()
    items = [it for it in (diagram.get("items") or []) if (it.get("label") or it.get("detail"))]
    if not items:
        dtype = "bullet_flow"
        items = [{"label": title, "detail": "", "numeric_value": None}]

    if dtype == "bar_chart":
        vals = [float(it.get("numeric_value") or 0) for it in items[:4]]
        if not vals or max(vals) <= 0:
            dtype = "bullet_flow"

    is_wide = width > height
    font = cfg["font"]
    ml_scale = 0.84 if cfg["lang"] == "ml" else 1.0

    # Safe diagram box (never collides with header, subtitles, or avatar)
    if is_wide:
        box = [68, 118, 1340, 720]  # w=1272, h=602
    else:
        box = [54, 188, 1026, 758]  # w=972, h=570

    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    stem = out_mp4.stem

    ass_lines = [_ass_header(width, height, font)]
    title_fs = int((40 if is_wide else 36) * ml_scale)
    body_fs = int((34 if is_wide else 30) * ml_scale)

    ass_lines.append(
        f"Dialogue: 2,0:00:00.00,0:01:00.00,Kicker,,0,0,0,,{{\\pos({x0+38},{y0+30})}}EXPLAINER  •  {_esc_ass(cfg['kicker'])}\n"
    )
    ass_lines.append(
        f"Dialogue: 2,0:00:00.00,0:01:00.00,Title,,0,0,0,,{{\\pos({x0+38},{y0+66})\\fs{title_fs}}}{_esc_ass(title)[:48]}\n"
    )

    def _draw_static_shapes(bar_progress: float = 1.0) -> Image.Image:
        canvas = _new_card_canvas(width, height, box)
        d = ImageDraw.Draw(canvas)
        # Hairline divider under title
        d.line([(_s(x0 + 38), _s(y0 + 132)), (_s(x1 - 38), _s(y0 + 132))], fill=(*BORDER_LIGHT, 255), width=_s(2))

        if dtype == "stat_callout":
            d.rounded_rectangle(
                _sbox([x0 + 90, y0 + 185, x1 - 90, y0 + 360]),
                radius=_s(18),
                fill=(*RED_SOFT, 255),
                outline=(*RED, 255),
                width=_s(3),
            )
            d.rectangle(_sbox([x0 + bw / 2 - 60, y0 + 392, x0 + bw / 2 + 60, y0 + 398]), fill=(*RED, 255))

        elif dtype == "timeline":
            show = items[:4]
            top_y = y0 + 178
            step_y = (bh - 220) / max(1, len(show))
            line_x = x0 + 82
            last_cy = top_y + step_y * (len(show) - 1) + 22
            d.line([(_s(line_x), _s(top_y + 22)), (_s(line_x), _s(last_cy))], fill=(*RED, 255), width=_s(5))
            for i in range(len(show)):
                cy = top_y + step_y * i + 22
                d.ellipse(_sbox([line_x - 22, cy - 22, line_x + 22, cy + 22]), fill=(*RED, 255))
                d.ellipse(_sbox([line_x - 9, cy - 9, line_x + 9, cy + 9]), fill=(*BG_WHITE, 255))
                d.rounded_rectangle(
                    _sbox([x0 + 130, cy - 34, x1 - 44, cy + 36]),
                    radius=_s(12),
                    fill=(*BG_WHITE, 255),
                    outline=(*BORDER_LIGHT, 255),
                    width=_s(2),
                )

        elif dtype == "comparison":
            gap = 28
            mid_x = x0 + bw / 2
            d.rounded_rectangle(_sbox([x0 + 38, y0 + 168, mid_x - gap / 2, y1 - 42]), radius=_s(16), fill=(*BG_WHITE, 255), outline=(*BORDER_LIGHT, 255), width=_s(2))
            d.rectangle(_sbox([x0 + 38, y0 + 168, mid_x - gap / 2, y0 + 178]), fill=(*INK_BLACK, 255))
            d.rounded_rectangle(_sbox([mid_x + gap / 2, y0 + 168, x1 - 38, y1 - 42]), radius=_s(16), fill=(*BG_WHITE, 255), outline=(*RED, 255), width=_s(2))
            d.rectangle(_sbox([mid_x + gap / 2, y0 + 168, x1 - 38, y0 + 178]), fill=(*RED, 255))

        elif dtype == "bar_chart":
            show = items[:4]
            vals = [max(0.0, float(it.get("numeric_value") or 0.0)) for it in show]
            vmax = max(vals) or 1.0
            top_y = y0 + 185
            step_y = (bh - 235) / max(1, len(show))
            bar_x0 = x0 + (320 if is_wide else 240)
            max_bar_w = (x1 - 150) - bar_x0
            for i, v in enumerate(vals):
                cy = top_y + step_y * i + 28
                # Track background
                d.rounded_rectangle(_sbox([bar_x0, cy - 22, bar_x0 + max_bar_w, cy + 22]), radius=_s(10), fill=(235, 233, 228, 255))
                cur_w = max(8.0, max_bar_w * (v / vmax) * bar_progress)
                col = RED if i == 0 else BAR_MUTED
                d.rounded_rectangle(_sbox([bar_x0, cy - 22, bar_x0 + cur_w, cy + 22]), radius=_s(10), fill=(*col, 255))

        else:  # bullet_flow
            show = items[:3]
            top_y = y0 + 176
            step_y = (bh - 216) / max(1, len(show))
            for i in range(len(show)):
                cy = top_y + step_y * i + 40
                d.rounded_rectangle(_sbox([x0 + 38, cy - 42, x1 - 38, cy + 44]), radius=_s(14), fill=(*BG_WHITE, 255), outline=(*BORDER_LIGHT, 255), width=_s(2))
                d.rounded_rectangle(_sbox([x0 + 58, cy - 26, x0 + 124, cy + 28]), radius=_s(10), fill=(*RED, 255))

        return canvas.resize((width, height), Image.Resampling.LANCZOS)

    # Populate ASS text coordinates matching each diagram
    if dtype == "stat_callout":
        main = items[0]
        stat_str = main.get("label") or ""
        stat_fs = int((112 if len(stat_str) <= 10 else 76 if len(stat_str) <= 16 else 56) * ml_scale)
        ass_lines.append(
            f"Dialogue: 3,0:00:00.00,0:01:00.00,BigStat,,0,0,0,,{{\\pos({x0+bw/2:.0f},{y0+272})\\fs{stat_fs}}}{_esc_ass(stat_str)}\n"
        )
        detail = main.get("detail") or ""
        wrapped = "\\N".join(_esc_ass(x) for x in _wrap(detail, 38 if is_wide else 28)[:2])
        ass_lines.append(
            f"Dialogue: 3,0:00:00.00,0:01:00.00,BodyC,,0,0,0,,{{\\pos({x0+bw/2:.0f},{y0+462})\\fs{int(body_fs*1.05)}}}{wrapped}\n"
        )
        if len(items) > 1 and items[1].get("detail"):
            ass_lines.append(
                f"Dialogue: 3,0:00:00.00,0:01:00.00,Muted,,0,0,0,,{{\\an5\\pos({x0+bw/2:.0f},{y1-46})}}{_esc_ass(items[1]['detail'])[:54]}\n"
            )

    elif dtype == "timeline":
        show = items[:4]
        top_y = y0 + 178
        step_y = (bh - 220) / max(1, len(show))
        for i, it in enumerate(show):
            cy = top_y + step_y * i + 22
            lbl = _esc_ass(it.get("label") or f"{i+1}")[:18]
            det = _esc_ass(it.get("detail") or "")[:50 if is_wide else 34]
            ass_lines.append(
                f"Dialogue: 3,0:00:00.00,0:01:00.00,Val,,0,0,0,,{{\\pos({x0+154},{cy:.0f})\\fs{int(28*ml_scale)}}}{lbl}\n"
            )
            ass_lines.append(
                f"Dialogue: 3,0:00:00.00,0:01:00.00,Body,,0,0,0,,{{\\pos({x0+(360 if is_wide else 290)},{cy:.0f})\\fs{int(28*ml_scale)}}}{det}\n"
            )

    elif dtype == "comparison":
        gap = 28
        mid_x = x0 + bw / 2
        cols = [(x0 + 62, mid_x - gap / 2 - 20), (mid_x + gap / 2 + 24, x1 - 62)]
        for i, (cx0, cx1) in enumerate(cols):
            if i >= len(items):
                break
            it = items[i]
            hdr_col = "&H00111111" if i == 0 else "&H002626DC"
            lbl = _esc_ass(it.get("label") or "")[:24]
            det = "\\N".join(_esc_ass(x) for x in _wrap(it.get("detail") or "", 22 if is_wide else 16)[:4])
            ass_lines.append(
                f"Dialogue: 3,0:00:00.00,0:01:00.00,Title,,0,0,0,,{{\\pos({cx0:.0f},{y0+208})\\c{hdr_col}&\\fs{int(34*ml_scale)}}}{lbl}\n"
            )
            ass_lines.append(
                f"Dialogue: 3,0:00:00.00,0:01:00.00,Body,,0,0,0,,{{\\an7\\pos({cx0:.0f},{y0+275})\\fs{int(30*ml_scale)}}}{det}\n"
            )

    elif dtype == "bar_chart":
        show = items[:4]
        top_y = y0 + 185
        step_y = (bh - 235) / max(1, len(show))
        bar_x0 = x0 + (320 if is_wide else 240)
        max_bar_w = (x1 - 150) - bar_x0
        for i, it in enumerate(show):
            cy = top_y + step_y * i + 28
            lbl = _esc_ass(it.get("label") or "")[:18]
            det = _esc_ass(it.get("detail") or f"{it.get('numeric_value', '')}")[:14]
            ass_lines.append(
                f"Dialogue: 3,0:00:00.00,0:01:00.00,Body,,0,0,0,,{{\\pos({x0+38},{cy:.0f})\\fs{int(28*ml_scale)}}}{lbl}\n"
            )
            ass_lines.append(
                f"Dialogue: 3,0:00:00.00,0:01:00.00,Val,,0,0,0,,{{\\pos({bar_x0+max_bar_w+18:.0f},{cy:.0f})\\fs{int(28*ml_scale)}}}{det}\n"
            )

    else:  # bullet_flow
        show = items[:3]
        top_y = y0 + 176
        step_y = (bh - 216) / max(1, len(show))
        for i, it in enumerate(show):
            cy = top_y + step_y * i + 40
            num = f"0{i+1}"
            txt = (it.get("detail") or it.get("label") or "").strip()
            line_txt = "\\N".join(_esc_ass(x) for x in _wrap(txt, 46 if is_wide else 32)[:2])
            ass_lines.append(
                f"Dialogue: 3,0:00:00.00,0:01:00.00,Num,,0,0,0,,{{\\pos({x0+91},{cy+1:.0f})\\fs{int(34*ml_scale)}}}{num}\n"
            )
            ass_lines.append(
                f"Dialogue: 3,0:00:00.00,0:01:00.00,Body,,0,0,0,,{{\\pos({x0+150},{cy:.0f})\\fs{body_fs}}}{line_txt}\n"
            )

    ass_name = f"diag_{stem}.ass"
    (work_dir / ass_name).write_text("".join(ass_lines), encoding="utf-8")

    # Smooth growing bars animation for bar_chart!
    if dtype == "bar_chart":
        anim_sec = min(0.75, duration * 0.35)
        n_anim = max(1, int(round(anim_sec * fps)))
        raw_mp4 = work_dir / f"diag_raw_{stem}.mp4"
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
            "-vf", f"ass={ass_name},format=yuv420p",
            "-t", f"{duration:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
            "-video_track_timescale", "15360",
            str(out_mp4.resolve()),
        ]
        err_log = work_dir / f"diag_{stem}.log"
        total_frames = max(1, int(round(duration * fps)))
        final_bytes = _draw_static_shapes(1.0).convert("RGB").tobytes()
        with err_log.open("wb") as ef:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=ef, cwd=work_dir)
            try:
                assert proc.stdin is not None
                for f in range(total_frames):
                    if f < n_anim:
                        p = _ease_out_cubic(f / max(1, n_anim - 1))
                        proc.stdin.write(_draw_static_shapes(p).convert("RGB").tobytes())
                    else:
                        proc.stdin.write(final_bytes)
            except BrokenPipeError:
                pass
            finally:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.close()
            if proc.wait() != 0:
                raise RuntimeError(err_log.read_text(errors="ignore")[-1200:])
        return out_mp4

    # Crisp static diagram card encoded at 30fps (transitions smoothly via xfade in video_renderer!)
    static_png = work_dir / f"diag_{stem}.png"
    _draw_static_shapes(1.0).convert("RGB").save(static_png, format="PNG")
    _run(
        [
            "ffmpeg", "-y",
            "-loop", "1", "-framerate", str(fps), "-i", str(static_png.resolve()),
            "-t", f"{duration:.3f}",
            "-vf", f"ass={ass_name},setsar=1,format=yuv420p",
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
            "-video_track_timescale", "15360",
            str(out_mp4.resolve()),
        ],
        cwd=work_dir,
    )
    return out_mp4
