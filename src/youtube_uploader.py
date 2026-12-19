import os
from pathlib import Path
from typing import List, Optional
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def _get_youtube_service():
    creds = Credentials(
        token=None,
        refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YOUTUBE_CLIENT_ID"],
        client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
        scopes=SCOPES,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def _clean_tags(tags: List[str], max_total_chars: int = 440) -> List[str]:
    out, total = [], 0
    for tag in tags:
        t = tag.replace("<", "").replace(">", "").strip()
        if not t:
            continue
        if total + len(t) + 1 > max_total_chars:
            break
        out.append(t)
        total += len(t) + 1
    return out


def upload_video(
    video_path: Path,
    title: str,
    description: str,
    tags: List[str],
    thumbnail_path: Optional[Path] = None,
    privacy_status: Optional[str] = None,
) -> str:
    youtube = _get_youtube_service()
    privacy = (privacy_status or os.getenv("YOUTUBE_PRIVACY_STATUS", "private")).lower()
    if privacy not in ("private", "unlisted", "public"):
        privacy = "private"

    safe_title = title.replace("<", "").replace(">", "").strip()[:98]
    safe_desc = description.replace("<", "").replace(">", "").strip()[:4800]

    body = {
        "snippet": {
            "title": safe_title,
            "description": safe_desc,
            "tags": _clean_tags(tags),
            "categoryId": "25",  # News & Politics
            "defaultLanguage": "hi",
            "defaultAudioLanguage": "hi",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(str(video_path), chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"[youtube_uploader] Uploading {video_path.name}: {int(status.progress() * 100)}%")

    video_id = response["id"]
    print(f"[youtube_uploader] Uploaded ({privacy}): https://youtu.be/{video_id}")

    if thumbnail_path and thumbnail_path.exists():
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg"),
            ).execute()
            print(f"[youtube_uploader] Thumbnail set for {video_id}")
        except Exception as e:
            print(f"[youtube_uploader] Thumbnail skipped/failed (channel phone verification required?): {e}")

    return video_id
