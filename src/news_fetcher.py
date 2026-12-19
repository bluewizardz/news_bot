import html
import json
import re
from pathlib import Path
from typing import List, Dict
import feedparser
import trafilatura

SEEN_FILE = Path("data/seen_news.json")

RSS_FEEDS = [
    ("Google News India", "https://news.google.com/rss?hl=hi&gl=IN&ceid=IN:hi"),
    ("BBC Hindi", "https://feeds.bbci.co.uk/hindi/rss.xml"),
]


def _clean_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def load_seen() -> set:
    if not SEEN_FILE.exists():
        return set()
    try:
        return set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))
    except Exception:
        return set()


def save_seen(seen_urls: List[str], max_keep: int = 300) -> None:
    SEEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    trimmed = seen_urls[-max_keep:]
    SEEN_FILE.write_text(
        json.dumps(trimmed, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _extract_article_snippet(url: str, fallback: str) -> str:
    try:
        downloaded = trafilatura.fetch_url(url)
        if downloaded:
            extracted = trafilatura.extract(
                downloaded,
                include_comments=False,
                include_tables=False,
            )
            if extracted and len(extracted) > 120:
                return extracted[:1200]
    except Exception:
        pass
    return fallback[:600]


def fetch_trending_news(limit: int = 12) -> List[Dict]:
    seen = load_seen()
    items: List[Dict] = []
    seen_titles = set()

    for feed_name, feed_url in RSS_FEEDS:
        parsed = feedparser.parse(feed_url)
        for entry in parsed.entries[:15]:
            title = _clean_html(getattr(entry, "title", ""))
            link = getattr(entry, "link", "").strip()
            summary = _clean_html(getattr(entry, "summary", ""))
            source = ""
            if hasattr(entry, "source") and hasattr(entry.source, "title"):
                source = _clean_html(entry.source.title)
            source = source or feed_name

            if not title or not link:
                continue
            if link in seen:
                continue
            norm_title = re.sub(r"\W+", "", title.lower())[:50]
            if norm_title in seen_titles:
                continue
            seen_titles.add(norm_title)

            # Skip scraping Google News redirect wrappers; use RSS summary cleanly
            if "news.google.com" in link:
                snippet = summary or title
            else:
                snippet = _extract_article_snippet(link, summary or title)

            items.append(
                {
                    "title": title,
                    "url": link,
                    "source": source,
                    "published": getattr(entry, "published", ""),
                    "summary": snippet,
                }
            )
            if len(items) >= limit:
                return items

    return items


if __name__ == "__main__":
    news = fetch_trending_news(limit=8)
    print(f"Fetched {len(news)} fresh news items:")
    for i, n in enumerate(news, 1):
        print(f"{i}. [{n['source']}] {n['title']}")
