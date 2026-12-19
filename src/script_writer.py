import datetime
import json
import os
from typing import Dict, List
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

PRIMARY_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
FALLBACK_MODELS = [PRIMARY_MODEL, "gemini-3.6-flash", "gemini-3.5-flash-lite"]


def _build_schema(min_news: int, max_news: int):
    class NewsSegment(BaseModel):
        headline: str = Field(description="Short news headline for screen (max 10 words).")
        narration_tts: str = Field(
            description="Natural spoken female anchor script for TTS (45-68 words). Written in the native script of the target language for smooth pronunciation. No emojis."
        )
        narration_display: str = Field(
            description="EXACT SAME sentences, exact same order & sentence count as narration_tts, with English words/acronyms/brands written in English script for on-screen subtitles."
        )
        entity_queries: List[str] = Field(
            description="2-3 specific proper-noun English queries for Wikimedia Commons real photos."
        )
        media_queries: List[str] = Field(
            description="2 short fallback English visual queries for Openverse/Pixabay."
        )
        source_name: str = Field(description="Original news source name")
        source_url: str = Field(description="Exact URL of the chosen article from the input list")

    class ShortSegment(BaseModel):
        story_index: int = Field(
            description="1-based index of the EXACT matching story from `segments` (must match what this segment discusses!)."
        )
        narration_tts: str = Field(
            description="Crisp spoken female anchor script for this 1 story in the Short (28-36 words). Native script for smooth TTS. No emojis."
        )
        narration_display: str = Field(
            description="Exact same sentence(s) & sentence count as narration_tts, keeping English words/acronyms/brands in English script for on-screen captions."
        )

    class VideoMeta(BaseModel):
        title: str = Field(description="Clean high-CTR YouTube title following the exact requested template.")
        description: str = Field(description="Clear YouTube description summarizing the covered stories.")
        tags: List[str] = Field(description="8-12 relevant YouTube tags")

    class DailyNewsPackage(BaseModel):
        date_display: str = Field(description="Today's date written naturally in the edition language (short & crisp).")
        thumbnail_headline: str = Field(description="Very short punchy headline for thumbnail (3-5 words).")

        long_intro_tts: str = Field(description="Warm energetic female anchor intro (18-26 words). Do not hardcode 5.")
        long_intro_display: str = Field(description="Exact same intro sentence(s) with English words in English script.")

        segments: List[NewsSegment] = Field(
            description=f"Between {min_news} and {max_news} genuinely distinct, important stories."
        )

        long_outro_tts: str = Field(description="Short female anchor outro asking viewers to subscribe (16-22 words).")
        long_outro_display: str = Field(description="Exact same outro sentence(s) with English words like Subscribe in English script.")
        long_meta: VideoMeta

        short_segments: List[ShortSegment] = Field(
            description="EXACTLY 3 segments covering the 3 biggest stories from `segments` (each linked by its exact 1-based `story_index`)."
        )
        short_meta: VideoMeta

    return DailyNewsPackage


def _language_rules(lang: str) -> str:
    if lang == "hi":
        return """
- Anchor language: Hindi (natural FEMININE verbs like "करती हूँ", "बताती हूँ").
- `*_tts` fields: Write EVERYTHING in Devanagari script (e.g., "एफआईआर", "इसरो", "सुप्रीम कोर्ट", "सब्सक्राइब") so Hindi TTS speaks smoothly.
- `*_display`, `headline`, `thumbnail_headline`, `title`, `description`: Write Hindi in Devanagari, and English words/acronyms/brands/tech/sports/finance terms in English (Latin) script (e.g., "FIR", "ISRO", "RBI", "UPI", "IPL", "AI", "Supreme Court", "Budget", "Subscribe").
- `date_display` example: "19 दिसंबर 2026".
"""
    if lang == "ml":
        return """
- Anchor language: Natural spoken Malayalam (Kerala newsroom tone, clear & engaging).
- `*_tts` fields: Write EVERYTHING in Malayalam script (translating any English input headlines cleanly into Malayalam script) so Malayalam TTS speaks smoothly without English stuttering.
- `*_display`, `headline`, `thumbnail_headline`, `title`, `description`: Write Malayalam in Malayalam script, and English words/acronyms/brands/tech/sports terms in English (Latin) script (e.g., "AI", "ISRO", "IPL", "KSRTC", "FIR", "CM", "Apple", "Google", "Subscribe").
- `date_display` example: "19 ഡിസംബർ 2026".
"""
    return """
- Anchor language: Clear, engaging Indian English (news presenter tone).
- `*_tts` and `*_display` should both be identical clean spoken English (write acronyms naturally like "ISRO", "RBI", "IPL", "AI").
- `date_display` example: "19 Dec 2026".
"""


def generate_daily_script(candidates: List[Dict], cfg: Dict):
    api_key = os.environ["GEMINI_API_KEY"]
    client = genai.Client(api_key=api_key)

    min_news = cfg["min_news"]
    max_news = cfg["max_news"]
    schema = _build_schema(min_news, max_news)

    now_ist = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)
    date_long = now_ist.strftime("%d %b %Y")   # e.g. 19 Dec 2026
    date_short = now_ist.strftime("%d %b")     # e.g. 19 Dec

    trimmed = [{k: v for k, v in item.items() if k != "rss_image"} for item in candidates]
    news_blob = json.dumps(trimmed, ensure_ascii=False, indent=2)

    prompt = f"""
You are a senior female news anchor and producer creating the "{cfg['brand']}" daily YouTube bulletin ({cfg['category'].upper()} edition).
Today's date (IST): {date_long}.

Editorial Focus:
{cfg['focus_instructions']}

Selection Rules:
- Select between {min_news} and {max_news} genuinely distinct, important stories from the candidates below.
- Never pad with trivia or duplicate articles covering the same event.
- Base ALL facts strictly on the candidate JSON—do NOT invent facts, quotes, or numbers.
- Keep each story crisp (45–68 words). Do NOT hardcode "5 stories".
- For `short_segments`, pick EXACTLY 3 biggest stories from your `segments` and set `story_index` to that story's EXACT 1-based position in `segments` (so the visuals match the spoken story 100%!). Keep each Short segment tightly 28–36 words so all 3 together stay under 55 seconds.

Language Rules:
{_language_rules(cfg['lang'])}
- Every `*_display` field MUST have the EXACT SAME sentences, order, and sentence count (same । / . punctuation) as its matching `*_tts` field.
- NO emojis, hashtags, bullet symbols, or URLs inside `*_tts` narration fields.
- `entity_queries` MUST be 2–3 specific proper-noun English phrases that exist on Wikimedia Commons.
- Preserve exact `source_url` from the input list for every selected segment.

Title Template Rules (STRICT):
- `long_meta.title` (under 88 chars, NO clickbait/all-caps spam):
  LEAD with the top 2 biggest stories (do NOT start with "Today's Top News" / "आज की बड़ी खबरें"), formatted as:
  `[Top Story 1], [Top Story 2] | {date_long} | {cfg['title_suffix']}`
- `short_meta.title` (STRICTLY under 65 chars):
  `[Biggest Hook] + {cfg['short_plus_label']} | {date_short} #Shorts`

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
                    response_schema=schema,
                    temperature=0.35,
                ),
            )
            pkg = schema.model_validate_json(response.text)
            if len(pkg.segments) > max_news:
                pkg.segments = pkg.segments[:max_news]
            # Validate short_segments story_index safely
            n = len(pkg.segments)
            for idx, ss in enumerate(pkg.short_segments[:3], 1):
                if not (1 <= ss.story_index <= n):
                    ss.story_index = min(idx, n)
            pkg.short_segments = pkg.short_segments[:3]
            return pkg
        except Exception as e:
            last_err = e
            print(f"[script_writer] Model {model} failed: {e}")

    raise RuntimeError(f"All Gemini models failed. Last error: {last_err}")