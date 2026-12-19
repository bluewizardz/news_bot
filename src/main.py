import os
import re
import shutil
from pathlib import Path
from typing import Dict, List

from avatar_lipsync import render_avatar_overlay
from media_fetcher import MediaFetcher
from news_fetcher import fetch_trending_news, load_seen, resolve_article_url, save_seen
from script_writer import generate_daily_script
from tts_engine import synthesize_segment
from video_renderer import render_long_bulletin, render_short_video, render_thumbnail
from youtube_uploader import upload_video

WORK_DIR = Path("work")
OUT_DIR = Path("output")


def _align_display_cues(tts_cues: List[Dict], display_text: str, duration: float) -> List[Dict]:
    """Maps Hinglish display sentences (English words in English script) onto exact TTS cue timestamps."""
    parts = [p.strip() for p in re.split(r"(?<=[।.!?])\s+", (display_text or "").strip()) if p.strip()]
    if not parts:
        return tts_cues
    if len(parts) == len(tts_cues):
        return [
            {"start": c["start"], "end": c["end"], "text": p}
            for c, p in zip(tts_cues, parts)
        ]
    # Safe proportional fallback if sentence punctuation counts differ slightly
    total_chars = max(1, sum(len(p) for p in parts))
    out: List[Dict] = []
    acc = 0.0
    for i, p in enumerate(parts):
        end = duration if i == len(parts) - 1 else acc + duration * (len(p) / total_chars)
        out.append({"start": acc, "end": end, "text": p})
        acc = end
    return out


def _build_description(base_desc: str, sources: List[Dict], credits: List[str]) -> str:
    src_lines = "\n".join(f"- {s['source']}: {s['url']}" for s in sources if s.get("url"))
    credit_lines = "\n".join(f"- {c}" for c in dict.fromkeys(credits[:15]))
    return (
        f"{base_desc}\n\n"
        f"मुख्य समाचार स्रोत:\n{src_lines}\n\n"
        f"मीडिया क्रेडिट:\n{credit_lines}\n\n"
        f"नोट: यह दैनिक समाचार बुलेटिन 2D एनिमेटेड अवतार और स्वचालित वॉइसओवर की मदद से प्रस्तुत किया गया है।"
    )


def main() -> None:
    dry_run = os.getenv("DRY_RUN", "false").lower() in ("1", "true", "yes")

    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    print("1/6 Fetching trending India Hindi news...")
    candidates = fetch_trending_news(limit=12)
    if len(candidates) < 3:
        raise RuntimeError("Not enough fresh news items found today.")
    candidate_by_url = {c["url"]: c for c in candidates}
    print(f"    Found {len(candidates)} fresh articles.")

    print("2/6 Generating dual TTS + Display script with Gemini...")
    pkg = generate_daily_script(candidates)
    print(f"    Title (Long):  {pkg.long_meta.title_hi}")
    print(f"    Title (Short): {pkg.short_meta.title_hi}")

    fetcher = MediaFetcher()

    print("3/6 Building 16:9 bulletin audio, lip-sync & REAL news visuals...")
    long_segments: List[Dict] = []
    source_list: List[Dict] = []
    short_reuse_assets: List[Dict] = []
    thumb_bg_img = None

    # Intro (pure Devanagari for speech, English-script display words for screen)
    intro_tts = synthesize_segment(pkg.long_intro_tts_hi, WORK_DIR / "tts", "intro")
    intro_av = render_avatar_overlay(
        intro_tts["wav"], intro_tts["duration"], WORK_DIR / "avatar" / "intro.mov", render_size=540
    )
    intro_assets = fetcher.fetch_for_segment(
        entity_queries=["India Gate New Delhi", "Sansad Bhavan New Delhi"],
        media_queries=["india news"],
        out_dir=WORK_DIR / "media",
        prefix="intro",
        headline_hi=f"आज की 5 बड़ी खबरें — {pkg.date_hi}",
        source_name="दैनिक भारत",
        target_count=2,
        include_headline_card=True,
    )
    long_segments.append(
        {
            "wav": intro_tts["wav"],
            "duration": intro_tts["duration"],
            "cues": _align_display_cues(intro_tts["cues"], pkg.long_intro_display_hi, intro_tts["duration"]),
            "avatar_mov": intro_av,
            "assets": intro_assets,
            "headline": pkg.date_hi,
            "tab_label": pkg.date_hi,
        }
    )

    # 5 News Stories
    for i, seg in enumerate(pkg.segments, 1):
        tts = synthesize_segment(seg.narration_tts_hi, WORK_DIR / "tts", f"story_{i}")
        av_mov = render_avatar_overlay(
            tts["wav"], tts["duration"], WORK_DIR / "avatar" / f"story_{i}.mov", render_size=540
        )

        orig = candidate_by_url.get(seg.source_url, {})
        rss_img = orig.get("rss_image", "")
        resolved_url = resolve_article_url(seg.source_url)
        print(f"    Story {i} [{seg.source_name}] -> {resolved_url[:75]}")

        assets = fetcher.fetch_for_segment(
            entity_queries=seg.entity_queries,
            media_queries=seg.media_queries,
            out_dir=WORK_DIR / "media",
            prefix=f"story_{i}",
            rss_image=rss_img,
            resolved_url=resolved_url,
            source_name=seg.source_name,
            headline_hi=seg.headline_hi,
            target_count=3,
            include_headline_card=True,
        )
        print(f"      Visuals: {[a['type'] for a in assets]}")

        if thumb_bg_img is None:
            for a in assets:
                if a["type"] in ("article_image", "image"):
                    thumb_bg_img = a["path"]
                    break

        if i <= 3:
            real_ones = [a for a in assets if a["type"] in ("article_image", "image")]
            if real_ones:
                short_reuse_assets.append(real_ones[0])
            elif assets:
                short_reuse_assets.append(assets[0])

        short_src = seg.source_name.split()[0][:12] if seg.source_name else "NEWS"
        source_list.append({"source": seg.source_name, "url": resolved_url or seg.source_url})
        long_segments.append(
            {
                "wav": tts["wav"],
                "duration": tts["duration"],
                "cues": _align_display_cues(tts["cues"], seg.narration_display_hi, tts["duration"]),
                "avatar_mov": av_mov,
                "assets": assets,
                "headline": seg.headline_hi,
                "tab_label": f"खबर {i}/5 • {short_src}",
            }
        )

    # Outro
    outro_tts = synthesize_segment(pkg.long_outro_tts_hi, WORK_DIR / "tts", "outro")
    outro_av = render_avatar_overlay(
        outro_tts["wav"], outro_tts["duration"], WORK_DIR / "avatar" / "outro.mov", render_size=540
    )
    long_segments.append(
        {
            "wav": outro_tts["wav"],
            "duration": outro_tts["duration"],
            "cues": _align_display_cues(outro_tts["cues"], pkg.long_outro_display_hi, outro_tts["duration"]),
            "avatar_mov": outro_av,
            "assets": [
                {
                    "type": "headline_card",
                    "headline": "हर सुबह ताज़ा News के लिए Subscribe करें",
                    "source_name": "दैनिक भारत",
                    "credit": "",
                    "credit_short": "",
                }
            ],
            "headline": "दैनिक भारत — Subscribe करें",
            "tab_label": pkg.date_hi,
        }
    )

    long_mp4 = OUT_DIR / "daily_bulletin.mp4"
    thumb_jpg = OUT_DIR / "thumbnail.jpg"
    print("4/6 Rendering 16:9 video & thumbnail...")
    render_long_bulletin(
        long_segments, pkg.date_hi, pkg.ticker_items_hi, long_mp4, WORK_DIR / "render_long"
    )
    render_thumbnail(
        pkg.thumbnail_headline_hi, pkg.date_hi, thumb_bg_img, thumb_jpg, WORK_DIR / "render_thumb"
    )

    print("5/6 Building & rendering 9:16 YouTube Short...")
    short_tts = synthesize_segment(pkg.short_narration_tts_hi, WORK_DIR / "tts", "short_main", rate="+10%")
    short_display_cues = _align_display_cues(
        short_tts["cues"], pkg.short_narration_display_hi, short_tts["duration"]
    )
    short_av = render_avatar_overlay(
        short_tts["wav"], short_tts["duration"], WORK_DIR / "avatar" / "short_main.mov", render_size=560
    )
    if not short_reuse_assets:
        short_reuse_assets = fetcher.fetch_for_segment(
            entity_queries=pkg.segments[0].entity_queries if pkg.segments else ["India"],
            media_queries=pkg.short_media_queries,
            out_dir=WORK_DIR / "media",
            prefix="short",
            headline_hi=pkg.short_headline_hi,
            source_name="दैनिक भारत",
            target_count=3,
        )
    short_mp4 = OUT_DIR / "daily_short.mp4"
    render_short_video(
        short_tts["wav"],
        short_tts["duration"],
        short_display_cues,
        short_av,
        short_reuse_assets,
        pkg.short_headline_hi,
        pkg.date_hi,
        short_mp4,
        WORK_DIR / "render_short",
    )

    if dry_run:
        print("6/6 DRY_RUN=true — Skipping YouTube upload & seen_news.json update.")
        print(f"    Outputs ready in: {OUT_DIR.resolve()}")
        return

    print("6/6 Uploading both videos to YouTube...")
    long_desc = _build_description(pkg.long_meta.description_hi, source_list, fetcher.credits)
    short_desc = _build_description(pkg.short_meta.description_hi, source_list[:3], fetcher.credits)

    upload_video(long_mp4, pkg.long_meta.title_hi, long_desc, pkg.long_meta.tags, thumbnail_path=thumb_jpg)
    upload_video(short_mp4, pkg.short_meta.title_hi, short_desc, pkg.short_meta.tags, thumbnail_path=None)

    seen = list(load_seen())
    for c in source_list:
        if c["url"] and c["url"] not in seen:
            seen.append(c["url"])
    for seg in pkg.segments:
        if seg.source_url and seg.source_url not in seen:
            seen.append(seg.source_url)
    save_seen(seen)
    print("Done! Daily bulletin + Short uploaded and seen_news.json updated.")


if __name__ == "__main__":
    main()