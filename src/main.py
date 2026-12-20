import datetime
import json
import os
import re
import shutil
from pathlib import Path
from typing import Dict, List

from avatar_lipsync import render_avatar_overlay
from config import get_edition
from media_fetcher import MediaFetcher
from news_fetcher import fetch_trending_news, load_seen, resolve_article_url, save_seen
from script_writer import generate_daily_script
from tts_engine import synthesize_segment
from video_renderer import render_long_bulletin, render_short_video, render_thumbnail


def _align_display_cues(tts_cues: List[Dict], display_text: str, duration: float) -> List[Dict]:
    parts = [p.strip() for p in re.split(r"(?<=[।.!?])\s+", (display_text or "").strip()) if p.strip()]
    if not parts:
        return tts_cues
    if len(parts) == len(tts_cues):
        return [{"start": c["start"], "end": c["end"], "text": p} for c, p in zip(tts_cues, parts)]
    total_chars = max(1, sum(len(p) for p in parts))
    out: List[Dict] = []
    acc = 0.0
    for i, p in enumerate(parts):
        end = duration if i == len(parts) - 1 else acc + duration * (len(p) / total_chars)
        out.append({"start": acc, "end": end, "text": p})
        acc = end
    return out


def _build_description(base_desc: str, sources: List[Dict], credits: List[str], cfg: Dict) -> str:
    src_lines = "\n".join(f"- {s['source']}: {s['url']}" for s in sources if s.get("url"))
    credit_lines = "\n".join(f"- {c}" for c in dict.fromkeys(credits[:25]))
    return (
        f"{base_desc}\n\n"
        f"{cfg['sources_heading']}\n{src_lines}\n\n"
        f"{cfg['credits_heading']}\n{credit_lines}\n\n"
        f"{cfg['disclosure']}"
    )


def _write_upload_info(
    out_txt: Path,
    cfg: Dict,
    long_title: str,
    long_desc: str,
    long_tags: List[str],
    short_title: str,
    short_desc: str,
    short_tags: List[str],
) -> Path:
    content = (
        f"============================================================\n"
        f"EDITION: {cfg['id']} ({cfg['brand']})\n"
        f"============================================================\n\n"
        f"--- DAILY BULLETIN (16:9) TITLE ---\n{long_title}\n\n"
        f"--- DAILY BULLETIN (16:9) DESCRIPTION ---\n{long_desc}\n\n"
        f"--- DAILY BULLETIN (16:9) TAGS ---\n{', '.join(long_tags)}\n\n"
        f"============================================================\n\n"
        f"--- SHORTS (9:16) TITLE ---\n{short_title}\n\n"
        f"--- SHORTS (9:16) DESCRIPTION ---\n{short_desc}\n\n"
        f"--- SHORTS (9:16) TAGS ---\n{', '.join(short_tags)}\n"
    )
    out_txt.write_text(content, encoding="utf-8")
    return out_txt


def main() -> None:
    edition_id = os.getenv("EDITION", "hi_general").strip()
    dry_run = os.getenv("DRY_RUN", "false").lower() in ("1", "true", "yes")
    cfg = get_edition(edition_id)

    work_dir = Path("work") / edition_id
    out_dir = Path("output") / edition_id
    seen_file = Path("data") / f"seen_{edition_id}.json"

    if work_dir.exists():
        shutil.rmtree(work_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[{edition_id}] 1/5 Fetching trending news...")
    candidates = fetch_trending_news(cfg["feeds"], seen_file, limit=26, per_feed=9)
    if len(candidates) < cfg["min_news"]:
        candidates = fetch_trending_news(cfg["feeds"], Path("data/__empty__.json"), limit=26, per_feed=9)
    if len(candidates) < 3:
        raise RuntimeError(f"[{edition_id}] Not enough news items found.")
    candidate_by_url = {c["url"]: c for c in candidates}

    print(f"[{edition_id}] 2/5 Generating script, keywords & explainer diagrams with Gemini...")
    pkg = generate_daily_script(candidates, cfg)
    total_stories = len(pkg.segments)
    print(f"[{edition_id}]     {total_stories} stories | Short picks: {[s.story_index for s in pkg.short_segments]}")

    fetcher = MediaFetcher()
    voice = cfg["voice"]

    print(f"[{edition_id}] 3/5 Building 16:9 bulletin audio, lip-sync, photos & diagrams...")
    long_segments: List[Dict] = []
    source_list: List[Dict] = []
    story_assets_map: Dict[int, List[Dict]] = {}
    story_sources_map: Dict[int, Dict] = {}
    thumb_bg_img = None

    # Intro
    intro_tts = synthesize_segment(pkg.long_intro_tts, work_dir / "tts", "intro", voice=voice)
    intro_av = render_avatar_overlay(
        intro_tts["wav"], intro_tts["duration"], work_dir / "avatar" / "intro.mov", render_size=540
    )
    intro_assets = fetcher.fetch_for_segment(
        entity_queries=cfg["default_intro_queries"],
        media_queries=["india news"],
        out_dir=work_dir / "media",
        prefix="intro",
        headline_hi=cfg["brand"],
        source_name=cfg["brand"],
        target_count=1,
        include_headline_card=False,
    )
    intro_assets.append(
        {
            "type": "diagram",
            "diagram": {
                "diagram_type": "bullet_flow",
                "title": f"{cfg['brand']} • {pkg.date_display}",
                "items": [{"label": "", "detail": s.headline} for s in pkg.segments[:3]],
            },
            "credit": "",
            "credit_short": "",
        }
    )
    long_segments.append(
        {
            "wav": intro_tts["wav"],
            "duration": intro_tts["duration"],
            "cues": _align_display_cues(intro_tts["cues"], pkg.long_intro_display, intro_tts["duration"]),
            "keywords": pkg.thumbnail_highlights,
            "avatar_mov": intro_av,
            "assets": intro_assets,
            "tab_label": pkg.date_display,
        }
    )

    # Stories: Real Photo → Explainer Diagram (smooth xfade transition + pop SFX!)
    for i, seg in enumerate(pkg.segments, 1):
        tts = synthesize_segment(seg.narration_tts, work_dir / "tts", f"story_{i}", voice=voice)
        av_mov = render_avatar_overlay(
            tts["wav"], tts["duration"], work_dir / "avatar" / f"story_{i}.mov", render_size=540
        )

        orig = candidate_by_url.get(seg.source_url, {})
        resolved_url = resolve_article_url(seg.source_url)
        fetched = fetcher.fetch_for_segment(
            entity_queries=seg.entity_queries,
            media_queries=seg.media_queries,
            out_dir=work_dir / "media",
            prefix=f"story_{i}",
            rss_image=orig.get("rss_image", ""),
            resolved_url=resolved_url,
            source_name=seg.source_name,
            headline_hi=seg.headline,
            target_count=1,
            include_headline_card=False,
        )

        diagram_asset = {
            "type": "diagram",
            "diagram": seg.diagram.model_dump(),
            "credit": "",
            "credit_short": "",
        }
        story_assets = [*fetched[:1], diagram_asset]
        print(f"[{edition_id}]     Story {i}/{total_stories} [{seg.diagram.diagram_type}] -> {[a['type'] for a in story_assets]}")

        story_assets_map[i] = story_assets
        src_obj = {"source": seg.source_name, "url": resolved_url or seg.source_url}
        story_sources_map[i] = src_obj
        source_list.append(src_obj)

        if thumb_bg_img is None:
            for a in fetched:
                if a["type"] in ("article_image", "image"):
                    thumb_bg_img = a["path"]
                    break

        short_src = seg.source_name.split()[0][:10] if seg.source_name else "NEWS"
        long_segments.append(
            {
                "wav": tts["wav"],
                "duration": tts["duration"],
                "cues": _align_display_cues(tts["cues"], seg.narration_display, tts["duration"]),
                "keywords": seg.highlight_keywords,
                "avatar_mov": av_mov,
                "assets": story_assets,
                "tab_label": f"{i}/{total_stories}  •  {short_src}",
            }
        )

    # Outro
    outro_tts = synthesize_segment(pkg.long_outro_tts, work_dir / "tts", "outro", voice=voice)
    outro_av = render_avatar_overlay(
        outro_tts["wav"], outro_tts["duration"], work_dir / "avatar" / "outro.mov", render_size=540
    )
    long_segments.append(
        {
            "wav": outro_tts["wav"],
            "duration": outro_tts["duration"],
            "cues": _align_display_cues(outro_tts["cues"], pkg.long_outro_display, outro_tts["duration"]),
            "keywords": ["Subscribe", "सब्सक्राइब"],
            "avatar_mov": outro_av,
            "assets": [
                {
                    "type": "headline_card",
                    "headline": cfg["outro_headline"],
                    "source_name": cfg["brand"],
                    "credit": "",
                    "credit_short": "",
                }
            ],
            "tab_label": pkg.date_display,
        }
    )

    long_mp4 = out_dir / "daily_bulletin.mp4"
    thumb_jpg = out_dir / "thumbnail.jpg"
    print(f"[{edition_id}] 4/5 Rendering 16:9 bulletin, animations, SFX & thumbnail...")
    render_long_bulletin(long_segments, pkg.date_display, cfg, long_mp4, work_dir / "render_long")
    render_thumbnail(
        pkg.thumbnail_headline, pkg.thumbnail_highlights, pkg.date_display, cfg, thumb_bg_img, thumb_jpg, work_dir / "render_thumb"
    )

    print(f"[{edition_id}] 5/5 Rendering strictly-synced 9:16 Short + upload_info.txt + meta JSON...")
    short_segments_data: List[Dict] = []
    short_sources: List[Dict] = []

    for s_idx, ss in enumerate(pkg.short_segments, 1):
        tts = synthesize_segment(ss.narration_tts, work_dir / "tts", f"short_{s_idx}", voice=voice, rate="+12%")
        av_mov = render_avatar_overlay(
            tts["wav"], tts["duration"], work_dir / "avatar" / f"short_{s_idx}.mov", render_size=520
        )

        story_assets = story_assets_map.get(ss.story_index, [])
        chosen_asset = next((a for a in story_assets if a["type"] in ("article_image", "image")), None)
        if chosen_asset is None and story_assets:
            chosen_asset = story_assets[0]

        if ss.story_index in story_sources_map:
            short_sources.append(story_sources_map[ss.story_index])

        short_segments_data.append(
            {
                "wav": tts["wav"],
                "duration": tts["duration"],
                "cues": _align_display_cues(tts["cues"], ss.narration_display, tts["duration"]),
                "keywords": ss.highlight_keywords,
                "avatar_mov": av_mov,
                "asset": chosen_asset,
                "tab_label": f"{cfg['short_tab']} ({s_idx}/3)",
            }
        )

    short_mp4 = out_dir / "daily_short.mp4"
    render_short_video(short_segments_data, pkg.date_display, cfg, short_mp4, work_dir / "render_short")

    long_desc = _build_description(pkg.long_meta.description, source_list, fetcher.credits, cfg)
    short_desc = _build_description(pkg.short_meta.description, short_sources, fetcher.credits, cfg)
    _write_upload_info(
        out_dir / "upload_info.txt",
        cfg,
        pkg.long_meta.title,
        long_desc,
        pkg.long_meta.tags,
        pkg.short_meta.title,
        short_desc,
        pkg.short_meta.tags,
    )

    if not dry_run:
        seen = list(load_seen(seen_file))
        for s in source_list:
            if s["url"] and s["url"] not in seen:
                seen.append(s["url"])
        for seg in pkg.segments:
            if seg.source_url and seg.source_url not in seen:
                seen.append(seg.source_url)
        save_seen(seen, seen_file)

        meta_file = Path("data") / f"meta_{edition_id}.json"
        meta_file.parent.mkdir(parents=True, exist_ok=True)
        meta_payload = {
            "edition": edition_id,
            "brand": cfg["brand"],
            "date_display": pkg.date_display,
            "story_count": total_stories,
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "long": {
                "title": pkg.long_meta.title,
                "description": long_desc,
                "tags": pkg.long_meta.tags,
            },
            "short": {
                "title": pkg.short_meta.title,
                "description": short_desc,
                "tags": pkg.short_meta.tags,
            },
        }
        meta_file.write_text(json.dumps(meta_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[{edition_id}] DONE! Saved to {out_dir.resolve()}")


if __name__ == "__main__":
    main()
