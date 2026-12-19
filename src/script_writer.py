import datetime
import json
import os
from typing import List, Dict
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

PRIMARY_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
FALLBACK_MODELS = [PRIMARY_MODEL, "gemini-3.5-flash-lite"]


class NewsSegment(BaseModel):
    headline_hi: str = Field(description="Short Hindi headline for screen banner (max 10 words)")
    narration_hi: str = Field(description="Natural spoken Hindi anchor script (60-85 words, Devanagari, no emojis)")
    media_queries: List[str] = Field(description="2-3 short English visual search queries for Pixabay stock B-roll")
    entity_query: str = Field(description="Main public figure, organization, or Indian city in English for Wikimedia photo lookup (or empty string)")
    source_name: str = Field(description="Original news source name")
    source_url: str = Field(description="Exact URL of the chosen article from the input list")


class VideoMeta(BaseModel):
    title_hi: str = Field(description="Catchy accurate Hindi YouTube title (max 90 chars)")
    description_hi: str = Field(description="YouTube description in Hindi summarizing the stories with credits")
    tags: List[str] = Field(description="8-12 relevant Hindi/English YouTube tags")


class DailyNewsPackage(BaseModel):
    date_hi: str = Field(description="Today's date written naturally in Hindi")
    thumbnail_headline_hi: str = Field(description="Very short punchy Hindi headline for thumbnail (3-5 words)")
    ticker_items_hi: List[str] = Field(description="5 concise Hindi breaking-news ticker lines")

    # Long-form 16:9 bulletin
    long_intro_hi: str = Field(description="Warm energetic Hindi news bulletin intro (20-30 words)")
    segments: List[NewsSegment] = Field(description="Exactly 5 top distinct India news stories")
    long_outro_hi: str = Field(description="Short Hindi outro asking viewers to subscribe for daily updates (18-25 words)")
    long_meta: VideoMeta

    # Short 9:16 vertical roundup (target < 55 seconds)
    short_narration_hi: str = Field(description="Fast punchy Hindi roundup of top 3 stories (105-125 words total, Devanagari, no emojis)")
    short_headline_hi: str = Field(description="Top bold Hindi title banner for the Short (max 7 words)")
    short_media_queries: List[str] = Field(description="4 short English visual search queries matching the Short's stories")
    short_meta: VideoMeta


def generate_daily_script(candidates: List[Dict]) -> DailyNewsPackage:
    api_key = os.environ["GEMINI_API_KEY"]
    client = genai.Client(api_key=api_key)

    today_ist = (
        datetime.datetime.now(datetime.timezone.utc)
        + datetime.timedelta(hours=5, minutes=30)
    ).strftime("%d %B %Y")

    news_blob = json.dumps(candidates, ensure_ascii=False, indent=2)

    prompt = f"""
You are a senior Hindi TV news anchor and producer for a daily Indian news YouTube channel.
Today's date (IST): {today_ist}.

From the candidate Indian news items below, select the 5 most important and DISTINCT trending stories (avoid duplicates covering the same event).
Produce accurate, neutral, engaging Hindi news scripts strictly based ONLY on the facts in the candidate items—do NOT invent facts, quotes, or numbers.

Rules:
- All narration fields MUST be written in clean, natural spoken Hindi (Devanagari script).
- Do NOT put emojis, hashtags, bullet symbols, or URLs inside narration fields (they are sent directly to TTS).
- Use `long_intro_hi` + 5 `segments` + `long_outro_hi` for a crisp ~3-minute 16:9 bulletin.
- Use `short_narration_hi` (105–125 words) for a fast <55-second 9:16 YouTube Short covering the top 3 stories.
- Keep `media_queries` and `entity_query` strictly in English so stock media APIs return good visuals.
- Preserve exact `source_url` from the input list for every selected segment.
- For `short_meta.title_hi`, end with "#Shorts".

Candidate news JSON:
{news_blob}
"""

    last_err = None
    for model in dict.fromkeys(FALLBACK_MODELS):
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=DailyNewsPackage,
                    temperature=0.4,
                ),
            )
            return DailyNewsPackage.model_validate_json(response.text)
        except Exception as e:
            last_err = e
            print(f"[script_writer] Model {model} failed: {e}")

    raise RuntimeError(f"All Gemini models failed. Last error: {last_err}")


if __name__ == "__main__":
    from news_fetcher import fetch_trending_news

    items = fetch_trending_news(limit=10)
    pkg = generate_daily_script(items)
    print(pkg.model_dump_json(indent=2))
