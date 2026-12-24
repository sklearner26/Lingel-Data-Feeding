"""Confidence-tiered spelling correction for Indian address vocabulary.

Uses RapidFuzz (primary) + Jellyfish phonetic codes (supporting signal only).
Never modifies property numbers, plot numbers, flat numbers, PIN codes, or digits.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Iterable

from rapidfuzz import fuzz, process

try:
    import jellyfish
except ImportError:  # pragma: no cover - optional safe fallback
    jellyfish = None  # type: ignore[assignment]

from backend.matching.normalizer import ADDRESS_ABBREVIATIONS, LOCATION_ALIASES
from backend.matching.schemas import SpellingCorrection
from backend.validators.address_validator import INDIAN_CITIES, INDIAN_STATES

# Curated Indian address vocabulary (cities, states, canonical terms, frequent localities)
_BASE_VOCAB: set[str] = {
    "sector", "phase", "block", "pocket", "road", "street", "lane", "avenue",
    "apartment", "apartments", "society", "cooperative", "opposite", "near",
    "behind", "beside", "building", "tower", "floor", "house", "plot", "flat",
    "extension", "enclave", "nagar", "vihar", "colony", "industrial", "institutional",
    "district", "garden", "gardens", "greens", "heights", "residency", "residence",
    "villa", "villas", "estate", "complex", "market", "plaza", "centre", "center",
    "south", "north", "east", "west", "greater", "new", "old", "city", "town",
    "bagh", "kunj", "marg", "puram", "lok", "park", "view", "court", "place",
    "okhla", "janakpuri", "pitampura", "rohini", "dwarka", "saket", "vasant",
    "nizamuddin", "maharani", "punjabi", "patparganj", "mayur", "mayfield",
    "sushant", "omaxe", "eldeco", "dlf", "sapphire", "diamond", "swasthya",
    "alaknanda", "malviya", "kapashera", "modinagar", "sanganer", "patia",
    "ulsoor", "chandmari", "ballygunge", "tollygunge", "kalinga", "rasulgarh",
    "manimajra", "najafgarh", "faridabad", "gurugram", "noida", "ghaziabad",
    "chandigarh", "panchkula", "mohali", "sonipat", "panipat", "rohtak",
    "rewari", "bhiwadi", "jaipur", "jodhpur", "indore", "lucknow", "kanpur",
    "agra", "meerut", "moradabad", "bareilly", "ludhiana", "amritsar", "surat",
    "bhubaneswar", "kolkata", "mumbai", "pune", "bengaluru", "hyderabad",
    "chennai", "guwahati", "raipur", "delhi", "haryana", "punjab", "rajasthan",
    "uttar", "pradesh", "uttarakhand", "maharashtra", "gujarat", "odisha",
    "karnataka", "telangana", "kerala", "assam", "bihar", "jharkhand",
    "madhya", "chhattisgarh", "bengal", "himachal", "kashmir",
}

for _city in INDIAN_CITIES:
    for _tok in _city.lower().split():
        if _tok.isalpha() and len(_tok) >= 4:
            _BASE_VOCAB.add(_tok)

for _st_v in INDIAN_STATES.values():
    for _tok in _st_v.lower().split():
        if _tok.isalpha() and len(_tok) >= 4:
            _BASE_VOCAB.add(_tok)

for _val in list(ADDRESS_ABBREVIATIONS.values()) + list(LOCATION_ALIASES.values()):
    for _tok in _val.lower().split():
        if _tok.isalpha() and len(_tok) >= 4:
            _BASE_VOCAB.add(_tok)

CANONICAL_VOCAB: tuple[str, ...] = tuple(sorted(_BASE_VOCAB))
_CANONICAL_SET: set[str] = set(CANONICAL_VOCAB)

_PROTECTED_RE = re.compile(r"^[a-z]?\d+[a-z]?$")

# Landmark / brand / institutional tokens that must NEVER be fuzzy-corrected to city names
_PROTECTED_LANDMARKS: set[str] = {
    "kotak", "hdfc", "icici", "axis", "sbi", "pnb", "canara", "bob", "hsbc",
    "apollo", "max", "fortis", "medanta", "aiims", "amity", "dps", "metro",
    "reliance", "tata", "bajaj", "maruti", "hyundai", "honda", "toyota",
    "kia", "bmw", "audi", "mercedes", "volvo", "shell", "hpcl", "bpcl",
    "dmart", "bigbazaar", "pvr", "inox", "mall", "hospital", "school",
    "college", "university", "mandir", "temple", "masjid", "church", "gurudwara",
    "bank", "branch", "showroom", "factory", "depot", "warehouse", "gate",
}

_SHORT_CITY_TOKENS: set[str] = {
    _tok for _city in INDIAN_CITIES for _tok in _city.lower().split() if _tok.isalpha() and len(_tok) <= 5
}


@lru_cache(maxsize=8192)
def phonetic_code(token: str) -> str:
    """Return Jellyfish Metaphone code for Indian transliteration support."""
    if not token or not token.isalpha() or len(token) < 4 or jellyfish is None:
        return ""
    try:
        return jellyfish.metaphone(token)
    except Exception:
        return ""


_PHONETIC_INDEX: dict[str, list[str]] = {}
for _w in CANONICAL_VOCAB:
    _code = phonetic_code(_w)
    if _code:
        _PHONETIC_INDEX.setdefault(_code, []).append(_w)


def is_phonetic_match(tok_a: str, tok_b: str) -> bool:
    """Supporting phonetic similarity check (e.g. vasant/basant, laxmi/lakshmi)."""
    if not tok_a or not tok_b or tok_a == tok_b:
        return False
    if len(tok_a) < 4 or len(tok_b) < 4:
        return False
    if not (tok_a.isalpha() and tok_b.isalpha()):
        return False
    # Common Indian transliteration equivalence: v <-> b initial, w <-> v
    norm_a = tok_a.replace("w", "v")
    norm_b = tok_b.replace("w", "v")
    if norm_a[0] in {"v", "b"} and norm_b[0] in {"v", "b"} and norm_a[1:] == norm_b[1:]:
        return True
    code_a = phonetic_code(norm_a)
    code_b = phonetic_code(norm_b)
    if code_a and code_a == code_b and fuzz.ratio(tok_a, tok_b) >= 74.0:
        return True
    return False


@lru_cache(maxsize=8192)
def _suggest_vocab_token(
    token: str,
    high_conf: float = 91.0,
    medium_conf: float = 82.0,
) -> SpellingCorrection | None:
    """Suggest a canonical vocabulary correction for a single non-numeric token."""
    if len(token) < 5 or not token.isalpha():
        return None
    if token in _CANONICAL_SET or token in _PROTECTED_LANDMARKS or _PROTECTED_RE.match(token):
        return None

    # Primary: RapidFuzz ratio against controlled Indian address vocabulary
    best = process.extractOne(token, CANONICAL_VOCAB, scorer=fuzz.ratio, score_cutoff=medium_conf)
    if best is not None:
        cand, score, _ = best
        # Never fuzzy-map a non-city token onto a short city name (e.g. 'kotak' -> 'kota')
        if cand in _SHORT_CITY_TOKENS and len(token) <= 6 and score < 94.0:
            return None
        if cand != token:
            conf = "high" if score >= high_conf else "medium"
            return SpellingCorrection(
                original=token,
                corrected=cand,
                confidence=conf,
                score=float(score),
                method="fuzzy",
            )

    # Supporting: Jellyfish phonetic match (never auto-applied at high confidence)
    code = phonetic_code(token)
    if code and code in _PHONETIC_INDEX:
        phon_cands = _PHONETIC_INDEX[code]
        best_phon = process.extractOne(token, phon_cands, scorer=fuzz.ratio, score_cutoff=75.0)
        if best_phon is not None:
            cand, score, _ = best_phon
            if cand != token:
                return SpellingCorrection(
                    original=token,
                    corrected=cand,
                    confidence="medium",
                    score=float(score),
                    method="phonetic",
                )
    return None


def correct_address_tokens(
    tokens: Iterable[str],
    *,
    high_conf: float = 91.0,
    medium_conf: float = 82.0,
) -> tuple[list[str], list[SpellingCorrection], list[str]]:
    """Apply confidence-tiered spelling correction to address tokens.

    - high confidence: automatically normalized
    - medium confidence: retains original token, records alternative for review
    - low confidence: untouched

    Returns (output_tokens, corrections_applied, ambiguous_notes).
    """
    out: list[str] = []
    corrections: list[SpellingCorrection] = []
    ambiguous: list[str] = []

    for tok in tokens:
        if any(ch.isdigit() for ch in tok):
            out.append(tok)
            continue
        sug = _suggest_vocab_token(tok, high_conf=high_conf, medium_conf=medium_conf)
        if sug is None:
            out.append(tok)
        elif sug.confidence == "high":
            out.append(sug.corrected)
            corrections.append(sug)
        else:
            # Medium confidence: preserve original spelling and retain alternative
            out.append(tok)
            corrections.append(sug)
            ambiguous.append(f"Possible spelling: '{sug.original}' -> '{sug.corrected}' ({sug.method}, {sug.score:.0f}%)")

    return out, corrections, ambiguous
