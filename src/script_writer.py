import datetime
import json
import os
from typing import Dict, List, Literal, Optional
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

PRIMARY_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
FALLBACK_MODELS = [PRIMARY_MODEL, "gemini-3.6-flash", "gemini-3.5-flash-lite"]


def _build_schema(min_news: int, max_news: int):
    class DiagramItem(BaseModel):
        label: str = Field(description="Short label, date, or big stat (e.g. '₹1,200 Cr', 'Step 1', 'Before', 'ISRO').")
        detail: str = Field(description="Concise fact/unit/value (max 10 words, strictly from article).")
        numeric_value: Optional[float] = Field(
            default=None,
            description="Real numeric value ONLY when diagram_type is bar_chart (do NOT invent numbers!).",
        )

    class NewsDiagram(BaseModel):
        diagram_type: Literal["stat_callout", "bar_chart", "timeline", "comparison", "bullet_flow"] = Field(
            description="Best editorial diagram type to explain this news story clearly."
        )
        title: str = Field(description="Crisp 3-6 word diagram title.")
        items: List[DiagramItem] = Field(description="1 item for stat_callout, 2 for comparison, 3 for bullet_flow, 3-4 for timeline/bar_chart.")

    class NewsSegment(BaseModel):
        headline: str = Field(description="Short news headline for screen (max 10 words).")
        highlight_keywords: List[str] = Field(
            description="2-4 exact key words/short phrases that appear verbatim inside narration_display or headline to highlight in RED."
        )
        diagram: NewsDiagram = Field(description="Structured visual explainer diagram summarizing this story's facts.")
        narration_tts: str = Field(
            description="Natural spoken female anchor script for TTS (45-68 words). Native script for smooth pronunciation. No emojis."
        )
        narration_display: str = Field(
            description="EXACT SAME sentences, exact same order & sentence count as narration_tts, keeping English words/acronyms/brands in English script for on-screen subtitles."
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
            description="1-based index of the EXACT matching story from `segments`."
        )
        highlight_keywords: List[str] = Field(
            description="1-3 exact key words/short phrases appearing verbatim in narration_display to highlight in RED."
        )
        narration_tts: str = Field(
            description="Crisp spoken female anchor script for this 1 story (28-36 words). Native script. No emojis."
        )
        narration_display: str = Field(
            description="Exact same sentence(s) & sentence count as narration_tts, English words in English script."
        )

    class VideoMeta(BaseModel):
        title: str = Field(description="Clean high-CTR YouTube title following exact template.")
        description: str = Field(description="Clear YouTube description summarizing covered stories.")
        tags: List[str] = Field(description="8-12 relevant YouTube tags")

    class DailyNewsPackage(BaseModel):
        date_display: str = Field(description="Today's date written naturally in edition language.")
        thumbnail_headline: str = Field(description="Very short punchy headline (3-5 words).")
        thumbnail_highlights: List[str] = Field(description="1-2 exact words from thumbnail_headline to highlight in RED.")

        long_intro_tts: str = Field(description="Warm energetic female anchor intro (18-26 words).")
        long_intro_display: str = Field(description="Exact same intro sentence(s) with English words in English script.")

        segments: List[NewsSegment] = Field(
            description=f"Between {min_news} and {max_news} genuinely distinct, important stories."
        )

        long_outro_tts: str = Field(description="Short female anchor outro asking to subscribe (16-22 words).")
        long_outro_display: str = Field(description="Exact same outro with English words like Subscribe in English script.")
        long_meta: VideoMeta

        short_segments: List[ShortSegment] = Field(
            description="EXACTLY 3 segments covering the 3 biggest stories from `segments` (linked by exact 1-based `story_index`)."
        )
        short_meta: VideoMeta

    return DailyNewsPackage


def _language_rules(lang: str) -> str:
    if lang == "hi":
        return """
- Anchor language: Hindi (natural FEMININE verbs like "करती हूँ", "बताती हूँ").
- `*_tts`: Write EVERYTHING in Devanagari script so Hindi TTS speaks smoothly.
- `*_display`, `headline`, `thumbnail_headline`, `diagram`, `title`, `description`: Hindi in Devanagari + English words/acronyms/brands in English (Latin) script (e.g., "FIR", "ISRO", "RBI", "UPI", "IPL", "AI", "Supreme Court", "Budget", "Subscribe").
- `date_display` example: "20 दिसंबर 2026".
"""
    if lang == "ml":
        return """
- Anchor language: Natural spoken Malayalam (Kerala newsroom tone).
- `*_tts`: Write EVERYTHING in Malayalam script so Malayalam TTS speaks smoothly.
- `*_display`, `headline`, `thumbnail_headline`, `diagram`, `title`, `description`: Malayalam in Malayalam script + English words/acronyms/brands in English (Latin) script (e.g., "AI", "ISRO", "IPL", "KSRTC", "FIR", "CM", "Apple", "Google", "Subscribe").
- `date_display` example: "20 ഡിസംബർ 2026".
"""
    return """
- Anchor language: Clear, engaging Indian English.
- `*_tts` and `*_display` should both be identical clean spoken English.
- `date_display` example: "20 Dec 2026".
"""


def generate_daily_script(candidates: List[Dict], cfg: Dict):
    api_key = os.environ["GEMINI_API_KEY"]
    client = genai.Client(api_key=api_key)

    min_news = cfg["min_news"]
    max_news = cfg["max_news"]
    schema = _build_schema(min_news, max_news)

    now_ist = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)
    date_long = now_ist.strftime("%d %b %Y")
    date_short = now_ist.strftime("%d %b")

    trimmed = [{k: v for k, v in item.items() if k != "rss_image"} for item in candidates]
    news_blob = json.dumps(trimmed, ensure_ascii=False, indent=2)

    prompt = f"""
You are a senior female news anchor and visual explainer producer creating the "{cfg['brand']}" YouTube edition ({cfg['category'].upper()}).
Today's date (IST): {date_long}.

Editorial Focus:
{cfg['focus_instructions']}

Selection & Diagram Rules:
- Select between {min_news} and {max_news} genuinely distinct, important stories from the candidates below.
- Stick STRICTLY to facts in the candidate JSON—NEVER invent quotes, dates, or numbers!
- For EVERY story, design one crisp `diagram` that genuinely helps explain the news:
  - `stat_callout`: best when the story has 1 striking real number/price/percentage/date.
  - `bar_chart`: ONLY when the article explicitly gives 2–4 comparable real numbers (`numeric_value`).
  - `timeline`: best for unfolding events with 3–4 steps/dates.
  - `comparison`: best for two sides, before vs after, or action vs impact (2 items).
  - `bullet_flow`: default clean 3-point takeaway explainer.
- Provide `highlight_keywords`: 2–4 exact words/short phrases (≥3 chars) that appear verbatim in `narration_display` / `headline` so we highlight them in RED.
- For `short_segments`, pick EXACTLY 3 biggest stories from `segments` with exact 1-based `story_index` (28–36 words each).

Language Rules:
{_language_rules(cfg['lang'])}
- Every `*_display` field MUST match its `*_tts` sentence count & order identically.
- NO emojis, hashtags, bullet symbols, or URLs inside `*_tts` fields.
- `entity_queries` MUST be 2–3 specific proper-noun English phrases that exist on Wikimedia Commons.
- Preserve exact `source_url` from the input JSON.

Title Template Rules (STRICT):
- `long_meta.title` (under 88 chars, NO clickbait):
  `[Top Story 1], [Top Story 2] | {date_long} | {cfg['title_suffix']}`
- `short_meta.title` (under 65 chars):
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
