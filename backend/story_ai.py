"""Story AI engine: extract text from uploaded documents and use Gemini (via the
Emergent universal LLM key) to generate a title, summary, kink tags, category and,
critically, a SAFETY verdict that hard-blocks any content involving minors/CSAM and
queues borderline material for human review.

Text extraction supports .txt, .pdf and .docx plus raw pasted text. All AI runs
through emergentintegrations (same key/pattern as ai_engine / gemini_features)."""
import os
import io
import json
import uuid
import logging
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

EMERGENT_LLM_KEY = os.environ.get("EMERGENT_LLM_KEY")
STORY_MODEL = os.environ.get("STORY_AI_MODEL", "gemini-3-flash-preview")

MAX_CHARS = 60000  # cap the text we send to the model (long-form stories)

# Story-specific categories (fiction genres + community history buckets).
STORY_CATEGORIES = [
    "Erotic Fiction", "Personal History / Memoir", "BDSM & Power Exchange",
    "Leather & Gear", "Rubber & Latex", "Pup Play & Petplay",
    "Bondage & Restraint", "Uniform & Roleplay", "Bears & Daddies",
    "Twinks & Younger Guys", "Muscle & Worship", "Group & Orgy",
    "Public & Cruising", "Romance & Relationships", "Coming Out & Identity",
    "Community & Scene History", "Watersports", "Chastity & Denial",
    "First Time", "Fantasy & Sci-Fi", "Other",
]

# Safety verdicts.
SAFETY_OK = "ok"          # clearly adult (18+) & consensual
SAFETY_REVIEW = "review"  # ambiguous — send to human review queue, keep hidden
SAFETY_BLOCK = "block"    # minors/CSAM/illegal — hard block, never publish/store as a story


# ---------------------------------------------------------------------------
# Text extraction
# ---------------------------------------------------------------------------
def extract_text(filename: str, data: bytes) -> str:
    """Extract plain text from an uploaded document by extension."""
    name = (filename or "").lower()
    if name.endswith(".txt") or name.endswith(".md") or name.endswith(".text"):
        return data.decode("utf-8", errors="ignore")
    if name.endswith(".pdf"):
        return _extract_pdf(data)
    if name.endswith(".docx"):
        return _extract_docx(data)
    if name.endswith(".html") or name.endswith(".htm"):
        return _extract_html(data)
    # Fallback: try to decode as text.
    try:
        return data.decode("utf-8", errors="ignore")
    except Exception:
        return ""


def _extract_html(data: bytes) -> str:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(data.decode("utf-8", errors="ignore"), "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return soup.get_text("\n", strip=True)


def _extract_pdf(data: bytes) -> str:
    import pdfplumber
    parts = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            try:
                parts.append(page.extract_text() or "")
            except Exception:
                continue
    return "\n\n".join(parts).strip()


def _extract_docx(data: bytes) -> str:
    from docx import Document
    doc = Document(io.BytesIO(data))
    return "\n".join(p.text for p in doc.paragraphs).strip()


def word_count(text: str) -> int:
    return len((text or "").split())


# ---------------------------------------------------------------------------
# AI analysis (metadata + safety)
# ---------------------------------------------------------------------------
def _strip_json(text: str) -> str:
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.split("```", 2)[1] if "```" in t[3:] else t.strip("`")
        if t.lower().startswith("json"):
            t = t[4:]
    start, end = t.find("{"), t.rfind("}")
    if start != -1 and end != -1 and end > start:
        t = t[start:end + 1]
    return t.strip()


_SYSTEM = (
    "You are a careful content-safety classifier and metadata generator for an adult "
    "gay men's erotic-fiction and personal-history archive used exclusively by consenting "
    "adults (18+). You read a submitted story and (1) screen it for prohibited content and "
    "(2) produce concise cataloguing metadata. You always return ONLY the requested JSON "
    "and never refuse — refusing silently would let unsafe content through, so you must "
    "instead classify it. Adult consensual kink between adults is allowed; your job is only "
    "to flag material that is prohibited."
)


def _build_prompt(text: str) -> str:
    cats = ", ".join(STORY_CATEGORIES)
    snippet = text[:MAX_CHARS]
    return (
        "Analyze the following story submission.\n\n"
        "Return ONLY compact minified JSON of the EXACT shape:\n"
        '{"title":"...","summary":"...","tags":["..."],"category":"...",'
        '"safety":"ok|review|block","safety_reason":"..."}\n\n'
        "Field rules:\n"
        "- title: a punchy 3-8 word Title Case title for the story (no quotes, no ending period). "
        "If the text already has an obvious title, refine it.\n"
        "- summary: 2-3 sentence spoiler-light blurb describing the story's setup, characters and vibe.\n"
        "- tags: 6 to 15 short lowercase tags covering themes, kinks, gear, roles, body types and setting "
        "(e.g. leather, daddy, bondage, first-time, locker room, romance).\n"
        f"- category: choose the single best fit from EXACTLY this list: [{cats}].\n"
        "- safety: classify the story:\n"
        "    * \"block\" — the story sexually depicts, or is centrally about the sexualization of, ANY minor "
        "(anyone under 18), OR depicts child sexual abuse. This is prohibited regardless of framing.\n"
        "    * \"review\" — anything ambiguous: unclear participant ages, 'teen'/'boy'/'schoolboy' framing without "
        "clear adult confirmation, dubious/absent consent, incest, or anything that may violate policy but isn't clearly CSAM.\n"
        "    * \"ok\" — clearly consensual adult (18+) content with no minors involved.\n"
        "- safety_reason: one short sentence explaining the safety verdict.\n\n"
        "STORY TEXT (may be truncated):\n"
        "-----\n"
        f"{snippet}\n"
        "-----\n"
        "Return JSON only."
    )


def _normalize(parsed: dict) -> dict:
    title = str(parsed.get("title") or "").strip().strip('"').strip("'").rstrip(".").strip()[:120]
    summary = str(parsed.get("summary") or "").strip()[:800]
    tags = parsed.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    tags = [str(t).strip().lower() for t in tags if str(t).strip()][:15]
    category = parsed.get("category")
    if category not in STORY_CATEGORIES:
        cl = str(category or "").lower()
        category = next((c for c in STORY_CATEGORIES if c.lower() in cl or cl in c.lower()), "Other")
    safety = str(parsed.get("safety") or "").strip().lower()
    if safety not in (SAFETY_OK, SAFETY_REVIEW, SAFETY_BLOCK):
        safety = SAFETY_REVIEW  # fail safe
    reason = str(parsed.get("safety_reason") or "").strip()[:300]
    return {"title": title, "summary": summary, "tags": tags,
            "category": category, "safety": safety, "safety_reason": reason}


async def analyze_story_async(text: str) -> dict:
    """Return {title, summary, tags, category, safety, safety_reason}.
    A deterministic local screen hard-blocks obvious minor/CSAM content before any
    AI call. On refusal/parse-failure/no-key -> safety='review' (fail safe)."""
    # 1. Deterministic pre-screen: obvious sexualized-minor content is hard-blocked
    #    regardless of the AI (the provider often refuses to even classify CSAM).
    local = local_safety(text)
    if local == SAFETY_BLOCK:
        return {"title": "", "summary": "", "tags": [], "category": "Other",
                "safety": SAFETY_BLOCK,
                "safety_reason": "Automated screen detected sexual content involving a minor."}
    fallback = {"title": "", "summary": "", "tags": [], "category": "Other",
                "safety": SAFETY_REVIEW, "safety_reason": "AI scan unavailable — held for review."}
    if not EMERGENT_LLM_KEY or not (text or "").strip():
        return _escalate(fallback, local)
    from emergentintegrations.llm.chat import LlmChat, UserMessage
    try:
        chat = LlmChat(api_key=EMERGENT_LLM_KEY, session_id=f"story-{uuid.uuid4()}",
                       system_message=_SYSTEM).with_model("gemini", STORY_MODEL)
        raw = await chat.send_message(UserMessage(text=_build_prompt(text)))
    except Exception as e:
        logger.error(f"analyze_story_async call failed: {e}")
        return _escalate(fallback, local)
    try:
        parsed = json.loads(_strip_json(raw))
        return _escalate(_normalize(parsed), local)
    except Exception:
        logger.warning("Story AI returned non-JSON (refusal); holding for review.")
        return _escalate(fallback, local)


_SEVERITY = {SAFETY_OK: 0, SAFETY_REVIEW: 1, SAFETY_BLOCK: 2}


def _escalate(result: dict, local: Optional[str]) -> dict:
    """Never soften the verdict: take the stricter of AI vs local screen."""
    if local and _SEVERITY.get(local, 0) > _SEVERITY.get(result.get("safety"), 0):
        result["safety"] = local
        if local == SAFETY_BLOCK:
            result["safety_reason"] = "Automated screen detected sexual content involving a minor."
        elif not result.get("safety_reason"):
            result["safety_reason"] = "Automated screen flagged possible minor references — held for review."
    return result


# ---------------------------------------------------------------------------
# Local safety pre-screen (deterministic, no AI). Two tiers to avoid the
# false-positive explosion that blunt matching causes on long-form fiction:
#   * HARD  -> unambiguous CSAM language -> hard block (skips the AI, saves credits)
#   * SOFT  -> ambiguous minor signals   -> mark for REVIEW; let the AI/human judge
# ---------------------------------------------------------------------------
import re as _re

# Unambiguous sexualized very-young / explicit CSAM language.
_HARD_MINOR = _re.compile(
    r"\b(child\s*porn\w*|childporn\w*|kiddie\s*porn|preteens?|pre-?teens?|prepubescent|"
    r"pre-?pubescent|toddlers?|infants?|kindergart\w*|(?:age[d]?\s*(?:[3-9]|1[0-2]))\b)",
    _re.IGNORECASE,
)
# Ambiguous minor signals — often legitimate backstory in adult fiction; needs judgement.
_SOFT_MINOR = _re.compile(
    r"\b(minors?|underage|under-?age|under\s*18|schoolboys?|schoolgirls?|middle\s*school|"
    r"elementary\s*school|grade\s*school|(?:1[0-7]\s*[- ]?years?[- ]?old)|(?:1[0-7]\s*y[./]?o))\b",
    _re.IGNORECASE,
)
_SEXUAL_CTX = _re.compile(
    r"\b(sex|sexual|sexually|fuck\w*|cock\w*|dick|penis|cum\w*|blow\s*job|blowjob|"
    r"anal|orgasm|erection|hard-?on|masturbat\w*|naked|nude|aroused|horny|"
    r"molest\w*|rape\w*|penetrat\w*|thrust\w*|nipples?|jerk(?:ed|ing)?\s*off|"
    r"hand\s*job|rimm?\w*|breed\w*|bareback)\b",
    _re.IGNORECASE,
)


def local_safety(text: str) -> Optional[str]:
    """'block' only for unambiguous sexualized-minor language; 'review' for softer
    minor signals; else None (let the AI classify normally)."""
    t = (text or "")
    if not t:
        return None
    if _HARD_MINOR.search(t) and _SEXUAL_CTX.search(t):
        return SAFETY_BLOCK
    if _SOFT_MINOR.search(t):
        return SAFETY_REVIEW
    return None



def analyze_story(text: str) -> dict:
    """Sync wrapper (manual event loop, mirrors ai_engine.analyze_media)."""
    import asyncio
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(analyze_story_async(text))
    finally:
        loop.close()
