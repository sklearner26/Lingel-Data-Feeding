"""Structured Indian address parser keeping property identifier types strictly separate."""

from __future__ import annotations

import re
from typing import Any

from backend.matching.normalizer import normalize_address
from backend.matching.schemas import PropertyIdentifiers, StructuredAddress
from backend.matching.spelling_corrector import correct_address_tokens
from backend.validators.address_validator import INDIAN_CITIES, INDIAN_STATES

_GENERIC_TOKENS: set[str] = {
    "house", "no", "flat", "plot", "tower", "floor", "block", "sector", "phase",
    "pocket", "road", "street", "lane", "avenue", "apartment", "apartments", "society",
    "cooperative", "opposite", "near", "behind", "beside", "building", "extension",
    "enclave", "nagar", "vihar", "colony", "industrial", "institutional", "district",
    "post", "office", "police", "station", "india", "ncr", "new", "old", "unit", "area",
    "estate", "park", "zone", "marg", "layout", "market", "complex",
    "gf", "ff", "sf", "tf", "ugf", "lgf", "ground", "first", "second", "third",
    "fourth", "fifth", "sixth", "basement", "top", "city", "opp", "nr",
}

_FLOOR_WORDS: set[str] = {
    "ground", "first", "second", "third", "fourth", "fifth", "sixth",
    "basement", "top", "gf", "ff", "sf", "tf", "ugf", "lgf",
}

_LANDMARK_MARKERS: set[str] = {"near", "opposite", "behind", "beside"}

_MULTI_WORD_CITIES: tuple[str, ...] = tuple(
    sorted((c.lower() for c in INDIAN_CITIES if " " in c), key=len, reverse=True)
)
_SINGLE_WORD_CITIES: set[str] = {c.lower() for c in INDIAN_CITIES if " " not in c}
_ALL_CITY_WORDS: set[str] = set()
for _c in INDIAN_CITIES:
    _ALL_CITY_WORDS.update(_c.lower().split())

_STATE_NAMES: tuple[str, ...] = tuple(
    sorted({v.lower() for v in INDIAN_STATES.values()}, key=len, reverse=True)
)
_STATE_WORDS: set[str] = set()
for _k, _v in INDIAN_STATES.items():
    for _t in list(_k.lower().split()) + list(_v.lower().split()):
        if _t not in _SINGLE_WORD_CITIES:
            _STATE_WORDS.add(_t)

_PIN_RE = re.compile(r"\b[1-9]\d{5}\b")
_ORDINAL_RE = re.compile(r"^\d{1,2}(?:st|nd|rd|th)$")


def _read_ident(
    tokens: list[str],
    idx: int,
    consumed: set[int],
    pins: set[str],
) -> tuple[str | None, list[int]]:
    """Read property identifier at idx without swallowing generic/city/PIN tokens."""
    if idx >= len(tokens) or idx in consumed:
        return None, []
    tok = tokens[idx]
    if tok in pins or tok in _GENERIC_TOKENS or tok in _SINGLE_WORD_CITIES or tok in _STATE_WORDS:
        return None, []
    if _ORDINAL_RE.match(tok):
        return None, []

    # Prefix letter + number: "a 254" -> "a254"
    if (
        tok.isalpha()
        and len(tok) == 1
        and idx + 1 < len(tokens)
        and (idx + 1) not in consumed
        and tokens[idx + 1] not in pins
        and any(ch.isdigit() for ch in tokens[idx + 1])
        and len(tokens[idx + 1]) <= 5
        and not _ORDINAL_RE.match(tokens[idx + 1])
    ):
        return f"{tok}{tokens[idx + 1]}", [idx, idx + 1]

    # Number + suffix letter: "254 a" -> "254a" (skip if followed by "block")
    if (
        tok.isdigit()
        and len(tok) <= 5
        and idx + 1 < len(tokens)
        and (idx + 1) not in consumed
        and tokens[idx + 1].isalpha()
        and len(tokens[idx + 1]) == 1
        and tokens[idx + 1] not in _GENERIC_TOKENS
        and not (idx + 2 < len(tokens) and tokens[idx + 2] == "block")
    ):
        return f"{tok}{tokens[idx + 1]}", [idx, idx + 1]

    if any(ch.isdigit() for ch in tok) and len(tok) <= 5:
        return tok, [idx]
    return None, []


def _extract_cities_and_states(norm_text: str, tokens: list[str]) -> tuple[list[str], str, list[str]]:
    """Extract full multi-word and single-word city names plus state cleanly."""
    padded = f" {norm_text} "
    found_cities: list[str] = []
    consumed_city_words: set[str] = set()

    for phrase in _MULTI_WORD_CITIES:
        if f" {phrase} " in padded:
            found_cities.append(phrase)
            consumed_city_words.update(phrase.split())

    for tok in tokens:
        if tok in _SINGLE_WORD_CITIES and tok not in consumed_city_words and tok not in found_cities:
            found_cities.append(tok)

    # Deduplicate "delhi" vs "new delhi" (normalize already collapses "new delhi" -> "delhi")
    state = ""
    for st in _STATE_NAMES:
        if f" {st} " in padded:
            state = st
            break

    return found_cities, state, list(consumed_city_words | set(found_cities))


def parse_address(raw_address: Any, *, apply_spelling: bool = True) -> StructuredAddress:
    """Parse raw Indian address into a deterministic, typed StructuredAddress."""
    original = "" if raw_address is None else " ".join(str(raw_address).strip().split())
    norm = normalize_address(original)
    if not norm:
        return StructuredAddress(original_address=original, normalized_address="")

    raw_tokens = norm.split()
    corrections = []
    ambiguous: list[str] = []
    if apply_spelling:
        tokens, corrections, amb_spell = correct_address_tokens(raw_tokens)
        ambiguous.extend(amb_spell)
        norm = " ".join(tokens)
    else:
        tokens = raw_tokens

    pins = _PIN_RE.findall(norm)
    pin_set = set(pins)
    pincode = pins[-1] if pins else ""

    consumed: set[int] = set()
    floors: list[str] = []
    sectors: list[str] = []
    phases: list[str] = []
    blocks: list[str] = []
    roads: list[str] = []
    landmarks: list[str] = []
    house_nums: list[str] = []
    plot_nums: list[str] = []
    flat_nums: list[str] = []
    bldg_nums: list[str] = []

    # 1. Floors
    for i, tok in enumerate(tokens):
        if i in consumed:
            continue
        if tok in {"gf", "ff", "sf", "tf", "ugf", "lgf"}:
            floors.append(tok)
            consumed.add(i)
        elif tok == "floor":
            consumed.add(i)
            if i > 0 and (i - 1) not in consumed and (
                tokens[i - 1] in _FLOOR_WORDS or _ORDINAL_RE.match(tokens[i - 1]) or tokens[i - 1].isdigit()
            ):
                floors.append(tokens[i - 1])
                consumed.add(i - 1)
            elif i + 1 < len(tokens) and (i + 1) not in consumed and (
                tokens[i + 1] in _FLOOR_WORDS or _ORDINAL_RE.match(tokens[i + 1]) or tokens[i + 1].isdigit()
            ):
                floors.append(tokens[i + 1])
                consumed.add(i + 1)

    # 2. Sectors & Phases
    for i in range(len(tokens) - 1):
        if i in consumed or (i + 1) in consumed:
            continue
        if tokens[i] == "sector" and re.fullmatch(r"[a-z0-9]{1,5}", tokens[i + 1]) and tokens[i + 1] not in pin_set:
            sectors.append(f"sector:{tokens[i + 1]}")
            consumed.update({i, i + 1})
        elif tokens[i] == "phase" and re.fullmatch(r"[a-z0-9]{1,5}", tokens[i + 1]) and tokens[i + 1] not in pin_set:
            phases.append(f"phase:{tokens[i + 1]}")
            consumed.update({i, i + 1})

    # 2b. Compact shorthand phase after multi-phase locality (e.g. "F-88, Okhla-1, New Delhi" -> phase:1)
    _MULTI_PHASE_LOCALITIES = {"okhla", "rohini", "dwarka", "mayur", "ashok", "vivek", "badli", "sheikh", "sainik"}
    for i in range(len(tokens) - 1):
        if i in consumed or (i + 1) in consumed:
            continue
        if (
            tokens[i] in _MULTI_PHASE_LOCALITIES
            and re.fullmatch(r"[1-9]\d?", tokens[i + 1])
            and tokens[i + 1] not in pin_set
            and not phases
        ):
            phases.append(f"phase:{tokens[i + 1]}")
            consumed.add(i + 1)

    # 3. Blocks & Pockets
    for i in range(len(tokens) - 1):
        if i in consumed or (i + 1) in consumed:
            continue
        if tokens[i] in {"block", "pocket"} and re.fullmatch(r"[a-z0-9]{1,3}", tokens[i + 1]) and tokens[i + 1] not in pin_set:
            blocks.append(tokens[i + 1])
            consumed.update({i, i + 1})
        elif tokens[i + 1] == "block" and re.fullmatch(r"[a-z]{1,2}", tokens[i]):
            blocks.append(tokens[i])
            consumed.update({i, i + 1})

    # 4. Buildings / Towers
    for i in range(len(tokens) - 1):
        if i in consumed or (i + 1) in consumed:
            continue
        if tokens[i] in {"tower", "building"} and re.fullmatch(r"[a-z0-9]{1,4}", tokens[i + 1]) and tokens[i + 1] not in pin_set:
            bldg_nums.append(f"{tokens[i]}:{tokens[i + 1]}")
            consumed.update({i, i + 1})

    # 5. Roads / Streets / Lanes
    for i, tok in enumerate(tokens):
        if i in consumed:
            continue
        if tok in {"road", "street", "lane", "avenue"}:
            has_no = i + 1 < len(tokens) and tokens[i + 1] == "no"
            num_idx = i + 2 if has_no else i + 1
            if (
                num_idx < len(tokens)
                and num_idx not in consumed
                and re.fullmatch(r"\d+[a-z]?", tokens[num_idx])
                and tokens[num_idx] not in pin_set
            ):
                roads.append(f"{tok}:{tokens[num_idx]}")
                consumed.update(range(i, num_idx + 1))
            elif i > 0 and (i - 1) not in consumed and re.fullmatch(r"\d+m?", tokens[i - 1]):
                roads.append(f"{tok}:{tokens[i - 1]}")
                consumed.update({i - 1, i})
        elif tok in {"nh", "sh"} and i + 1 < len(tokens) and (i + 1) not in consumed and re.fullmatch(r"\d+[a-z]?", tokens[i + 1]):
            roads.append(f"{tok}:{tokens[i + 1]}")
            consumed.update({i, i + 1})

    # 6. Landmarks ("near metro station", "opposite bank")
    for i, tok in enumerate(tokens):
        if tok in _LANDMARK_MARKERS and i + 1 < len(tokens):
            lm_parts: list[str] = []
            j = i + 1
            while j < len(tokens) and j < i + 4 and tokens[j] not in pin_set and tokens[j] not in _SINGLE_WORD_CITIES and tokens[j] not in _STATE_WORDS:
                if tokens[j] in {"sector", "phase", "block", "plot", "house", "flat"}:
                    break
                lm_parts.append(tokens[j])
                j += 1
            if lm_parts:
                landmarks.append(" ".join(lm_parts))

    # 7. Typed Property Identifiers (kept strictly separate!)
    i = 0
    while i < len(tokens):
        if i in consumed:
            i += 1
            continue
        tok = tokens[i]
        if tok in pin_set:
            i += 1
            continue
        if tok == "plot":
            step = 2 if (i + 1 < len(tokens) and tokens[i + 1] == "no") else 1
            ident, idxs = _read_ident(tokens, i + step, consumed, pin_set)
            if ident:
                plot_nums.append(ident)
                consumed.update(range(i, i + step))
                consumed.update(idxs)
                i = max(idxs) + 1
                continue
        elif tok in {"flat", "unit", "apartment"}:
            step = 2 if (i + 1 < len(tokens) and tokens[i + 1] == "no") else 1
            ident, idxs = _read_ident(tokens, i + step, consumed, pin_set)
            if ident:
                flat_nums.append(ident)
                consumed.update(range(i, i + step))
                consumed.update(idxs)
                i = max(idxs) + 1
                continue
        elif tok == "house":
            step = 2 if (i + 1 < len(tokens) and tokens[i + 1] == "no") else 1
            ident, idxs = _read_ident(tokens, i + step, consumed, pin_set)
            if ident:
                house_nums.append(ident)
                consumed.update(range(i, i + step))
                consumed.update(idxs)
                i = max(idxs) + 1
                continue
        elif tok in {"tower", "building"}:
            pass

        ident, idxs = _read_ident(tokens, i, consumed, pin_set)
        if ident:
            house_nums.append(ident)
            consumed.update(idxs)
            i = max(idxs) + 1
            continue
        i += 1

    # Detect 5-digit PIN typos (avoid treating them as house numbers)
    cleaned_house: list[str] = []
    for h in house_nums:
        if h.isdigit() and len(h) == 5:
            ambiguous.append(f"Possible truncated PIN code: '{h}'")
        else:
            cleaned_house.append(h)
    house_nums = cleaned_house

    cities, state, city_word_list = _extract_cities_and_states(norm, tokens)
    city_word_set = set(city_word_list)
    primary_city = cities[-1] if cities else ""

    locality: list[str] = []
    seen_loc: set[str] = set()
    landmark_words = set(" ".join(landmarks).split())
    for tok in tokens:
        if (
            tok not in seen_loc
            and tok not in _GENERIC_TOKENS
            and tok not in city_word_set
            and tok not in _STATE_WORDS
            and tok not in pin_set
            and tok not in landmark_words
            and not any(ch.isdigit() for ch in tok)
            and len(tok) > 1
        ):
            seen_loc.add(tok)
            locality.append(tok)

    prop_ids = PropertyIdentifiers(
        house_number=sorted(set(house_nums)),
        plot_number=sorted(set(plot_nums)),
        flat_number=sorted(set(flat_nums)),
        building_number=sorted(set(bldg_nums)),
    )

    if len(prop_ids.house_number) > 1:
        ambiguous.append(f"Multiple house/property tokens: {', '.join(prop_ids.house_number)}")

    # Compute extraction completeness confidence (0.0 – 1.0)
    score = 0.0
    if prop_ids.has_any():
        score += 0.35
    if sectors or phases or blocks:
        score += 0.20
    if locality:
        score += 0.15
    if primary_city:
        score += 0.20
    if pincode:
        score += 0.10

    return StructuredAddress(
        original_address=original,
        normalized_address=norm,
        property_identifiers=prop_ids,
        floors=sorted(set(floors)),
        block=sorted(set(blocks)),
        sector=sorted(set(sectors)),
        phase=sorted(set(phases)),
        road=sorted(set(roads)),
        locality=locality,
        landmark=landmarks,
        city=primary_city,
        cities=cities,
        district="",
        state=state,
        pincode=pincode,
        country="India",
        correction_applied=corrections,
        ambiguous_components=ambiguous,
        extraction_confidence=round(min(1.0, score), 2),
    )
