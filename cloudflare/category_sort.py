"""The 48 media categories and a deterministic matcher for off-list model answers.

Copied into the production backend image by the build (see cloudflare/category_runtime.py).
Stories keep their own separate STORY_CATEGORIES list.
"""
import re

ORIGINAL_CATEGORIES = [
    "Leather & Gear", "Latex & Rubber", "Neoprene & Wetsuit", "BDSM & Bondage",
    "Rope & Shibari", "Impact & Discipline", "Uniforms & Roleplay",
    "Sportswear & Gym", "Wrestling & Grappling", "Underwear & Jockstraps",
    "Chastity & CBT", "Pup Play & Petplay", "Feet, Socks & Boots", "Watersports",
    "Fisting & Stretching", "Muscle & Worship", "Bears & Daddies",
    "Twinks & Otters", "Group & Orgy", "Solo & JO", "Outdoor & Public",
    "Cruising & Gloryhole", "Domination & Submission", "Bareback & Breeding",
]

ADDED_CATEGORIES = [
    "Work Gear & Hi-Vis", "Firefighter & Turnout Gear", "Military & Tactical", "Police & Security",
    "Sports Kits & Jerseys", "Lycra & Spandex", "Suits & Formalwear", "Denim & Western",
    "Rainwear & PVC", "Motorcycle & Biker", "Hoods & Masks", "Medical & Clinical",
    "Toys & Electro", "Sneakers & Trainers", "Swimwear & Speedos", "Hairy & Natural",
    "Tattoos & Piercings", "Locker Room & Showers", "Wet & Messy", "Sensory Play & Blindfolds",
    "Cosplay & Superheroes", "Selfies & Mirror Shots", "Kissing & Intimacy", "Oral & Deepthroat",
]

CATEGORIES = ORIGINAL_CATEGORIES + ADDED_CATEGORIES

# Uniforms & Roleplay is the catch-all for uniform/roleplay posts: an answer that only says
# "uniform" maps here, but a more specific uniform category named in the answer wins.
CATCH_ALL = "Uniforms & Roleplay"

# Common synonyms -> category. Checked as whole phrases inside the normalized answer.
SYNONYMS = {
    "work gear": "Work Gear & Hi-Vis", "work uniform": "Work Gear & Hi-Vis",
    "hi vis": "Work Gear & Hi-Vis", "hivis": "Work Gear & Hi-Vis", "high visibility": "Work Gear & Hi-Vis",
    "workwear": "Work Gear & Hi-Vis", "construction": "Work Gear & Hi-Vis", "safety vest": "Work Gear & Hi-Vis",
    "firefighter": "Firefighter & Turnout Gear", "fireman": "Firefighter & Turnout Gear",
    "turnout": "Firefighter & Turnout Gear",
    "military": "Military & Tactical", "army": "Military & Tactical", "tactical": "Military & Tactical",
    "soldier": "Military & Tactical", "camo": "Military & Tactical",
    "police": "Police & Security", "cop": "Police & Security", "security guard": "Police & Security",
    "jersey": "Sports Kits & Jerseys", "football kit": "Sports Kits & Jerseys",
    "lycra": "Lycra & Spandex", "spandex": "Lycra & Spandex",
    "suit": "Suits & Formalwear", "formalwear": "Suits & Formalwear", "tuxedo": "Suits & Formalwear",
    "denim": "Denim & Western", "jeans": "Denim & Western", "western": "Denim & Western", "cowboy": "Denim & Western",
    "rainwear": "Rainwear & PVC", "raincoat": "Rainwear & PVC", "pvc": "Rainwear & PVC",
    "motorcycle": "Motorcycle & Biker", "biker": "Motorcycle & Biker",
    "hood": "Hoods & Masks", "mask": "Hoods & Masks", "gas mask": "Hoods & Masks",
    "medical": "Medical & Clinical", "clinical": "Medical & Clinical", "doctor": "Medical & Clinical", "nurse": "Medical & Clinical",
    "dildo": "Toys & Electro", "sex toy": "Toys & Electro", "toys": "Toys & Electro", "electro": "Toys & Electro",
    "sneakers": "Sneakers & Trainers", "trainers": "Sneakers & Trainers",
    "swimwear": "Swimwear & Speedos", "speedo": "Swimwear & Speedos", "swim briefs": "Swimwear & Speedos",
    "hairy": "Hairy & Natural", "body hair": "Hairy & Natural",
    "tattoo": "Tattoos & Piercings", "piercing": "Tattoos & Piercings",
    "locker room": "Locker Room & Showers", "shower": "Locker Room & Showers",
    "messy": "Wet & Messy",
    "blindfold": "Sensory Play & Blindfolds", "sensory": "Sensory Play & Blindfolds",
    "cosplay": "Cosplay & Superheroes", "superhero": "Cosplay & Superheroes",
    "selfie": "Selfies & Mirror Shots", "mirror": "Selfies & Mirror Shots",
    "kissing": "Kissing & Intimacy", "kiss": "Kissing & Intimacy",
    "oral": "Oral & Deepthroat", "blowjob": "Oral & Deepthroat", "deepthroat": "Oral & Deepthroat",
    "uniform": CATCH_ALL, "roleplay": CATCH_ALL, "costume": CATCH_ALL,
}

_EMPTY = {"", "null", "none", "n a", "na", "unknown", "unclear", "other"}


def normalize(text):
    text = str(text or "").lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _singular(word):
    if len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _phrase_in(phrase, text):
    """Whole-phrase match; a trailing plural s on either side is ignored (twink/twinks)."""
    words = [_singular(w) for w in phrase.split()]
    if not words:
        return False
    pattern = r"(?:^| )" + r" ".join(re.escape(w) + "s?" for w in words) + r"(?: |$)"
    haystack = " ".join(_singular(w) for w in text.split())
    return re.search(pattern, haystack) is not None


def match_category(answer):
    """Map a model answer to exactly one category from CATEGORIES, or None.

    Order: exact name, full category name inside the answer (longest wins), the answer
    inside exactly one category name, synonym phrases (most specific first, catch-all
    last). Ambiguous answers return None instead of guessing.
    """
    text = normalize(answer)
    if text in _EMPTY:
        return None
    names = {normalize(c): c for c in CATEGORIES}
    if text in names:
        return names[text]
    contained = [c for n, c in names.items() if _phrase_in(n, text)]
    if contained:
        return max(contained, key=lambda c: len(normalize(c)))
    supersets = [c for n, c in names.items() if _phrase_in(text, n)]
    related = [c for n, c in names.items()
               if any(w.startswith(text) for w in n.split())] if " " not in text and len(text) >= 4 else []
    if len(supersets) == 1 and len(set(related) | set(supersets)) == 1:
        return supersets[0]
    # Category-name parts ("jockstraps", "twinks") and synonyms, whole phrases only.
    hits = []
    for phrase, category in list(_PARTS.items()) + list(SYNONYMS.items()):
        if _phrase_in(phrase, text):
            hits.append((category == CATCH_ALL, -len(phrase), category))
    if hits:
        hits.sort()
        specific = {h[2] for h in hits if not h[0]}
        if len(specific) > 1:
            # A garment or material (leather, latex) worn as a hood or mask, or by a biker,
            # is filed under the more specific gear category.
            gear = specific & GEAR_CATEGORIES
            materials = specific & MATERIAL_CATEGORIES
            if len(gear) == 1 and specific == gear | materials:
                return gear.pop()
            # Otherwise two different categories are named: ambiguous, do not guess.
            return None
        pool = sorted(h for h in hits if not specific or not h[0])
        return pool[0][2]
    return None


MATERIAL_CATEGORIES = {"Leather & Gear", "Latex & Rubber", "Neoprene & Wetsuit", "Lycra & Spandex"}
GEAR_CATEGORIES = {"Hoods & Masks", "Motorcycle & Biker"}


def _category_parts():
    parts = {}
    for c in CATEGORIES:
        for part in re.split(r"\s*&\s*|,\s*", c):
            n = normalize(part)
            if n and n != "gear":
                parts.setdefault(n, c)
    return parts


_PARTS = _category_parts()
