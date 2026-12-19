import datetime
import json
import os
from typing import Dict, List
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

PRIMARY_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
FALLBACK_MODELS = [PRIMARY_MODEL, "gemini-3.5-flash-lite"]

MIN_NEWS = int(os.getenv("MIN_NEWS", "6"))
MAX_NEWS = int(os.getenv("MAX_NEWS", "12"))


class NewsSegment(BaseModel):
    headline_hi: str = Field(
        description="Short news headline for screen (max 10 words). Keep English words/acronyms/brands in English script."
    )
    narration_tts_hi: str = Field(
        description="Natural spoken female Hindi anchor script for TTS (45-70 words). Write EVERYTHING in Devanagari script so Hindi TTS pronounces smoothly. No emojis."
    )
    narration_display_hi: str = Field(
        description="EXACT SAME sentences in the exact same order & sentence count as narration_tts_hi (use matching । or . breaks), EXCEPT write English words, acronyms, brands, and common English terms in English (Latin) script for on-screen subtitles."
    )
    entity_queries: List[str] = Field(
        description="2-3 specific proper-noun English queries for Wikimedia Commons real photos (politicians, courts, cities, landmarks, institutions)"
    )
    media_queries: List[str] = Field(
        description="2 short fallback English visual queries for Openverse/Pixabay only if no real photo exists"
    )
    source_name: str = Field(description="Original news source name")
    source_url: str = Field(description="Exact URL of the chosen article from the input list")


class VideoMeta(BaseModel):
    title_hi: str = Field(
        description="Catchy accurate Hindi+English YouTube title (max 90 chars); keep English words/acronyms in English script."
    )
    description_hi: str = Field(
        description="YouTube description summarizing the stories with credits; keep English words/acronyms in English script."
    )
    tags: List[str] = Field(description="8-12 relevant Hindi/English YouTube tags")


class DailyNewsPackage(BaseModel):
    date_hi: str = Field(description="Today's date written naturally in Hindi (e.g. 19 दिसंबर 2026)")
    thumbnail_headline_hi: str = Field(
        description="Very short punchy headline for thumbnail (3-5 words); keep English words/acronyms in English script."
    )
    ticker_items_hi: List[str] = Field(
        description="Concise headline bullets matching the selected stories; keep English words/acronyms in English script."
    )

    long_intro_tts_hi: str = Field(
        description="Warm energetic female Hindi anchor intro for TTS (20-30 words). Pure Devanagari. Do not hardcode the number 5."
    )
    long_intro_display_hi: str = Field(
        description="Exact same intro sentence(s) as long_intro_tts_hi, with any English words in English script."
    )

    segments: List[NewsSegment] = Field(
        description=f"Between {MIN_NEWS} and {MAX_NEWS} genuinely distinct, important India news stories"
    )

    long_outro_tts_hi: str = Field(
        description="Short female Hindi anchor outro for TTS asking viewers to subscribe (18-25 words). Pure Devanagari."
    )
    long_outro_display_hi: str = Field(
        description="Exact same outro sentence(s) as long_outro_tts_hi, with English words like Subscribe/Like/Share in English script."
    )
    long_meta: VideoMeta

    short_narration_tts_hi: str = Field(
        description="Fast punchy female Hindi roundup of top 3 stories for TTS (105-125 words total). Pure Devanagari. No emojis."
    )
    short_narration_display_hi: str = Field(
        description="Exact same sentences in the exact same order & sentence count as short_narration_tts_hi, with English words/acronyms/brands in English script for on-screen captions."
    )
    short_headline_hi: str = Field(
        description="Top bold title banner for the Short (max 7 words); keep English words/acronyms in English script."
    )
    short_media_queries: List[str] = Field(description="3 short fallback English queries")
    short_meta: VideoMeta


def generate_daily_script(candidates: List[Dict]) -> DailyNewsPackage:
    api_key = os.environ["GEMINI_API_KEY"]
    client = genai.Client(api_key=api_key)

    today_ist = (
        datetime.datetime.now(datetime.timezone.utc)
        + datetime.timedelta(hours=5, minutes=30)
    ).strftime("%d %B %Y")

    trimmed = [{k: v for k, v in item.items() if k != "rss_image"} for item in candidates]
    news_blob = json.dumps(trimmed, ensure_ascii=False, indent=2)

    prompt = f"""
You are a senior female Hindi news anchor and producer for a daily Indian news YouTube channel.
Today's date (IST): {today_ist}.

From the candidate Indian news items below, select between {MIN_NEWS} and {MAX_NEWS} of the most important, DISTINCT trending stories.
- Decide the exact count dynamically based on news strength: pick {MIN_NEWS}–8 on a quieter news day, or 9–{MAX_NEWS} when there are plenty of major distinct stories.
- NEVER pad with weak trivia, gossip, or duplicate articles covering the same event.
- Keep each story crisp (45–70 words) so even a {MAX_NEWS}-story bulletin stays energetic and watchable.
- Do NOT hardcode "5 बड़ी खबरें" in the intro—keep the intro accurate to the actual number of stories you selected (or say "आज की सभी बड़ी खबरें").
- Stick STRICTLY to the facts in the candidate items—do NOT invent facts, quotes, or numbers.

CRITICAL — TWO-TRACK LANGUAGE RULES:
1. Anchor grammar MUST be natural FEMININE Hindi (e.g., "करती हूँ", "बताती हूँ").
2. `*_tts_hi` fields (FOR SPEECH ONLY):
   - Write EVERYTHING in Devanagari script (e.g., "एफआईआर", "इसरो", "सुप्रीम कोर्ट", "सब्सक्राइब") so Hindi voiceover sounds completely smooth and natural.
   - NO emojis, hashtags, bullet symbols, or URLs.
3. `*_display_hi`, `headline_hi`, `thumbnail_headline_hi`, `short_headline_hi`, `title_hi`, `description_hi` (FOR ON-SCREEN TEXT):
   - Write Hindi words in Devanagari, and write English words, acronyms, brands, tech/sports/legal/finance terms directly in English (Latin) script!
     Examples: "FIR", "ISRO", "RBI", "UPI", "GDP", "GST", "IPL", "AI", "PM", "CM", "BCCI", "Supreme Court", "High Court", "Budget", "Police", "Report", "Flight", "Match", "Update", "Subscribe", "Like", "Share".
   - Every `*_display_hi` field MUST have the EXACT SAME sentences in the exact same order and exact same sentence count (same । / . punctuation) as its matching `*_tts_hi` field so subtitles sync accurately to speech!
4. For `entity_queries`, give 2–3 SPECIFIC proper-noun English phrases that actually exist on Wikimedia Commons.
5. Keep `media_queries` short and English (fallback only).
6. Preserve exact `source_url` from the input list for every selected segment.
7. For `short_meta.title_hi`, end with "#Shorts".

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
            pkg = DailyNewsPackage.model_validate_json(response.text)
            if len(pkg.segments) > MAX_NEWS:
                pkg.segments = pkg.segments[:MAX_NEWS]
            return pkg
        except Exception as e:
            last_err = e
            print(f"[script_writer] Model {model} failed: {e}")

    raise RuntimeError(f"All Gemini models failed. Last error: {last_err}")