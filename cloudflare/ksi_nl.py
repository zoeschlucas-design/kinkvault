"""Natural-language KSI queries: "red leather outfits from last month" -> filters + search text.

Pure and deterministic. No model call, so it adds no cost and cannot leak the query. The
remaining words go to the existing hybrid retrieval (vector, keyword, concepts). Dates are
UTC ISO strings, the format media created_at uses.
"""
import re
from datetime import datetime, timedelta, timezone

_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december"]
_MONTH_RE = "|".join(_MONTHS + [m[:3] for m in _MONTHS if m != "may"] + ["sept"])
_UNIT_DAYS = {"day": 1, "days": 1, "week": 7, "weeks": 7, "month": 30, "months": 30, "year": 365, "years": 365}
_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10, "a": 1, "couple": 2, "few": 3}

_TYPES = [
    (re.compile(r"\b(videos?|clips?|movies?|vids?)\b"), "video"),
    (re.compile(r"\b(photos?|pictures?|pics?|images?|stills?)\b"), "image"),
]
_SORTS = [
    (re.compile(r"\b(newest|latest|most recent|new)\b"), "newest"),
    (re.compile(r"\b(most popular|popular|trending|most liked)\b"), "popular"),
]
_LEAD = re.compile(r"^\s*(show me|find me|find|search for|search|looking for|i want|give me|get me|any)\b\s*")
_JOIN = re.compile(r"\b(uploaded|posted|added|from|in|during|since|of|over|within)\s*$")


def _iso(dt):
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _now(now):
    if isinstance(now, datetime):
        return now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    if isinstance(now, str) and now:
        try:
            dt = datetime.fromisoformat(now.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _month_start(dt):
    return dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _add_months(dt, n):
    y, m = divmod(dt.month - 1 + n, 12)
    return dt.replace(year=dt.year + y, month=m + 1)


def _time_window(text, now):
    """Return (since, until, label, span) for the first time phrase, or None."""
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    m = re.search(r"\b(?:in the |over the |within the |from the )?(?:last|past)\s+(\d+|" + "|".join(_NUM) + r")\s+(days?|weeks?|months?|years?)\b", text)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else _NUM[m.group(1)]
        n = max(1, min(n, 3650))
        return now - timedelta(days=n * _UNIT_DAYS[m.group(2)]), None, f"last {n} {m.group(2)}", m.span()
    table = [
        (r"\btoday\b", lambda: (day0, None, "today")),
        (r"\byesterday\b", lambda: (day0 - timedelta(days=1), day0, "yesterday")),
        (r"\bthis week\b", lambda: (day0 - timedelta(days=day0.weekday()), None, "this week")),
        (r"\b(?:last|past) week\b", lambda: (day0 - timedelta(days=day0.weekday() + 7), day0 - timedelta(days=day0.weekday()), "last week")),
        (r"\bthis month\b", lambda: (_month_start(now), None, "this month")),
        (r"\b(?:last|past) month\b", lambda: (_add_months(_month_start(now), -1), _month_start(now), "last month")),
        (r"\bthis year\b", lambda: (now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0), None, "this year")),
        (r"\b(?:last|past) year\b", lambda: (now.replace(year=now.year - 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0),
                                             now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0), "last year")),
        (r"\b(?:recent|recently|lately)\b", lambda: (now - timedelta(days=30), None, "last 30 days")),
    ]
    for pattern, make in table:
        m = re.search(pattern, text)
        if m:
            since, until, label = make()
            return since, until, label, m.span()
    m = re.search(r"\b(?:in |from |during )?(" + _MONTH_RE + r")\.?(?:\s+(20\d\d))?\b", text)
    if m and not (m.group(1) in ("mar",) and not m.group(2)):
        name = m.group(1)
        idx = next(i for i, full in enumerate(_MONTHS) if full.startswith(name[:3]))
        year = int(m.group(2)) if m.group(2) else (now.year if idx + 1 <= now.month else now.year - 1)
        start = datetime(year, idx + 1, 1, tzinfo=timezone.utc)
        return start, _add_months(start, 1), f"{_MONTHS[idx].title()} {year}", m.span()
    m = re.search(r"\b(?:in |from |during )?(20\d\d)\b", text)
    if m:
        year = int(m.group(1))
        return datetime(year, 1, 1, tzinfo=timezone.utc), datetime(year + 1, 1, 1, tzinfo=timezone.utc), str(year), m.span()
    return None


def _cut(text, span):
    left, right = text[:span[0]], text[span[1]:]
    left = _JOIN.sub("", left.rstrip()).rstrip()
    return (left + " " + right.lstrip()).strip()


def parse(query, now=None):
    """-> {"query": text for retrieval, "filters": {...} or {}, "chips": [short labels]}.

    Filters: since/until (ISO, until exclusive), media_type ("image" | "video"), sort
    ("newest" | "popular"). Words that are not filters stay in the query untouched.
    """
    raw = re.sub(r"\s+", " ", str(query or "")).strip()[:300]
    text = raw.lower()
    filters, chips = {}, []
    when = _time_window(text, _now(now))
    if when:
        since, until, label, span = when
        filters["since"] = _iso(since)
        if until:
            filters["until"] = _iso(until)
        chips.append(label)
        text = _cut(text, span)
    for pattern, kind in _TYPES:
        m = pattern.search(text)
        if m:
            filters["media_type"] = kind
            chips.append("videos" if kind == "video" else "photos")
            text = _cut(text, m.span())
            break
    for pattern, kind in _SORTS:
        m = pattern.search(text)
        if m:
            filters["sort"] = kind
            chips.append(kind)
            text = _cut(text, m.span())
            break
    text = _LEAD.sub("", text)
    text = re.sub(r"^(?:of|from|with|in|the|some)\s+", "", text)
    text = _JOIN.sub("", text).strip(" ,.-")
    if text in ("posts", "stuff", "things", "media", "everything", "anything", "all"):
        text = ""
    if not filters:
        return {"query": raw, "filters": {}, "chips": []}
    return {"query": text, "filters": filters, "chips": chips}
