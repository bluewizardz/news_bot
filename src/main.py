import os
import shutil
from pathlib import Path
from typing import Dict, List

from avatar_lipsync import render_avatar_overlay
from media_fetcher import MediaFetcher
from news_fetcher import fetch_trending_news, load_seen, save_seen
from script_writer import generate_daily_script
from tts_engine import synthesize_segment
from video_renderer import render_long_bulletin, render_short_video, render_thumbnail
from youtube_uploader import upload_video

WORK_DIR = Path("work")
OUT_DIR = Path("output")


def _build_description(base_desc: str, sources: List[Dict], credits: List[str]) -> str:
    src_lines = "\n".join(f"- {s['source']}: {s['url']}" for s in sources if s.get("url"))
    credit_lines = "\n".join(f"- {c}" for c in dict.fromkeys(credits[:12]))
    return (
        f"{base_desc}\n\n"
        f"मुख्य समाचार स्रोत:\n{src_lines}\n\n"
        f"मीडिया क्रेडिट:\n{credit_lines}\n\n"
        f"नोट: यह दैनिक समाचार बुलेटिन एक 2D एनिमेटेड अवतार और स्वचालित वॉइसओवर की मदद से प्रस्तुत किया गया है।"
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
    print(f"    Found {len(candidates)} fresh articles.")

    print("2/6 Generating Hindi script & metadata with Gemini...")
    pkg = generate_daily_script(candidates)
    print(f"    Title (Long):  {pkg.long_meta.title_hi}")
    print(f"    Title (Short): {pkg.short_meta.title_hi}")

    fetcher = MediaFetcher()

    # Build 16:9 Long-form bulletin segments: Intro + 5 Stories + Outro
    print("3/6 Building 16:9 bulletin audio, lip-sync & B-roll...")
    long_segments: List[Dict] = []
    source_list: List[Dict] = []
    thumb_bg_img = None

    plan = [
        ("intro", pkg.long_intro_hi, pkg.date_hi, ["india news studio city"], "India Gate New Delhi"),
    ]
    for i, seg in enumerate(pkg.segments, 1):
        plan.append((f"story_{i}", seg.narration_hi, seg.headline_hi, seg.media_queries, seg.entity_query))
        source_list.append({"source": seg.source_name, "url": seg.source_url})
    plan.append(
        ("outro", pkg.long_outro_hi, "दैनिक भारत न्यूज़ — सब्सक्राइब करें", ["india map flag"], "")
    )

    for stem, text, headline, queries, entity in plan:
        tts = synthesize_segment(text, WORK_DIR / "tts", stem)
        av_mov = render_avatar_overlay(
            tts["wav"], tts["duration"], WORK_DIR / "avatar" / f"{stem}.mov", render_size=540
        )
        assets = fetcher.fetch_for_segment(queries, entity, WORK_DIR / "media", stem, count=2)
        if thumb_bg_img is None and stem.startswith("story_"):
            for a in assets:
                if a["type"] == "image":
                    thumb_bg_img = a["path"]
                    break
        long_segments.append(
            {
                "wav": tts["wav"],
                "duration": tts["duration"],
                "cues": tts["cues"],
                "avatar_mov": av_mov,
                "assets": assets,
                "headline": headline,
            }
        )

    long_mp4 = OUT_DIR / "daily_bulletin.mp4"
    thumb_jpg = OUT_DIR / "thumbnail.jpg"
    print("4/6 Rendering 16:9 video & thumbnail...")
    render_long_bulletin(long_segments, pkg.date_hi, pkg.ticker_items_hi, long_mp4, WORK_DIR / "render_long")
    render_thumbnail(pkg.thumbnail_headline_hi, pkg.date_hi, thumb_bg_img, thumb_jpg, WORK_DIR / "render_thumb")

    # Build 9:16 YouTube Short
    print("5/6 Building & rendering 9:16 YouTube Short...")
    short_tts = synthesize_segment(pkg.short_narration_hi, WORK_DIR / "tts", "short_main", rate="+10%")
    short_av = render_avatar_overlay(
        short_tts["wav"], short_tts["duration"], WORK_DIR / "avatar" / "short_main.mov", render_size=560
    )
    short_assets = fetcher.fetch_for_segment(
        pkg.short_media_queries, pkg.segments[0].entity_query if pkg.segments else "", WORK_DIR / "media", "short", count=4
    )
    short_mp4 = OUT_DIR / "daily_short.mp4"
    render_short_video(
        short_tts["wav"],
        short_tts["duration"],
        short_tts["cues"],
        short_av,
        short_assets,
        pkg.short_headline_hi,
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

    # Save chosen story URLs so tomorrow's run won't repeat them
    seen = list(load_seen())
    for s in source_list:
        if s["url"] and s["url"] not in seen:
            seen.append(s["url"])
    save_seen(seen)
    print("Done! Daily bulletin + Short uploaded and seen_news.json updated.")


if __name__ == "__main__":
    main()
