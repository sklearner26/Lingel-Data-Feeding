"""Priority 2: Address normalization, component extraction, and similarity matching."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from rapidfuzz import fuzz

from backend.config import ADDRESS_POSSIBLE_THRESHOLD, ADDRESS_STRONG_THRESHOLD
from backend.matching.normalizer import normalize_address, normalize_sales_person
from backend.validators.address_validator import INDIAN_CITIES, INDIAN_STATES

GENERIC_ADDRESS_TOKENS: set[str] = {
    "house", "no", "flat", "plot", "tower", "floor", "block", "sector", "phase",
    "pocket", "road", "street", "lane", "apartment", "apartments", "society",
    "cooperative", "opposite", "near", "building", "extension", "enclave",
    "nagar", "vihar", "colony", "industrial", "institutional", "district",
    "post", "office", "police", "station", "india", "ncr", "new", "old",
}

CITY_AND_STATE_TOKENS: set[str] = set()
for _c in INDIAN_CITIES:
    CITY_AND_STATE_TOKENS.update(_c.split())
for _s_k, _s_v in INDIAN_STATES.items():
    CITY_AND_STATE_TOKENS.update(_s_k.split())
    CITY_AND_STATE_TOKENS.update(_s_v.lower().split())


@dataclass
class AddressComponents:
    normalized: str
    house_numbers: set[str] = field(default_factory=set)
    blocks: set[str] = field(default_factory=set)
    sectors: set[str] = field(default_factory=set)
    pins: set[str] = field(default_factory=set)
    cities_states: set[str] = field(default_factory=set)
    locality_tokens: set[str] = field(default_factory=set)

    @property
    def has_specific_components(self) -> bool:
        return bool(self.house_numbers or self.blocks or self.sectors or self.locality_tokens)


@dataclass
class AddressMatch:
    sheet_name: str
    row_number: int
    similarity_score: float
    classification: str  # "strong" | "possible"
    same_sales_person: bool
    existing_sales_person: str
    submitted_sales_person: str
    matching_components: list[str]
    method_scores: dict[str, float]
    record: dict[str, str]


def extract_address_components(normalized_addr: str) -> AddressComponents:
    """Extract house numbers, blocks, sectors, PINs, cities/states, and locality tokens."""
    if not normalized_addr:
        return AddressComponents(normalized="")

    pins = set(re.findall(r"\b[1-9]\d{5}\b", normalized_addr))

    # Extract explicit sectors/phases: "sector 93", "phase 1"
    sectors = set()
    for kind, val in re.findall(r"\b(sector|phase)\s+([a-z0-9]+)\b", normalized_addr):
        sectors.add(f"{kind}:{val}")

    # Extract explicit blocks/pockets: "block b", "b block"
    blocks = set()
    for val in re.findall(r"\bblock\s+([a-z0-9]{1,3})\b", normalized_addr):
        blocks.add(val)
    for val in re.findall(r"\b([a-z]{1,2})\s+block\b", normalized_addr):
        blocks.add(val)

    # Extract house/plot/flat/tower numbers
    house_numbers = set()
    for val in re.findall(r"\b(?:house no|flat|plot|tower|floor)\s+([a-z0-9]+(?:\s+[a-z0-9]+)?)\b", normalized_addr):
        # Capture digit-containing tokens
        for sub in val.split():
            if any(ch.isdigit() for ch in sub):
                house_numbers.add(sub)

    tokens = normalized_addr.split()
    cities_states = {t for t in tokens if t in CITY_AND_STATE_TOKENS}

    # Any alphanumeric code with digits not captured as pin/sector/block number can indicate house/plot number
    sector_vals = {s.split(":")[1] for s in sectors}
    for tok in tokens:
        if tok in pins or tok in sector_vals or tok in blocks:
            continue
        if any(ch.isdigit() for ch in tok) and len(tok) <= 6:
            house_numbers.add(tok)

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
        blocks=blocks,
        sectors=sectors,
        pins=pins,
        cities_states=cities_states,
        locality_tokens=locality_tokens,
    )


def compute_address_similarity(
    addr_a: str,
    addr_b: str,
    comp_a: AddressComponents | None = None,
    comp_b: AddressComponents | None = None,
) -> tuple[float, dict[str, float], list[str]]:
    """Combine exact normalized, RapidFuzz ratio/token_sort/token_set, and component matching."""
    norm_a = comp_a.normalized if comp_a else normalize_address(addr_a)
    norm_b = comp_b.normalized if comp_b else normalize_address(addr_b)

    if not norm_a or not norm_b:
        return 0.0, {}, []

    ca = comp_a or extract_address_components(norm_a)
    cb = comp_b or extract_address_components(norm_b)

    # Guard: do NOT treat two addresses as identical/strong merely because they share the same city
    if not ca.has_specific_components or not cb.has_specific_components:
        return 0.0, {"city_only_guard": 0.0}, []

    exact_score = 100.0 if norm_a == norm_b else 0.0
    rf_ratio = float(fuzz.ratio(norm_a, norm_b))
    rf_token_sort = float(fuzz.token_sort_ratio(norm_a, norm_b))
    rf_token_set = float(fuzz.token_set_ratio(norm_a, norm_b))

    # Component overlap & conflict analysis
    matching_components: list[str] = []
    penalty = 0.0

    # 1. Locality overlap
    loc_union = ca.locality_tokens | cb.locality_tokens
    loc_inter = ca.locality_tokens & cb.locality_tokens
    loc_score = (len(loc_inter) / len(loc_union) * 100.0) if loc_union else 0.0
    if loc_inter:
        matching_components.append(f"Locality: {', '.join(sorted(loc_inter))}")

    # 2. City/State overlap
    city_inter = ca.cities_states & cb.cities_states
    city_union = ca.cities_states | cb.cities_states
    city_score = (len(city_inter) / len(city_union) * 100.0) if city_union else 50.0
    if city_inter:
        matching_components.append(f"City/State: {', '.join(sorted(city_inter))}")
    elif ca.cities_states and cb.cities_states and ca.cities_states != cb.cities_states:
        # Different cities! Strong penalty
        penalty += 25.0

    # 3. Block conflict/match
    weighted_sum = 0.0
    total_weight = 0.0

    weighted_sum += 0.35 * loc_score
    total_weight += 0.35

    if ca.cities_states or cb.cities_states:
        weighted_sum += 0.20 * city_score
        total_weight += 0.20

    if ca.blocks or cb.blocks:
        if ca.blocks and cb.blocks and (ca.blocks & cb.blocks):
            matching_components.append(f"Block: {', '.join(sorted(ca.blocks & cb.blocks))}")
            block_score = 100.0
        elif ca.blocks and cb.blocks:
            block_score = 0.0
            penalty += 22.0
        else:
            block_score = 35.0
        weighted_sum += 0.15 * block_score
        total_weight += 0.15

    # 4. Sector/Phase conflict/match
    if ca.sectors or cb.sectors:
        if ca.sectors and cb.sectors and (ca.sectors & cb.sectors):
            matching_components.append(f"Sector/Phase: {', '.join(sorted(ca.sectors & cb.sectors))}")
            sector_score = 100.0
        elif ca.sectors and cb.sectors:
            sector_score = 0.0
            penalty += 22.0
        else:
            sector_score = 35.0
        weighted_sum += 0.15 * sector_score
        total_weight += 0.15

    # 5. House/Plot number conflict/match
    if ca.house_numbers or cb.house_numbers:
        if ca.house_numbers and cb.house_numbers and (ca.house_numbers & cb.house_numbers):
            matching_components.append(f"House/Plot No: {', '.join(sorted(ca.house_numbers & cb.house_numbers))}")
            house_score = 100.0
        elif ca.house_numbers and cb.house_numbers:
            house_score = 0.0
            penalty += 18.0
        else:
            house_score = 40.0
        weighted_sum += 0.15 * house_score
        total_weight += 0.15

    # 6. PIN conflict/match
    if ca.pins and cb.pins:
        if ca.pins == cb.pins:
            matching_components.append(f"PIN: {', '.join(sorted(ca.pins))}")
        else:
            penalty += 20.0

    component_score = (weighted_sum / total_weight) if total_weight > 0 else 0.0

    if exact_score == 100.0:
        combined = 100.0
    else:
        fuzzy_blend = 0.20 * rf_ratio + 0.30 * rf_token_sort + 0.25 * rf_token_set + 0.25 * component_score
        if penalty == 0.0 and component_score >= 95.0 and rf_token_set >= 96.0 and rf_token_sort >= 88.0:
            fuzzy_blend = max(fuzzy_blend, 0.35 * rf_token_sort + 0.35 * rf_token_set + 0.30 * component_score)
        elif (
            rf_token_sort >= 92.0
            and penalty == 0.0
            and (not ca.blocks or ca.blocks == cb.blocks)
            and (not ca.sectors or ca.sectors == cb.sectors)
            and (not ca.house_numbers or bool(ca.house_numbers & cb.house_numbers))
        ):
            fuzzy_blend = max(fuzzy_blend, 0.55 * rf_token_sort + 0.45 * rf_token_set)
        combined = max(0.0, min(100.0, fuzzy_blend - penalty))

    scores = {
        "exact_normalized": round(exact_score, 1),
        "rapidfuzz_ratio": round(rf_ratio, 1),
        "token_sort_ratio": round(rf_token_sort, 1),
        "token_set_ratio": round(rf_token_set, 1),
        "component_score": round(component_score, 1),
        "penalty": round(penalty, 1),
    }
    return round(combined, 1), scores, matching_components


def find_address_matches(
    new_address: str | None,
    new_sales_person: str | None,
    records: Iterable[dict],
    strong_threshold: float = ADDRESS_STRONG_THRESHOLD,
    possible_threshold: float = ADDRESS_POSSIBLE_THRESHOLD,
) -> list[AddressMatch]:
    """Find strong (>=95%) and possible (85-94%) address matches across records."""
    norm_new = normalize_address(new_address)
    if not norm_new:
        return []
    comp_new = extract_address_components(norm_new)
    if not comp_new.has_specific_components:
        return []

    norm_new_sp = normalize_sales_person(new_sales_person)
    matches: list[AddressMatch] = []

    for rec in records:
        norm_existing = rec.get("_norm_address", "")
        if not norm_existing:
            continue
        comp_existing = rec.get("_addr_components")
        score, method_scores, matched_parts = compute_address_similarity(
            norm_new,
            norm_existing,
            comp_a=comp_new,
            comp_b=comp_existing,
        )
        if score < possible_threshold:
            continue

        classification = "strong" if score >= strong_threshold else "possible"
        existing_sp_raw = rec["_display"].get("Sales Person", "")
        norm_existing_sp = rec.get("_norm_sales_person") or normalize_sales_person(existing_sp_raw)
        same_sp = bool(norm_new_sp and norm_existing_sp and norm_new_sp == norm_existing_sp)

        matches.append(
            AddressMatch(
                sheet_name=rec["_sheet_name"],
                row_number=rec["_row_number"],
                similarity_score=score,
                classification=classification,
                same_sales_person=same_sp,
                existing_sales_person=existing_sp_raw or "Blank",
                submitted_sales_person=str(new_sales_person or "").strip() or "Blank",
                matching_components=matched_parts,
                method_scores=method_scores,
                record=rec["_display"],
            )
        )

    matches.sort(
        key=lambda m: (
            0 if m.classification == "strong" else 1,
            0 if m.same_sales_person else 1,
            -m.similarity_score,
            m.row_number,
        )
    )
    return matches
