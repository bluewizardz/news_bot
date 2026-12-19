import html
import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Set
from urllib.parse import urljoin
import requests
from PIL import Image

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
WIKI_UA = "HindiNewsBot/1.0 (https://github.com/automated-hindi-news)"
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": USER_AGENT})

BLOCKED_IMAGE_SUBSTRINGS = (
    "gettyimages",
    "shutterstock",
    "alamy",
    "istockphoto",
    "123rf",
    "depositphotos",
    "watermark",
    "favicon",
    "sprite",
    "placeholder",
    "default-share",
    "og-default",
    "site-logo",
    "/logo",
    "_logo",
    "-logo",
)

WIKI_BAD_TITLE_WORDS = (
    "logo",
    "icon",
    "signature",
    "stamp",
    "coat_of_arms",
    "seal",
    "svg",
    "flag_of",
    "emblem",
)


class MediaFetcher:
    def __init__(self) -> None:
        self.pixabay_key = os.getenv("PIXABAY_API_KEY", "").strip()
        self.used_ids: Set[str] = set()
        self.credits: List[str] = []

    def _download_and_validate_image(self, url: str, dest: Path, referer: str = "") -> Optional[Path]:
        low = url.lower()
        if any(b in low for b in BLOCKED_IMAGE_SUBSTRINGS):
            return None
        headers = {"User-Agent": USER_AGENT}
        if referer:
            headers["Referer"] = referer
        try:
            with SESSION.get(url, headers=headers, stream=True, timeout=20) as r:
                r.raise_for_status()
                ctype = (r.headers.get("content-type") or "").lower()
                if ctype and "image" not in ctype and "octet-stream" not in ctype:
                    return None
                raw_path = dest.with_suffix(".imgtmp")
                raw_path.parent.mkdir(parents=True, exist_ok=True)
                total = 0
                with raw_path.open("wb") as f:
                    for chunk in r.iter_content(chunk_size=65536):
                        if chunk:
                            total += len(chunk)
                            if total > 15_000_000:
                                raise ValueError("Image too large")
                            f.write(chunk)

            if raw_path.stat().st_size < 10_000:
                raw_path.unlink(missing_ok=True)
                return None

            with Image.open(raw_path) as img:
                w, h = img.size
                ratio = w / max(1, h)
                if w < 420 or h < 260 or ratio > 3.5 or ratio < 0.35:
                    raw_path.unlink(missing_ok=True)
                    return None
                rgb = img.convert("RGB")
                final_path = dest.with_suffix(".jpg")
                rgb.save(final_path, format="JPEG", quality=92)
            raw_path.unlink(missing_ok=True)
            return final_path
        except Exception as e:
            print(f"[media_fetcher] Image fetch skipped ({url[:65]}): {e}")
            dest.with_suffix(".imgtmp").unlink(missing_ok=True)
            return None

    def _download_video(self, url: str, dest: Path) -> Optional[Path]:
        try:
            with SESSION.get(url, stream=True, timeout=45) as r:
                r.raise_for_status()
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("wb") as f:
                    for chunk in r.iter_content(chunk_size=65536):
                        if chunk:
                            f.write(chunk)
            return dest if dest.exists() and dest.stat().st_size > 20_000 else None
        except Exception as e:
            print(f"[media_fetcher] Video download failed: {e}")
            return None

    def _extract_og_image_url(self, page_url: str) -> str:
        try:
            r = SESSION.get(page_url, timeout=12, allow_redirects=True)
            r.raise_for_status()
            body = r.text[:250_000]
            patterns = [
                r'<meta[^>]+(?:property|name)=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']og:image["\']',
                r'<meta[^>]+(?:property|name)=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']twitter:image["\']',
            ]
            for pat in patterns:
                m = re.search(pat, body, re.I)
                if m:
                    img_url = html.unescape(m.group(1).strip())
                    return urljoin(r.url, img_url)
        except Exception as e:
            print(f"[media_fetcher] og:image fetch skipped ({page_url[:65]}): {e}")
        return ""

    def _search_wikimedia_images(self, query: str, dest_dir: Path, prefix: str, max_hits: int = 2) -> List[Dict]:
        if not query:
            return []
        try:
            resp = requests.get(
                "https://commons.wikimedia.org/w/api.php",
                headers={"User-Agent": WIKI_UA},
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrnamespace": 6,
                    "gsrlimit": 12,
                    "gsrsearch": query,
                    "prop": "imageinfo",
                    "iiprop": "url|mime|size|extmetadata",
                    "iiurlwidth": 1280,
                    "format": "json",
                },
                timeout=15,
            )
            resp.raise_for_status()
            pages = list(resp.json().get("query", {}).get("pages", {}).values())
        except Exception as e:
            print(f"[media_fetcher] Wikimedia error for '{query}': {e}")
            return []

        found: List[Dict] = []
        # Prefer GODL-India / CC / Public domain files
        pages.sort(key=lambda p: p.get("index", 999))
        for page in pages:
            if len(found) >= max_hits:
                break
            title = page.get("title", "")
            uid = f"wiki:{page.get('pageid')}"
            if uid in self.used_ids:
                continue
            if any(b in title.lower() for b in WIKI_BAD_TITLE_WORDS):
                continue
            info_list = page.get("imageinfo", [])
            if not info_list:
                continue
            info = info_list[0]
            mime = info.get("mime", "")
            if mime not in ("image/jpeg", "image/png"):
                continue
            if info.get("width", 0) < 600 or info.get("height", 0) < 350:
                continue

            url = info.get("thumburl") or info.get("url")
            if not url:
                continue

            extmeta = info.get("extmetadata") or {}
            lic = (extmeta.get("LicenseShortName") or {}).get("value", "CC")
            out = self._download_and_validate_image(url, dest_dir / f"{prefix}_{len(found)+1}")
            if out:
                self.used_ids.add(uid)
                credit = f"Wikimedia Commons ({title.replace('File:', '')}, {lic})"
                self.credits.append(credit)
                found.append(
                    {
                        "type": "image",
                        "path": out,
                        "credit": credit,
                        "credit_short": f"Wikimedia Commons ({lic})",
                    }
                )
        return found

    def _fetch_article_image(
        self,
        rss_image: str,
        resolved_url: str,
        source_name: str,
        dest: Path,
    ) -> Optional[Dict]:
        img_url = rss_image.strip()
        if not img_url and resolved_url and "news.google.com" not in resolved_url:
            img_url = self._extract_og_image_url(resolved_url)
        if not img_url:
            return None
        uid = f"art:{img_url}"
        if uid in self.used_ids:
            return None

        out = self._download_and_validate_image(img_url, dest, referer=resolved_url)
        if not out:
            return None
        self.used_ids.add(uid)
        credit = f"News image via {source_name} ({resolved_url or img_url})"
        self.credits.append(credit)
        return {
            "type": "article_image",
            "path": out,
            "credit": credit,
            "credit_short": f"फोटो स्रोत: {source_name}",
        }

    def _search_openverse_image(self, query: str, dest: Path) -> Optional[Dict]:
        if not query:
            return None
        try:
            resp = SESSION.get(
                "https://api.openverse.org/v1/images/",
                params={"q": query[:90], "page_size": 8},
                timeout=15,
            )
            resp.raise_for_status()
            results = resp.json().get("results", [])
        except Exception as e:
            print(f"[media_fetcher] Openverse error for '{query}': {e}")
            return None

        for item in results:
            uid = f"ov:{item.get('id')}"
            if uid in self.used_ids:
                continue
            url = item.get("url", "")
            if not url:
                continue
            out = self._download_and_validate_image(url, dest)
            if out:
                self.used_ids.add(uid)
                lic = item.get("license", "CC").upper()
                credit = f"Image by {item.get('creator') or 'contributor'} via Openverse ({lic})"
                self.credits.append(credit)
                return {
                    "type": "image",
                    "path": out,
                    "credit": credit,
                    "credit_short": f"Openverse ({lic})",
                }
        return None

    def _search_pixabay_fallback(self, query: str, dest: Path) -> Optional[Dict]:
        if not self.pixabay_key or not query:
            return None
        # Try video first for motion fallback
        try:
            resp = SESSION.get(
                "https://pixabay.com/api/videos/",
                params={"key": self.pixabay_key, "q": query[:95], "per_page": 6, "safesearch": "true"},
                timeout=15,
            )
            resp.raise_for_status()
            for hit in resp.json().get("hits", []):
                uid = f"pxv:{hit.get('id')}"
                if uid in self.used_ids:
                    continue
                vids = hit.get("videos", {})
                chosen = vids.get("medium") or vids.get("large") or vids.get("small")
                if not chosen or not chosen.get("url"):
                    continue
                out = self._download_video(chosen["url"], dest.with_suffix(".mp4"))
                if out:
                    self.used_ids.add(uid)
                    credit = f"Stock video by {hit.get('user', 'contributor')} via Pixabay"
                    self.credits.append(credit)
                    return {"type": "video", "path": out, "credit": credit, "credit_short": "Pixabay"}
        except Exception as e:
            print(f"[media_fetcher] Pixabay video fallback error: {e}")

        try:
            resp = SESSION.get(
                "https://pixabay.com/api/",
                params={"key": self.pixabay_key, "q": query[:95], "image_type": "photo", "per_page": 6, "safesearch": "true"},
                timeout=15,
            )
            resp.raise_for_status()
            for hit in resp.json().get("hits", []):
                uid = f"pxi:{hit.get('id')}"
                if uid in self.used_ids:
                    continue
                url = hit.get("largeImageURL") or hit.get("webformatURL")
                if not url:
                    continue
                out = self._download_and_validate_image(url, dest)
                if out:
                    self.used_ids.add(uid)
                    credit = f"Stock photo by {hit.get('user', 'contributor')} via Pixabay"
                    self.credits.append(credit)
                    return {"type": "image", "path": out, "credit": credit, "credit_short": "Pixabay"}
        except Exception as e:
            print(f"[media_fetcher] Pixabay image fallback error: {e}")
        return None

    def fetch_for_segment(
        self,
        entity_queries: List[str],
        media_queries: List[str],
        out_dir: Path,
        prefix: str,
        rss_image: str = "",
        resolved_url: str = "",
        source_name: str = "",
        headline_hi: str = "",
        target_count: int = 3,
        include_headline_card: bool = True,
    ) -> List[Dict]:
        """
        Hybrid Safe-First order:
          1. Wikimedia Commons real photos (GODL-India / CC) across multiple specific queries
          2. Actual article photo (RSS thumbnail or decoded og:image), flagged for framed display
          3. Auto TV source headline card (100% accurate & strike-free)
          4. Openverse / Pixabay stock ONLY as last-resort fallback
        """
        out_dir.mkdir(parents=True, exist_ok=True)
        assets: List[Dict] = []

        # 1. Real Wikimedia photos (up to 2 distinct photos per story)
        for q_idx, eq in enumerate(entity_queries[:3]):
            if len(assets) >= 2:
                break
            hits = self._search_wikimedia_images(
                eq, out_dir, f"{prefix}_w{q_idx+1}", max_hits=(2 - len(assets))
            )
            assets.extend(hits)

        # 2. Actual article image (framed TV card + on-screen credit badge)
        if rss_image or resolved_url:
            art = self._fetch_article_image(
                rss_image, resolved_url, source_name or "News Source", out_dir / f"{prefix}_article"
            )
            if art:
                # Put the real breaking-news article photo FIRST for immediate relevance!
                assets.insert(0, art)

        # 3. Last-resort fallback ONLY if zero real visuals matched
        if not assets:
            for m_idx, mq in enumerate(media_queries[:2]):
                got = self._search_openverse_image(mq, out_dir / f"{prefix}_ov{m_idx+1}")
                if got:
                    assets.append(got)
                    break
        if not assets:
            for m_idx, mq in enumerate(media_queries[:2]):
                got = self._search_pixabay_fallback(mq, out_dir / f"{prefix}_px{m_idx+1}")
                if got:
                    assets.append(got)
                    break

        # 4. Append sleek TV headline/source card if still under target_count
        if include_headline_card and headline_hi and len(assets) < target_count:
            assets.append(
                {
                    "type": "headline_card",
                    "headline": headline_hi,
                    "source_name": source_name or "मुख्य समाचार",
                    "credit": "",
                    "credit_short": "",
                }
            )

        return assets[:target_count]