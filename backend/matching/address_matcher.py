"""Priority 2: Address normalization, component extraction, and similarity matching."""

from __future__ import annotations
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from rapidfuzz import fuzz

from backend.config import (
    ADDRESS_POSSIBLE_THRESHOLD,
    ADDRESS_STRONG_THRESHOLD,
    ADDRESS_WEAK_THRESHOLD,
)
from backend.matching.normalizer import normalize_address
from backend.validators.address_validator import INDIAN_CITIES, INDIAN_STATES

logger = logging.getLogger("smart_quotation.address_matcher")

# Minimum similarity (before conflict penalties) for showing a conflicting record.
ADDRESS_RELATED_THRESHOLD = 55.0

GENERIC_ADDRESS_TOKENS: set[str] = {
    "house", "no", "flat", "plot", "tower", "floor", "block", "sector", "phase",
    "pocket", "road", "street", "lane", "avenue", "apartment", "apartments", "society",
    "cooperative", "opposite", "near", "behind", "beside", "building", "extension",
<<<<<<< HEAD
    "enclave", "nagar", "vihar", "colony", "industrial", "institutional", "district",
    "post", "office", "police", "station", "india", "ncr", "new", "old", "unit", "area",
    "estate", "park", "zone", "marg", "enclave", "layout", "market", "complex",
=======
    "enclave", "nagar", "vihar", "colony", "industrial", "institutional", "area", "district",
    "post", "office", "police", "station", "india", "ncr", "new", "old", "unit",
>>>>>>> 98f2744f478f3d89bf4122678b82024e6d96f91e
    "gf", "ff", "sf", "tf", "ugf", "lgf", "ground", "first", "second", "third",
    "fourth", "fifth", "basement", "top", "city",
}

CITY_TOKENS: set[str] = set()
for _c in INDIAN_CITIES:
    CITY_TOKENS.update(_c.split())

STATE_TOKENS: set[str] = set()
for _s_k, _s_v in INDIAN_STATES.items():
    for _tok in list(_s_k.split()) + list(_s_v.lower().split()):
        if _tok not in CITY_TOKENS:
            STATE_TOKENS.add(_tok)

CITY_AND_STATE_TOKENS: set[str] = CITY_TOKENS | STATE_TOKENS

_FLOOR_WORDS: set[str] = {
    "ground", "first", "second", "third", "fourth", "fifth", "sixth",
    "basement", "top", "gf", "ff", "sf", "tf", "ugf", "lgf",
}


@dataclass
class AddressComponents:
    normalized: str
    house_numbers: set[str] = field(default_factory=set)
    plot_numbers: set[str] = field(default_factory=set)
    flat_numbers: set[str] = field(default_factory=set)
    floors: set[str] = field(default_factory=set)
    buildings_towers: set[str] = field(default_factory=set)
    blocks: set[str] = field(default_factory=set)
    sectors: set[str] = field(default_factory=set)
    phases: set[str] = field(default_factory=set)
    roads: set[str] = field(default_factory=set)
    pins: set[str] = field(default_factory=set)
    cities: set[str] = field(default_factory=set)
    states: set[str] = field(default_factory=set)
    locality_tokens: set[str] = field(default_factory=set)

    @property
    def cities_states(self) -> set[str]:
        return self.cities | self.states

    @property
    def property_numbers(self) -> set[str]:
        return self.house_numbers | self.plot_numbers | self.flat_numbers

    @property
    def has_specific_components(self) -> bool:
        return bool(
            self.property_numbers
            or self.blocks
            or self.sectors
            or self.phases
            or self.buildings_towers
            or self.roads
            or self.locality_tokens
        )


@dataclass
class AddressMatch:
    sheet_name: str
    row_number: int
    similarity_score: float
    classification: str  # "strong" | "possible" | "weak"
    same_sales_person: bool
    existing_sales_person: str
    submitted_sales_person: str
    matching_components: list[str]
    method_scores: dict[str, float | str]
    record: dict[str, str]
    mobile_matched: bool = False
    matched_mobile: str = ""
    duplicacy_priority: int = 3
    priority_label: str = ""


def _read_alnum_ident(tokens: list[str], idx: int, consumed: set[int], pins: set[str]) -> tuple[str | None, list[int]]:
    """Read an identifier at tokens[idx], pairing a single-letter prefix/suffix + number like 'e' '57' -> 'e57' or '11' 'd' -> '11d'."""
    if idx >= len(tokens) or idx in consumed:
        return None, []
    tok = tokens[idx]
    if tok in pins or tok in GENERIC_ADDRESS_TOKENS or tok in CITY_AND_STATE_TOKENS:
        return None, []
    if (
        tok.isalpha()
        and len(tok) == 1
        and idx + 1 < len(tokens)
        and (idx + 1) not in consumed
        and tokens[idx + 1] not in pins
        and any(ch.isdigit() for ch in tokens[idx + 1])
        and len(tokens[idx + 1]) <= 5
    ):
        return f"{tok}{tokens[idx + 1]}", [idx, idx + 1]
    if (
        tok.isdigit()
        and len(tok) <= 5
        and idx + 1 < len(tokens)
        and (idx + 1) not in consumed
        and tokens[idx + 1].isalpha()
        and len(tokens[idx + 1]) == 1
        and tokens[idx + 1] not in GENERIC_ADDRESS_TOKENS
        and tokens[idx + 1] not in CITY_AND_STATE_TOKENS
        and not (idx + 2 < len(tokens) and tokens[idx + 2] == "block")
    ):
        return f"{tok}{tokens[idx + 1]}", [idx, idx + 1]
    if any(ch.isdigit() for ch in tok) and len(tok) <= 6:
        return tok, [idx]
    return None, []


def _canonical_prop_key(prop: str) -> str:
    """Canonicalize letter-digit property codes so '621b' and 'b621' compare equal."""
    m = re.fullmatch(r"([a-z])(\d+)", prop)
    if m:
        return f"{m.group(2)}{m.group(1)}"
    return prop


def extract_address_components(normalized_addr: str) -> AddressComponents:
    """Distinguish houses, plots, flats, floors, towers, blocks, sectors, phases, roads, locality, cities, states, and PINs."""
    if not normalized_addr:
        return AddressComponents(normalized="")

    pins = set(re.findall(r"\b[1-9]\d{5}\b", normalized_addr))
    tokens = normalized_addr.split()
    consumed: set[int] = set()

    floors: set[str] = set()
    sectors: set[str] = set()
    phases: set[str] = set()
    buildings_towers: set[str] = set()
    blocks: set[str] = set()
    roads: set[str] = set()
    house_numbers: set[str] = set()
    plot_numbers: set[str] = set()
    flat_numbers: set[str] = set()

    # 1. Floors ("2nd floor", "floor 3", "ground floor", "gf", "ff")
    for i, tok in enumerate(tokens):
        if i in consumed:
            continue
        if tok in {"gf", "ff", "sf", "tf", "ugf", "lgf"}:
            floors.add(tok)
            consumed.add(i)
        elif tok == "floor":
            consumed.add(i)
            if i > 0 and (i - 1) not in consumed and (
                tokens[i - 1] in _FLOOR_WORDS
                or re.fullmatch(r"\d{1,2}(?:st|nd|rd|th)?", tokens[i - 1])
            ):
                floors.add(tokens[i - 1])
                consumed.add(i - 1)
            elif i + 1 < len(tokens) and (i + 1) not in consumed and (
                tokens[i + 1] in _FLOOR_WORDS
                or re.fullmatch(r"\d{1,2}(?:st|nd|rd|th)?", tokens[i + 1])
            ):
                floors.add(tokens[i + 1])
                consumed.add(i + 1)

    # 2. Sectors & Phases ("sector 40", "phase 1")
    for i in range(len(tokens) - 1):
        if i in consumed or (i + 1) in consumed:
            continue
        if tokens[i] == "sector" and re.fullmatch(r"[a-z0-9]{1,5}", tokens[i + 1]) and tokens[i + 1] not in pins:
            sectors.add(f"sector:{tokens[i + 1]}")
            consumed.update({i, i + 1})
        elif tokens[i] == "phase" and re.fullmatch(r"[a-z0-9]{1,5}", tokens[i + 1]) and tokens[i + 1] not in pins:
            phases.add(f"phase:{tokens[i + 1]}")
            consumed.update({i, i + 1})

    # Compact shorthand like "okhla 1" when the other side has "okhla ... phase 1" is handled in similarity,
    # while keeping standalone numeric tokens after locality names clean.

    # 3. Blocks & Pockets ("block b", "b block", "pocket a")
    for i in range(len(tokens) - 1):
        if i in consumed or (i + 1) in consumed:
            continue
        if tokens[i] in {"block", "pocket"} and re.fullmatch(r"[a-z0-9]{1,3}", tokens[i + 1]) and tokens[i + 1] not in pins:
            blocks.add(tokens[i + 1])
            consumed.update({i, i + 1})
        elif tokens[i + 1] == "block" and re.fullmatch(r"[a-z]{1,2}", tokens[i]):
            blocks.add(tokens[i])
            consumed.update({i, i + 1})

    # 4. Buildings / Towers ("tower 5", "tower b", "building 2")
    for i in range(len(tokens) - 1):
        if i in consumed or (i + 1) in consumed:
            continue
        if tokens[i] in {"tower", "building"} and re.fullmatch(r"[a-z0-9]{1,4}", tokens[i + 1]) and tokens[i + 1] not in pins:
            buildings_towers.add(f"{tokens[i]}:{tokens[i + 1]}")
            consumed.update({i, i + 1})

    # 5. Roads / Streets / Lanes / Highways ("road no 4", "road 4", "street 12", "lane 3", "nh 8", "24m road")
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
                and tokens[num_idx] not in pins
            ):
                roads.add(f"{tok}:{tokens[num_idx]}")
                consumed.update(range(i, num_idx + 1))
            elif i > 0 and (i - 1) not in consumed and re.fullmatch(r"\d+m?", tokens[i - 1]):
                roads.add(f"{tok}:{tokens[i - 1]}")
                consumed.update({i - 1, i})
        elif tok in {"nh", "sh"} and i + 1 < len(tokens) and (i + 1) not in consumed and re.fullmatch(r"\d+[a-z]?", tokens[i + 1]):
            roads.add(f"{tok}:{tokens[i + 1]}")
            consumed.update({i, i + 1})

    # 6. Explicit Plots, Flats, and House Numbers, plus untagged numeric/alphanumeric property codes
    i = 0
    while i < len(tokens):
        if i in consumed:
            i += 1
            continue
        tok = tokens[i]
        if tok in pins:
            i += 1
            continue
        if tok == "plot":
            ident, idxs = _read_alnum_ident(tokens, i + 1, consumed, pins)
            if ident:
                plot_numbers.add(ident)
                consumed.add(i)
                consumed.update(idxs)
                i = max(idxs) + 1
                continue
        elif tok in {"flat", "unit", "apartment"}:
            ident, idxs = _read_alnum_ident(tokens, i + 1, consumed, pins)
            if ident:
                flat_numbers.add(ident)
                consumed.add(i)
                consumed.update(idxs)
                i = max(idxs) + 1
                continue
        elif tok == "house":
            step = 2 if (i + 1 < len(tokens) and tokens[i + 1] == "no") else 1
            ident, idxs = _read_alnum_ident(tokens, i + step, consumed, pins)
            if ident:
                house_numbers.add(ident)
                consumed.update(range(i, i + step))
                consumed.update(idxs)
                i = max(idxs) + 1
                continue

        ident, idxs = _read_alnum_ident(tokens, i, consumed, pins)
        if ident:
            house_numbers.add(ident)
            consumed.update(idxs)
            i = max(idxs) + 1
            continue
        i += 1

    cities = {t for t in tokens if t in CITY_TOKENS}
    states = {t for t in tokens if t in STATE_TOKENS}
    locality_tokens = {
        t
        for t in tokens
        if t not in GENERIC_ADDRESS_TOKENS
        and t not in CITY_AND_STATE_TOKENS
        and t not in pins
        and not any(ch.isdigit() for ch in t)
        and len(t) > 1
    }

    return AddressComponents(
        normalized=normalized_addr,
        house_numbers=house_numbers,
        plot_numbers=plot_numbers,
        flat_numbers=flat_numbers,
        floors=floors,
        buildings_towers=buildings_towers,
        blocks=blocks,
        sectors=sectors,
        phases=phases,
        roads=roads,
        pins=pins,
        cities=cities,
        states=states,
        locality_tokens=locality_tokens,
    )


def _collapse_joined_tokens(norm_a: str, norm_b: str) -> tuple[str, str]:
    """Align split/joined word forms like 'dream city' <-> 'dreamcity' before fuzzy scoring."""
    toks_a = norm_a.split()
    toks_b = norm_b.split()
    set_b = set(toks_b)
    set_a = set(toks_a)

    def _merge(toks: list[str], other_set: set[str]) -> list[str]:
        out: list[str] = []
        idx = 0
        while idx < len(toks):
            if idx + 1 < len(toks):
                joined = toks[idx] + toks[idx + 1]
                if len(joined) >= 5 and joined in other_set:
                    out.append(joined)
                    idx += 2
                    continue
            out.append(toks[idx])
            idx += 1
        return out

    return " ".join(_merge(toks_a, set_b)), " ".join(_merge(toks_b, set_a))


def _fuzzy_token_overlap(tokens_a: set[str], tokens_b: set[str], threshold: float = 84.0) -> set[str]:
    """Match tokens across two sets using exact equality plus RapidFuzz typo tolerance."""
    matched: set[str] = set(tokens_a & tokens_b)
    rem_a = sorted(tokens_a - matched)
    rem_b = sorted(tokens_b - matched)
    for ta in rem_a:
        if len(ta) < 4:
            continue
        for tb in list(rem_b):
            if len(tb) < 4:
                continue
            if fuzz.ratio(ta, tb) >= threshold:
                matched.add(tb)
                rem_b.remove(tb)
                break
    return matched


def _core_token_containment(norm_a: str, norm_b: str) -> float:
    """Measure how well the shorter address's specific tokens are covered in the longer address."""
    toks_a = [t for t in norm_a.split() if t not in GENERIC_ADDRESS_TOKENS and len(t) > 1]
    toks_b = [t for t in norm_b.split() if t not in GENERIC_ADDRESS_TOKENS and len(t) > 1]
    if not toks_a or not toks_b:
        return 0.0
    shorter, longer = (toks_a, toks_b) if len(toks_a) <= len(toks_b) else (toks_b, toks_a)
    longer_set = set(longer)
    hits = 0
    for tok in shorter:
        if tok in longer_set:
            hits += 1
        elif len(tok) >= 4 and any(len(lt) >= 4 and fuzz.ratio(tok, lt) >= 84.0 for lt in longer):
            hits += 1
    return (hits / len(shorter)) * 100.0


def _align_typos(norm_a: str, norm_b: str) -> str:
    """Rewrite misspelled words in norm_a to the spelling used in norm_b."""
    b = set(norm_b.split())
    pool = [t for t in b - set(norm_a.split()) if len(t) >= 5 and t.isalpha()]
    out = []
    for t in norm_a.split():
        if t not in b and len(t) >= 5 and t.isalpha():
            best = max(pool, key=lambda x: fuzz.ratio(t, x), default=None)
            if best and fuzz.ratio(t, best) >= 84.0:
                t = best
        out.append(t)
    return " ".join(out)


def _has_shorthand_phase_conflict(
    norm_a: str,
    norm_b: str,
    ca: AddressComponents,
    cb: AddressComponents,
    loc_inter: set[str],
) -> bool:
    """Detect conflicts like 'Okhla Phase-1' vs 'Okhla-2' where one side omits the word 'phase'."""
    if not loc_inter or bool(ca.phases) == bool(cb.phases):
        return False
    phases = ca.phases or cb.phases
    phase_nums = {p.split(":", 1)[1] for p in phases if ":" in p}
    if not phase_nums:
        return False
    other_tokens = (norm_b if ca.phases else norm_a).split()
    for i in range(len(other_tokens) - 1):
        j = i
        while j > 0 and other_tokens[j] in {"industrial", "area"}:
            j -= 1
        if other_tokens[j] in loc_inter and re.fullmatch(r"[1-9]\d?", other_tokens[i + 1]):
            if other_tokens[i + 1] not in phase_nums:
                return True
    return False


def compute_address_similarity(
    addr_a: str,
    addr_b: str,
    comp_a: AddressComponents | None = None,
    comp_b: AddressComponents | None = None,
    strong_threshold: float = ADDRESS_STRONG_THRESHOLD,
    possible_threshold: float = ADDRESS_POSSIBLE_THRESHOLD,
    weak_threshold: float = ADDRESS_WEAK_THRESHOLD,
) -> tuple[float, dict[str, float | str], list[str]]:
    """Compare ONLY normalized address strings and components using RapidFuzz + structural rules."""
    norm_a = comp_a.normalized if comp_a else normalize_address(addr_a)
    norm_b = comp_b.normalized if comp_b else normalize_address(addr_b)

    if not norm_a or not norm_b:
        return 0.0, {"tier": "no_match", "category": "no_match"}, []

    ca = comp_a or extract_address_components(norm_a)
    cb = comp_b or extract_address_components(norm_b)

    # Broad city-only / unspecific address handling: NEVER strong/possible; weak only if city matches
    if not ca.has_specific_components or not cb.has_specific_components:
        shared_cities = (
            _fuzzy_token_overlap(ca.cities, cb.cities, threshold=82.0)
            if (ca.cities and cb.cities)
            else set()
        )
        if shared_cities:
            both_city_only = (
                not ca.has_specific_components
                and not cb.has_specific_components
                and ca.cities == cb.cities
            )
            weak_score = 58.0 if both_city_only else 52.0
            return (
                weak_score,
                {"city_only_guard": 1.0, "tier": "weak", "category": "weak_match"},
                [f"City: {', '.join(sorted(shared_cities))}"],
            )
        return 0.0, {"city_only_guard": 0.0, "tier": "no_match", "category": "no_match"}, []

    cmp_a, cmp_b = _collapse_joined_tokens(norm_a, norm_b)
    cmp_a = _align_typos(cmp_a, cmp_b)
    if cmp_a != norm_a or cmp_b != norm_b:
        ca = extract_address_components(cmp_a)
        cb = extract_address_components(cmp_b)

    exact_score = 100.0 if cmp_a == cmp_b else 0.0
    rf_ratio = float(fuzz.ratio(cmp_a, cmp_b))
    rf_token_sort = float(fuzz.token_sort_ratio(cmp_a, cmp_b))
    rf_token_set = float(fuzz.token_set_ratio(cmp_a, cmp_b))

    matching_components: list[str] = []
    penalty = 0.0
    conflict_cap = 100.0
    incomplete_property = False
    has_property_conflict = False
    has_major_conflict = False
    pin_review_only = False

    # 1. Locality overlap (states excluded; missing locality gives 0 overlap, not 100)
    loc_inter = _fuzzy_token_overlap(ca.locality_tokens, cb.locality_tokens)
    loc_cross = _fuzzy_token_overlap(ca.locality_tokens, cb.cities) | _fuzzy_token_overlap(
        ca.cities, cb.locality_tokens
    )
    loc_union = ca.locality_tokens | cb.locality_tokens
    has_conflicting_locality = bool(
        ca.locality_tokens and cb.locality_tokens and not loc_inter and not loc_cross
        and not (ca.sectors & cb.sectors)
        and not (ca.pins & cb.pins)
    )
    if loc_inter:
        matching_components.append(f"Locality: {', '.join(sorted(loc_inter))}")
    if loc_union:
        matched_loc_count = len(loc_inter | (loc_cross & loc_union))
        jaccard_loc = (matched_loc_count / len(loc_union)) * 100.0
        min_loc = (
            max(
                matched_loc_count / len(ca.locality_tokens) if ca.locality_tokens else 0.0,
                matched_loc_count / len(cb.locality_tokens) if cb.locality_tokens else 0.0,
            )
            * 100.0
        )
        loc_score = 0.6 * jaccard_loc + 0.4 * min_loc
    else:
        loc_score = 0.0

    if has_conflicting_locality:
        penalty += 25.0
        conflict_cap = min(conflict_cap, 65.0)
        has_major_conflict = True

    # 2. City overlap (strictly separate from states — matching state alone NEVER increases city score)
    city_a_pool = ca.cities | (loc_cross & ca.locality_tokens)
    city_b_pool = cb.cities | (loc_cross & cb.locality_tokens)
    city_inter = _fuzzy_token_overlap(city_a_pool, city_b_pool, threshold=82.0) if (city_a_pool and city_b_pool) else set()
    if city_inter:
        matching_components.append(f"City: {', '.join(sorted(city_inter))}")
        city_score = 100.0
    elif ca.cities and cb.cities:
        # Different cities: major conflict (even if State matches)
        city_score = 0.0
        penalty += 30.0
        conflict_cap = min(conflict_cap, 65.0)
        has_major_conflict = True
    else:
        city_score = 0.0

    weighted_sum = 0.0
    total_weight = 0.0

    if loc_union:
        weighted_sum += 0.30 * loc_score
        total_weight += 0.30

    if ca.cities or cb.cities:
        weighted_sum += 0.25 * city_score
        total_weight += 0.25

    # 3. Block conflict/match
    if ca.blocks or cb.blocks:
        if ca.blocks and cb.blocks and (ca.blocks & cb.blocks):
            matching_components.append(f"Block: {', '.join(sorted(ca.blocks & cb.blocks))}")
            block_score = 100.0
        elif ca.blocks and cb.blocks:
            block_score = 0.0
            penalty += 25.0
            conflict_cap = min(conflict_cap, 78.0)
            has_property_conflict = True
        else:
            block_score = 0.0
            incomplete_property = True
            conflict_cap = min(conflict_cap, 88.0)
        weighted_sum += 0.15 * block_score
        total_weight += 0.15

    # 4. Sector & Phase conflict/match
    sec_a = ca.sectors | ca.phases
    sec_b = cb.sectors | cb.phases
    if sec_a or sec_b:
        if sec_a and sec_b and (sec_a & sec_b):
            matching_components.append(f"Sector/Phase: {', '.join(sorted(sec_a & sec_b))}")
            sector_score = 100.0
        elif sec_a and sec_b:
            sector_score = 0.0
            penalty += 30.0
            conflict_cap = min(conflict_cap, 75.0)
            has_major_conflict = True
        else:
            # Only infer missing "phase:N" when N appears immediately after a shared locality token
            # (e.g. "okhla 1" <-> "okhla ... phase 1"), never from unrelated codes like "rr 1".
            present = sec_a or sec_b
            other_tok_list = cmp_b.split() if sec_a else cmp_a.split()
            inferred: set[str] = set()
            if loc_inter and city_inter:
                for s in present:
                    if not s.startswith("phase:"):
                        continue
                    pnum = s.split(":", 1)[1]
                    for idx_t in range(1, len(other_tok_list)):
                        if other_tok_list[idx_t] == pnum and other_tok_list[idx_t - 1] in loc_inter:
                            inferred.add(s)
                            break
            if inferred:
                matching_components.append(f"Sector/Phase: {', '.join(sorted(inferred))}")
                sector_score = 100.0
            else:
                sector_score = 0.0
                conflict_cap = min(conflict_cap, 88.0)
        weighted_sum += 0.20 * sector_score
        total_weight += 0.20

    if _has_shorthand_phase_conflict(cmp_a, cmp_b, ca, cb, loc_inter):
        penalty += 30.0
        conflict_cap = min(conflict_cap, 75.0)
        has_major_conflict = True

    # 5. Property identifiers (house / plot / flat)
    prop_a = ca.property_numbers
    prop_b = cb.property_numbers
    prop_a_keys = {_canonical_prop_key(p) for p in prop_a}
    prop_b_keys = {_canonical_prop_key(p) for p in prop_b}
    prop_shared_keys = prop_a_keys & prop_b_keys
    if prop_a or prop_b:
        if prop_a and prop_b:
            if prop_shared_keys:
                matched_props = sorted({p for p in (prop_a | prop_b) if _canonical_prop_key(p) in prop_shared_keys})
                matching_components.append(f"Property No: {', '.join(matched_props)}")
                prop_score = 100.0
            else:
                prop_score = 0.0
                penalty += 30.0
                conflict_cap = min(conflict_cap, 75.0)
                has_property_conflict = True
        else:
            # Missing property number on one side: treat as unknown, cap below strong duplicate
            prop_score = 0.0
            incomplete_property = True
            conflict_cap = min(conflict_cap, 91.0)
        weighted_sum += 0.20 * prop_score
        total_weight += 0.20

    # 6. PIN code (supporting evidence only when matching; missing/different requires caution)
    if ca.pins and cb.pins:
        if ca.pins == cb.pins:
            matching_components.append(f"PIN: {', '.join(sorted(ca.pins))}")
        else:
            penalty += 20.0
            conflict_cap = min(conflict_cap, 82.0)
            has_major_conflict = True
    elif ca.pins != cb.pins:
        # PIN present on one record and unknown on the other -> candidate for review, not silent exact duplicate
        pin_review_only = True
        conflict_cap = min(conflict_cap, 93.5)

    # Both addresses name specific localities, yet they share ZERO locality overlap and no property number match
    # (e.g. "Mayur Vihar, Phase-1, Delhi" vs "F-88, Okhla Industrial Area, Phase-1, New Delhi"):
    # sharing only city + generic phase number is NOT a meaningful locality match.
    unrelated_locality = bool(
        ca.locality_tokens
        and cb.locality_tokens
        and not loc_inter
        and not loc_cross
        and not prop_shared_keys
        and not (ca.sectors and cb.sectors and (ca.sectors & cb.sectors))
    )
    if unrelated_locality:
        conflict_cap = min(conflict_cap, 35.0)
    sector_city_only = not prop_a and not prop_b and not ca.blocks and not cb.blocks and not ca.locality_tokens and not cb.locality_tokens
    if sector_city_only:
        conflict_cap = min(conflict_cap, 92.0)

    component_score = (weighted_sum / total_weight) if total_weight > 0 else 0.0
    containment = _core_token_containment(cmp_a, cmp_b)

    if exact_score == 100.0 and conflict_cap == 100.0:
        combined = 100.0
        raw_similarity = 100.0
    else:
        fuzzy_blend = 0.20 * rf_ratio + 0.30 * rf_token_sort + 0.25 * rf_token_set + 0.25 * component_score
        if penalty == 0.0 and component_score >= 95.0 and rf_token_set >= 96.0 and rf_token_sort >= 88.0:
            fuzzy_blend = max(fuzzy_blend, 0.35 * rf_token_sort + 0.35 * rf_token_set + 0.30 * component_score)
        elif (
            rf_token_sort >= 92.0
            and penalty == 0.0
            and not incomplete_property
            and (not ca.blocks or ca.blocks == cb.blocks)
            and (not sec_a or sec_a == sec_b)
            and (not prop_a or bool(prop_shared_keys))
        ):
            fuzzy_blend = max(fuzzy_blend, 0.55 * rf_token_sort + 0.45 * rf_token_set)
        elif (
            penalty == 0.0
            and not incomplete_property
            and containment >= 95.0
            and (rf_token_set >= 95.0 or (component_score >= 85.0 and fuzz.partial_ratio(cmp_a, cmp_b) >= 92.0))
            and (not ca.blocks or bool(ca.blocks & cb.blocks))
            and (not sec_a or bool(sec_a & sec_b))
            and (not prop_a or bool(prop_shared_keys))
            and (not (ca.cities and cb.cities) or city_score >= 90.0)
        ):
            fuzzy_blend = max(fuzzy_blend, 0.45 * rf_token_set + 0.35 * containment + 0.20 * component_score)
        elif (
            penalty == 0.0
            and prop_a
            and prop_b
            and prop_shared_keys
            and (not (ca.cities and cb.cities) or city_score >= 90.0)
            and (rf_token_set >= 90.0 or loc_score >= 70.0)
        ):
            # Same property number + same city + strong token/locality match (e.g. extra landmark/colony or minor typo)
            fuzzy_blend = max(fuzzy_blend, 0.45 * rf_token_set + 0.30 * component_score + 0.25 * max(rf_token_sort, containment))
        elif (
            penalty == 0.0
            and sec_a
            and sec_b
            and (sec_a & sec_b)
            and not has_conflicting_locality
            and (
                (ca.cities and cb.cities and city_score >= 90.0)
                or (not ca.cities and not cb.cities and bool(loc_inter))
            )
            and incomplete_property
            and not (ca.locality_tokens and cb.locality_tokens and not loc_inter and not loc_cross)
        ):
<<<<<<< HEAD
            # Missing property identifier on one side while sector, city AND locality align -> possible locality match
            locality_base = 55.0 + 0.25 * (city_score if (ca.cities and cb.cities) else 70.0) + 0.15 * rf_token_set
=======
            # Missing property identifier on one side while sector & city (or locality) match cleanly -> possible locality match
            locality_base = (
                55.0
                + 0.25 * (city_score if (ca.cities and cb.cities) else loc_score)
                + 0.15 * rf_token_set
            )
>>>>>>> 98f2744f478f3d89bf4122678b82024e6d96f91e
            fuzzy_blend = max(fuzzy_blend, min(91.0, locality_base))
        elif (
            penalty == 0.0
            and prop_a
            and prop_b
            and bool(prop_a & prop_b)
            and loc_score >= 90.0
            and (not (ca.cities and cb.cities) or city_score >= 90.0)
            and containment >= 95.0
            and rf_token_set >= 95.0
            and (not ca.blocks or not cb.blocks or bool(ca.blocks & cb.blocks))
            and (not sec_a or not sec_b or bool(sec_a & sec_b))
        ):
            # Exact property + locality + city match where phase/sector word is omitted on one side (e.g. 'Okhla-1' vs 'Okhla Industrial Area Phase-1')
            fuzzy_blend = max(fuzzy_blend, 0.45 * rf_token_set + 0.35 * containment + 0.20 * component_score)
        elif (
            penalty == 0.0
            and sector_city_only
            and sec_a
            and sec_b
            and (sec_a & sec_b)
            and (not (ca.cities and cb.cities) or city_score >= 90.0)
        ):
            # Sector + city match without house/block (e.g. 'Sectr 40, Nodia' vs 'Sector 40, Noida')
            fuzzy_blend = max(fuzzy_blend, 0.45 * rf_token_sort + 0.35 * rf_token_set + 0.20 * component_score)

        combined = max(0.0, min(conflict_cap, fuzzy_blend - penalty))
        raw_similarity = fuzzy_blend

        # Hierarchical geographic scoring for same-area neighbors (e.g. different plot/house in same locality/phase):
        # City < City+Locality < City+Locality+Sector/Phase < City+Locality+Sector/Phase+Block < Exact Property (85-100%)
        has_block_conflict = bool(ca.blocks and cb.blocks and not (ca.blocks & cb.blocks))
        if (
            has_property_conflict
            and not has_major_conflict
            and not has_block_conflict
            and city_inter
            and loc_inter
        ):
            sector_phase_match = bool(sec_a and sec_b and (sec_a & sec_b))
            block_match = bool(ca.blocks and cb.blocks and (ca.blocks & cb.blocks))
            if sector_phase_match and block_match:
                hier_score = 70.0 + 0.05 * min(raw_similarity, 100.0)
            elif sector_phase_match:
                hier_score = 64.0 + 0.08 * min(raw_similarity, 100.0)
            elif block_match:
                hier_score = 60.0 + 0.08 * min(raw_similarity, 100.0)
            else:
                hier_score = 52.0 + 0.10 * min(raw_similarity, 100.0)
            combined = max(combined, min(conflict_cap, hier_score))

    # 4-tier classification (Strong / Possible / Weak / No match)
    if combined >= strong_threshold and not has_major_conflict and not has_property_conflict:
        tier = "strong"
        category = "exact_duplicate" if exact_score == 100.0 else "strong_match"
    elif combined >= possible_threshold and not has_major_conflict and not has_property_conflict:
        tier = "possible"
        if pin_review_only:
            matching_components.append("PIN check: only one address has PIN")
        category = "possible_match"
    elif combined >= weak_threshold and not (ca.cities and cb.cities and not city_inter):
        tier = "weak"
        if has_property_conflict:
            category = "same_locality_different_property"
        else:
            category = "weak_match"
    else:
        tier = "no_match"
        if has_major_conflict:
            category = "conflicting_address"
        elif has_property_conflict:
            category = "same_locality_different_property"
        else:
            category = "no_match"

<<<<<<< HEAD
    # Too many conflicts to be a duplicate, but still similar enough to show as "related" if it fell below weak threshold.
    # Never show rows with conflicting cities, or rows whose penalized score collapsed below 30%.
    if (
        tier == "no_match"
        and combined >= 30.0
        and raw_similarity >= ADDRESS_RELATED_THRESHOLD
        and not (ca.cities and cb.cities and not city_inter)
        and (loc_inter or bool(prop_shared_keys) or (sec_a & sec_b) or (ca.blocks & cb.blocks))
    ):
        tier = "related"
        if category == "no_match":
            category = "similar_with_differences"
=======
    # Too many conflicts to be a duplicate, but still similar enough to show the user.
    conflicted = tier == "weak" and (has_major_conflict or has_property_conflict)
    if (
        (tier == "no_match" or conflicted)
        and not has_conflicting_locality
        and raw_similarity >= ADDRESS_RELATED_THRESHOLD
        and (loc_inter or (prop_a & prop_b) or (sec_a & sec_b) or (ca.blocks & cb.blocks))
        and not (ca.cities and cb.cities and not city_inter)
    ):
        penalized_score = max(0.0, min(conflict_cap, raw_similarity - penalty))
        if penalized_score >= 20.0:
            tier = "related"
            category = (
                "same_locality_different_property"
                if (has_property_conflict and not has_major_conflict)
                else "similar_with_differences"
            )
            combined = penalized_score
>>>>>>> 98f2744f478f3d89bf4122678b82024e6d96f91e

    for label, left, right in (
        ("Sector/Phase", sec_a, sec_b),
        ("Property No", prop_a, prop_b),
        ("Block", ca.blocks, cb.blocks),
        ("City", ca.cities, cb.cities),
        ("PIN", ca.pins, cb.pins),
    ):
        if label == "Property No" and prop_shared_keys:
            continue
        if left and right and not (left & right) and not (label == "City" and city_inter):
            old = ", ".join(sorted(x.split(":")[-1] for x in right))
            new = ", ".join(sorted(x.split(":")[-1] for x in left))
            matching_components.append(f"DIFFERENT {label}: {new} vs {old}")

    scores: dict[str, float | str] = {
        "exact_normalized": round(exact_score, 1),
        "rapidfuzz_ratio": round(rf_ratio, 1),
        "token_sort_ratio": round(rf_token_sort, 1),
        "token_set_ratio": round(rf_token_set, 1),
        "component_score": round(component_score, 1),
        "containment": round(containment, 1),
        "penalty": round(penalty, 1),
        "tier": tier,
        "category": category,
    }
    return round(combined, 1), scores, matching_components


def find_address_matches(
    new_address: str | None,
    new_sales_person: str | None = None,
    records: Iterable[dict] = (),
    strong_threshold: float = ADDRESS_STRONG_THRESHOLD,
    possible_threshold: float = ADDRESS_POSSIBLE_THRESHOLD,
    weak_threshold: float = ADDRESS_WEAK_THRESHOLD,
    candidate_records: Iterable[dict] | None = None,
    include_weak: bool = False,
    candidate_fallback: bool = True,
    diagnostics_out: dict[str, Any] | None = None,
) -> list[AddressMatch]:
    """Find address-only matches ranked strictly by address similarity score."""
    del new_sales_person  # Non-address fields are never used in matching, scoring, or ranking.
    norm_new = normalize_address(new_address)
    if not norm_new:
        return []
    comp_new = extract_address_components(norm_new)
    if not comp_new.has_specific_components and not (include_weak and comp_new.cities):
        return []

    records_list = records if isinstance(records, list) else list(records)
    fallback_used = False
    if candidate_records is not None:
        cand_list = candidate_records if isinstance(candidate_records, list) else list(candidate_records)
        candidates_retrieved = len(cand_list)
        if cand_list:
            scan_records = cand_list
        elif candidate_fallback:
            scan_records = records_list
            fallback_used = True
        else:
            scan_records = []
    else:
        scan_records = records_list
        candidates_retrieved = len(records_list)

    min_threshold = weak_threshold if include_weak else possible_threshold
    matches: list[AddressMatch] = []
    records_compared = 0

    for rec in scan_records:
        norm_existing = rec.get("_norm_address") or normalize_address(rec.get("Address"))
        if not norm_existing:
            continue
        records_compared += 1
        comp_existing = rec.get("_addr_components")
        score, method_scores, matched_parts = compute_address_similarity(
            norm_new,
            norm_existing,
            comp_a=comp_new,
            comp_b=comp_existing,
            strong_threshold=strong_threshold,
            possible_threshold=possible_threshold,
            weak_threshold=weak_threshold,
        )
        tier = str(method_scores.get("tier") or "no_match")
        if tier == "no_match" or (tier != "related" and score < min_threshold):
            continue
        if tier == "related" and not include_weak:
            continue

        matches.append(
            AddressMatch(
                sheet_name=rec["_sheet_name"],
                row_number=rec["_row_number"],
                similarity_score=score,
                classification=tier,
                same_sales_person=False,
                existing_sales_person=rec["_display"].get("Sales Person", "") or "Blank",
                submitted_sales_person="",
                matching_components=matched_parts,
                method_scores=method_scores,
                record=rec["_display"],
            )
        )

    matches.sort(key=lambda m: (-m.similarity_score, m.row_number))
    top_scores = [(m.classification, m.similarity_score) for m in matches[:5]]

    if diagnostics_out is not None:
        diagnostics_out.update(
            {
                "normalized_address": norm_new,
                "candidates_retrieved": candidates_retrieved,
                "fallback_used": fallback_used,
                "records_compared": records_compared,
                "matched_count": len(matches),
                "top_scores": top_scores,
            }
        )

    logger.info(
        "address_match norm=%r candidates=%d fallback=%s compared=%d matches=%d top_scores=%s",
        norm_new,
        candidates_retrieved,
        fallback_used,
        records_compared,
        len(matches),
        top_scores,
    )
    return matches
