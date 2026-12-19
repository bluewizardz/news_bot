import html
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import feedparser
import trafilatura


def _clean_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _extract_rss_image(entry) -> str:
    for attr in ("media_content", "media_thumbnail"):
        items = getattr(entry, attr, None) or []
        for item in items:
            url = item.get("url", "").strip()
            if url.startswith("http"):
                return url
    for enc in getattr(entry, "enclosures", None) or []:
        url = enc.get("href") or enc.get("url") or ""
        t = (enc.get("type") or "").lower()
        if url.startswith("http") and ("image" in t or any(url.lower().endswith(e) for e in (".jpg", ".jpeg", ".png", ".webp"))):
            return url
    summary_raw = getattr(entry, "summary", "") or ""
    m = re.search(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', summary_raw, re.I)
    if m:
        return html.unescape(m.group(1))
    return ""


def resolve_article_url(url: str) -> str:
    if not url or "news.google.com" not in url:
        return url
    try:
        from googlenewsdecoder import gnewsdecoder

        res = gnewsdecoder(url, interval=1, timeout=15)
        if isinstance(res, dict) and (res.get("success") or res.get("status")) and res.get("decoded_url"):
            return res["decoded_url"]
    except Exception as e:
        print(f"[news_fetcher] Google News URL decode failed: {e}")
    return url


def load_seen(seen_file: Path) -> set:
    if not seen_file.exists():
        return set()
    try:
        return set(json.loads(seen_file.read_text(encoding="utf-8")))
    except Exception:
        return set()


def save_seen(seen_urls: List[str], seen_file: Path, max_keep: int = 400) -> None:
    seen_file.parent.mkdir(parents=True, exist_ok=True)
    seen_file.write_text(
        json.dumps(seen_urls[-max_keep:], ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _extract_article_snippet(url: str, fallback: str) -> str:
    if len(fallback) >= 140:
        return fallback[:700]
    try:
        downloaded = trafilatura.fetch_url(url)
        if downloaded:
            extracted = trafilatura.extract(
                downloaded,
                include_comments=False,
                include_tables=False,
            )
            if extracted and len(extracted) > 120:
                return extracted[:1000]
    except Exception:
        pass
    return fallback[:600]


def fetch_trending_news(
    feeds: List[Tuple[str, str]],
    seen_file: Path,
    limit: int = 26,
    per_feed: int = 9,
) -> List[Dict]:
    seen = load_seen(seen_file)
    items: List[Dict] = []
    seen_titles = set()

    for feed_name, feed_url in feeds:
        try:
            parsed = feedparser.parse(feed_url)
        except Exception as e:
            print(f"[news_fetcher] Feed failed ({feed_name}): {e}")
            continue

        added_from_feed = 0
        for entry in parsed.entries[:20]:
            title = _clean_html(getattr(entry, "title", ""))
            link = getattr(entry, "link", "").strip()
            summary = _clean_html(getattr(entry, "summary", ""))
            rss_image = _extract_rss_image(entry)

            source = ""
            if hasattr(entry, "source") and hasattr(entry.source, "title"):
                source = _clean_html(entry.source.title)
            source = source or feed_name

            if not title or not link or link in seen:
                continue
            norm_title = re.sub(r"\W+", "", title.lower())[:50]
            if norm_title in seen_titles:
                continue
            seen_titles.add(norm_title)

            if "news.google.com" in link:
                snippet = summary or title
            else:
                snippet = _extract_article_snippet(link, summary or title)

            items.append(
                {
                    "title": title,
                    "url": link,
                    "source": source,
                    "rss_image": rss_image,
                    "published": getattr(entry, "published", ""),
                    "summary": snippet,
                }
            )
            added_from_feed += 1
            if added_from_feed >= per_feed or len(items) >= limit:
                break

        if len(items) >= limit:
            break

    return items