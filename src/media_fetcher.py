import os
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
import requests

USER_AGENT = "HindiNewsBot/1.0 (https://github.com/automated-hindi-news)"
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": USER_AGENT})


class MediaFetcher:
    def __init__(self) -> None:
        self.pixabay_key = os.getenv("PIXABAY_API_KEY", "").strip()
        self.used_ids: Set[str] = set()
        self.credits: List[str] = []

    def _download(self, url: str, dest: Path, timeout: int = 30) -> bool:
        try:
            with SESSION.get(url, stream=True, timeout=timeout) as r:
                r.raise_for_status()
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("wb") as f:
                    for chunk in r.iter_content(chunk_size=65536):
                        if chunk:
                            f.write(chunk)
            return dest.exists() and dest.stat().st_size > 8_000
        except Exception as e:
            print(f"[media_fetcher] Download failed ({url[:70]}): {e}")
            return False

    def _search_wikimedia_image(self, query: str, dest: Path) -> Optional[Dict]:
        if not query:
            return None
        try:
            resp = SESSION.get(
                "https://commons.wikimedia.org/w/api.php",
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrnamespace": 6,
                    "gsrlimit": 10,
                    "gsrsearch": query,
                    "prop": "imageinfo",
                    "iiprop": "url|mime|size",
                    "iiurlwidth": 1280,
                    "format": "json",
                },
                timeout=15,
            )
            resp.raise_for_status()
            pages = resp.json().get("query", {}).get("pages", {})
        except Exception as e:
            print(f"[media_fetcher] Wikimedia error for '{query}': {e}")
            return None

        bad_words = ("logo", "icon", "signature", "stamp", "coat_of_arms", "seal")
        for page in pages.values():
            title = page.get("title", "")
            uid = f"wiki:{page.get('pageid')}"
            if uid in self.used_ids:
                continue
            if any(b in title.lower() for b in bad_words):
                continue
            info_list = page.get("imageinfo", [])
            if not info_list:
                continue
            info = info_list[0]
            mime = info.get("mime", "")
            w = info.get("width", 0)
            h = info.get("height", 0)
            if mime not in ("image/jpeg", "image/png") or w < 640 or h < 360:
                continue
            url = info.get("thumburl") or info.get("url")
            if not url:
                continue
            ext = ".png" if mime == "image/png" else ".jpg"
            out = dest.with_suffix(ext)
            if self._download(url, out):
                self.used_ids.add(uid)
                credit = f"Wikimedia Commons ({title.replace('File:', '')})"
                self.credits.append(credit)
                return {"type": "image", "path": out, "credit": credit}
        return None

    def _search_pixabay_video(self, query: str, dest: Path) -> Optional[Dict]:
        if not self.pixabay_key or not query:
            return None
        try:
            resp = SESSION.get(
                "https://pixabay.com/api/videos/",
                params={
                    "key": self.pixabay_key,
                    "q": query[:95],
                    "per_page": 8,
                    "safesearch": "true",
                },
                timeout=15,
            )
            resp.raise_for_status()
            hits = resp.json().get("hits", [])
        except Exception as e:
            print(f"[media_fetcher] Pixabay video error for '{query}': {e}")
            return None

        for hit in hits:
            uid = f"pxv:{hit.get('id')}"
            if uid in self.used_ids:
                continue
            videos = hit.get("videos", {})
            chosen = videos.get("large") or videos.get("medium") or videos.get("small")
            if not chosen or not chosen.get("url"):
                continue
            # Prefer reasonable download size (< 45 MB) for fast CI builds
            if chosen.get("size", 0) > 45_000_000 and videos.get("medium", {}).get("url"):
                chosen = videos["medium"]
            out = dest.with_suffix(".mp4")
            if self._download(chosen["url"], out, timeout=45):
                self.used_ids.add(uid)
                credit = f"Video by {hit.get('user', 'Pixabay contributor')} via Pixabay"
                self.credits.append(credit)
                return {"type": "video", "path": out, "credit": credit}
        return None

    def _search_pixabay_image(self, query: str, dest: Path) -> Optional[Dict]:
        if not self.pixabay_key or not query:
            return None
        try:
            resp = SESSION.get(
                "https://pixabay.com/api/",
                params={
                    "key": self.pixabay_key,
                    "q": query[:95],
                    "image_type": "photo",
                    "per_page": 8,
                    "safesearch": "true",
                },
                timeout=15,
            )
            resp.raise_for_status()
            hits = resp.json().get("hits", [])
        except Exception as e:
            print(f"[media_fetcher] Pixabay image error for '{query}': {e}")
            return None

        for hit in hits:
            uid = f"pxi:{hit.get('id')}"
            if uid in self.used_ids:
                continue
            url = hit.get("largeImageURL") or hit.get("webformatURL")
            if not url:
                continue
            out = dest.with_suffix(".jpg")
            if self._download(url, out):
                self.used_ids.add(uid)
                credit = f"Photo by {hit.get('user', 'Pixabay contributor')} via Pixabay"
                self.credits.append(credit)
                return {"type": "image", "path": out, "credit": credit}
        return None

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
            url = item.get("url")
            if not url or not any(url.lower().endswith(ext) for ext in (".jpg", ".jpeg", ".png")):
                continue
            ext = ".png" if url.lower().endswith(".png") else ".jpg"
            out = dest.with_suffix(ext)
            if self._download(url, out):
                self.used_ids.add(uid)
                credit = f"Image by {item.get('creator') or 'contributor'} via Openverse ({item.get('license', 'CC')})"
                self.credits.append(credit)
                return {"type": "image", "path": out, "credit": credit}
        return None

    def fetch_for_segment(
        self,
        media_queries: List[str],
        entity_query: str,
        out_dir: Path,
        prefix: str,
        count: int = 2,
    ) -> List[Dict]:
        """Returns up to `count` mixed photo/video assets for a news segment."""
        out_dir.mkdir(parents=True, exist_ok=True)
        assets: List[Dict] = []

        # 1. Try real subject photo from Wikimedia first (great for Indian news authenticity)
        if entity_query:
            wiki = self._search_wikimedia_image(entity_query, out_dir / f"{prefix}_wiki")
            if wiki:
                assets.append(wiki)

        # 2. Fill remaining slots with Pixabay video B-roll, then Pixabay/Openverse photo
        idx = 0
        for q in media_queries:
            if len(assets) >= count:
                break
            idx += 1
            dest = out_dir / f"{prefix}_{idx}"
            got = self._search_pixabay_video(q, dest)
            if not got:
                got = self._search_pixabay_image(q, dest)
            if not got:
                got = self._search_openverse_image(q, dest)
            if got:
                assets.append(got)

        # 3. Extra broad fallback if nothing matched at all
        if not assets:
            fallback = self._search_pixabay_video("india news city", out_dir / f"{prefix}_fb")
            if not fallback:
                fallback = self._search_pixabay_image("india", out_dir / f"{prefix}_fb")
            if fallback:
                assets.append(fallback)

        return assets
