"""Symmetric text, phonetic-support, and geographic component similarity engine."""

from __future__ import annotations

from dataclasses import dataclass, field

from rapidfuzz import fuzz

from backend.matching.address_parser import _GENERIC_TOKENS
from backend.matching.engine_config import DEFAULT_ENGINE_CONFIG, EngineConfig
from backend.matching.schemas import StructuredAddress
from backend.matching.spelling_corrector import is_phonetic_match


@dataclass
class SimilaritySignals:
    text_similarity: float
    geo_similarity: float
    completeness: float
    phonetic_support: float
    city_status: str  # "match" | "conflict" | "missing_one" | "missing_both"
    locality_status: str  # "match" | "conflict" | "missing_one" | "missing_both"
    sector_status: str  # "match" | "conflict" | "missing_one" | "missing_both"
    phase_status: str  # "match" | "conflict" | "missing_one" | "missing_both"
    block_status: str  # "match" | "conflict" | "missing_one" | "missing_both"
    road_status: str  # "match" | "conflict" | "missing_one" | "missing_both"
    pin_status: str  # "match" | "conflict" | "missing_one" | "missing_both"
    matched_components: list[str] = field(default_factory=list)
    different_components: list[str] = field(default_factory=list)
    has_geo_conflict: bool = False
    is_exact_normalized: bool = False
    locality_similarity: float = 0.0
    geographic_relevance: float = 0.0
    geo_depth: int = 0


def _symmetric_token_match(
    tokens_a: list[str],
    tokens_b: list[str],
    fuzzy_cutoff: float,
) -> tuple[set[str], set[str], int]:
    """Symmetrically match two token lists using exact, RapidFuzz, and phonetic support.

    Returns (exact_or_fuzzy_matches, phonetic_only_matches, phonetic_count).
    """
    set_a = set(tokens_a)
    set_b = set(tokens_b)
    matched = set(set_a & set_b)
    rem_a = sorted(set_a - matched)
    rem_b = sorted(set_b - matched)
    phon_matched: set[str] = set()

    # Build sorted candidate pairs so selection is strictly symmetric regardless of argument order
    fuzzy_pairs: list[tuple[float, str, str]] = []
    phon_pairs: list[tuple[float, str, str]] = []
    for ta in rem_a:
        if len(ta) < 4:
            continue
        for tb in rem_b:
            if len(tb) < 4:
                continue
            r = float(fuzz.ratio(ta, tb))
            if r >= fuzzy_cutoff:
                fuzzy_pairs.append((r, min(ta, tb), max(ta, tb)))
            elif is_phonetic_match(ta, tb):
                phon_pairs.append((r, min(ta, tb), max(ta, tb)))

    used: set[str] = set()
    for _, lo, hi in sorted(fuzzy_pairs, key=lambda x: (-x[0], x[1], x[2])):
        if lo not in used and hi not in used:
            used.update({lo, hi})
            matched.add(lo)

    for _, lo, hi in sorted(phon_pairs, key=lambda x: (-x[0], x[1], x[2])):
        if lo not in used and hi not in used:
            used.update({lo, hi})
            phon_matched.add(lo)

    return matched, phon_matched, len(phon_matched)


def _symmetric_text_similarity(norm_a: str, norm_b: str, fuzzy_cutoff: float) -> tuple[float, float]:
    """Compute strictly symmetric RapidFuzz text similarity + bounded phonetic support."""
    if not norm_a or not norm_b:
        return 0.0, 0.0
    if norm_a == norm_b:
        return 100.0, 0.0

    # Sorting tokens removes order sensitivity and guarantees f(A, B) == f(B, A)
    sorted_a = " ".join(sorted(norm_a.split()))
    sorted_b = " ".join(sorted(norm_b.split()))

    ratio = float(fuzz.ratio(sorted_a, sorted_b))
    token_sort = float(fuzz.token_sort_ratio(norm_a, norm_b))
    token_set = float(fuzz.token_set_ratio(norm_a, norm_b))

    core_a = [t for t in norm_a.split() if t not in _GENERIC_TOKENS and len(t) > 1]
    core_b = [t for t in norm_b.split() if t not in _GENERIC_TOKENS and len(t) > 1]
    if core_a and core_b:
        matched, phon_matched, phon_cnt = _symmetric_token_match(core_a, core_b, fuzzy_cutoff)
        min_len = min(len(set(core_a)), len(set(core_b)))
        containment = ((len(matched) + 0.6 * len(phon_matched)) / max(min_len, 1)) * 100.0
        containment = min(100.0, containment)
        phon_support = min(100.0, phon_cnt * 35.0)
    else:
        containment = 0.0
        phon_support = 0.0

    text_score = 0.15 * ratio + 0.25 * token_sort + 0.35 * token_set + 0.25 * containment
    return round(min(100.0, text_score), 1), round(phon_support, 1)


def _compare_set_component(
    vals_a: set[str],
    vals_b: set[str],
    label: str,
) -> tuple[str, list[str], list[str]]:
    if not vals_a and not vals_b:
        return "missing_both", [], []
    if not vals_a or not vals_b:
        return "missing_one", [], []
    inter = sorted(vals_a & vals_b)
    if inter:
        return "match", [f"{label}: {', '.join(inter)}"], []
    return "conflict", [], [f"{label}: {', '.join(sorted(vals_a))} vs {', '.join(sorted(vals_b))}"]


def _infer_shorthand_phase(
    addr_a: StructuredAddress,
    addr_b: StructuredAddress,
    loc_matched: set[str],
    city_match: bool,
) -> tuple[bool, bool]:
    """Symmetrically detect 'Okhla-1' <-> 'Okhla Industrial Area, Phase-1' shorthand.

    Returns (inferred_match, inferred_conflict).
    """
    if not loc_matched or not city_match:
        return False, False
    if bool(addr_a.phase) == bool(addr_b.phase):
        return False, False

    present = addr_a.phase if addr_a.phase else addr_b.phase
    other_tokens = (addr_b.normalized_address if addr_a.phase else addr_a.normalized_address).split()
    phase_nums = {p.split(":", 1)[1] for p in present if ":" in p}
    if not phase_nums:
        return False, False

    for i in range(1, len(other_tokens)):
        if other_tokens[i].isdigit() and other_tokens[i - 1] in loc_matched:
            if other_tokens[i] in phase_nums:
                return True, False
            return False, True
    return False, False


def compute_similarity_signals(
    addr_a: StructuredAddress,
    addr_b: StructuredAddress,
    *,
    config: EngineConfig = DEFAULT_ENGINE_CONFIG,
) -> SimilaritySignals:
    """Compute symmetric text, phonetic-support, geographic, and completeness signals."""
    # Canonicalize ordering for strict symmetry
    norm_a = addr_a.normalized_address
    norm_b = addr_b.normalized_address
    is_exact = bool(norm_a and norm_a == norm_b)

    text_sim, phon_support = _symmetric_text_similarity(
        norm_a, norm_b, fuzzy_cutoff=config.fuzzy_token_threshold
    )

    matched: list[str] = []
    different: list[str] = []

    # 1. City (hierarchical root)
    cities_a = set(addr_a.cities) | ({addr_a.city} if addr_a.city else set())
    cities_b = set(addr_b.cities) | ({addr_b.city} if addr_b.city else set())
    city_st, c_m, c_d = _compare_set_component(cities_a, cities_b, "city")
    matched.extend(c_m)
    different.extend(c_d)

    # 2. Locality (fuzzy + phonetic supporting match)
    loc_a = list(addr_a.locality)
    loc_b = list(addr_b.locality)
    loc_matched: set[str] = set()
    locality_sim = 0.0
    if not loc_a and not loc_b:
        loc_st = "missing_both"
    elif not loc_a or not loc_b:
        loc_st = "missing_one"
    else:
        lm, lpm, lpc = _symmetric_token_match(loc_a, loc_b, config.fuzzy_token_threshold)
        if lm or lpm:
            loc_st = "match"
            loc_matched = lm | lpm
            union_cnt = len(set(loc_a) | set(loc_b))
            min_cnt = min(len(set(loc_a)), len(set(loc_b)))
            matched_cnt = len(lm) + 0.8 * len(lpm)
            locality_sim = min(100.0, (0.45 * (matched_cnt / max(union_cnt, 1)) + 0.55 * (matched_cnt / max(min_cnt, 1))) * 100.0)
            matched.append(f"locality: {', '.join(sorted(loc_matched))}")
            if lpc:
                phon_support = min(100.0, phon_support + lpc * 20.0)
        else:
            loc_st = "conflict"
            locality_sim = 0.0
            different.append(f"locality: {', '.join(sorted(loc_a[:3]))} vs {', '.join(sorted(loc_b[:3]))}")

    # 3. Sector
    sec_st, s_m, s_d = _compare_set_component(set(addr_a.sector), set(addr_b.sector), "sector")
    matched.extend(s_m)
    different.extend(s_d)

    # 4. Phase (with shorthand support for 'Okhla-1' <-> 'Okhla Phase-1')
    ph_st, p_m, p_d = _compare_set_component(set(addr_a.phase), set(addr_b.phase), "phase")
    if ph_st == "missing_one":
        inferred_ok, inferred_bad = _infer_shorthand_phase(addr_a, addr_b, loc_matched, city_st == "match")
        if inferred_ok:
            ph_st = "match"
            shared_ph = addr_a.phase or addr_b.phase
            matched.append(f"phase: {', '.join(sorted(shared_ph))}")
        elif inferred_bad:
            ph_st = "conflict"
            different.append("phase: shorthand phase number mismatch")
    else:
        matched.extend(p_m)
        different.extend(p_d)

    # 5. Block
    blk_st, b_m, b_d = _compare_set_component(set(addr_a.block), set(addr_b.block), "block")
    matched.extend(b_m)
    different.extend(b_d)

    # 6. Road
    rd_st, r_m, r_d = _compare_set_component(set(addr_a.road), set(addr_b.road), "road")
    matched.extend(r_m)
    different.extend(r_d)

    # 7. PIN
    pin_a = {addr_a.pincode} if addr_a.pincode else set()
    pin_b = {addr_b.pincode} if addr_b.pincode else set()
    pin_st, pn_m, pn_d = _compare_set_component(pin_a, pin_b, "pincode")
    matched.extend(pn_m)
    different.extend(pn_d)

    # Weighted hierarchical geographic similarity (matching state alone NEVER raises geo score)
    geo_weights = (
        (city_st, 0.28),
        (loc_st, 0.24),
        (sec_st, 0.20),
        (ph_st, 0.12),
        (blk_st, 0.08),
        (rd_st, 0.04),
        (pin_st, 0.04),
    )
    geo_sum = 0.0
    geo_w = 0.0
    for st, w in geo_weights:
        if st == "match":
            geo_sum += 100.0 * w
            geo_w += w
        elif st == "conflict":
            geo_sum += 0.0 * w
            geo_w += w
        elif st == "missing_one":
            geo_sum += 35.0 * w
            geo_w += w
    geo_sim = (geo_sum / geo_w) if geo_w > 0 else 0.0

    # Hard geographic conflict penalties
    has_geo_conflict = city_st == "conflict" or sec_st == "conflict" or ph_st == "conflict" or pin_st == "conflict"
    if city_st == "conflict":
        geo_sim = min(geo_sim, 25.0)
    elif sec_st == "conflict" or ph_st == "conflict":
        geo_sim = min(geo_sim, 50.0)
    elif loc_st == "conflict":
        geo_sim = min(geo_sim, 45.0)

    # Generalized hierarchical geographic depth (0–6) & parent-locality-scoped relevance (0–100):
    # Depth rules apply universally to any Indian city/locality/sector/phase/block/road without hardcoding names.
    #   Depth 5: City + Locality + Sector/Phase + Block/Road
    #   Depth 4: City + Locality + Sector/Phase
    #   Depth 3: City + Locality + Block/Road (or Sector/Phase match with missing locality)
    #   Depth 2: City + Locality (Phase/Sector missing)
    #   Depth 1: City + Locality with Phase/Sector difference (e.g. Okhla Phase-1 vs Phase-2)
    #   Depth 0: City only (conflicting or missing locality — e.g. Okhla vs Rohini/Shahdara)
    geo_depth = 0
    geo_rel = 0.0
    has_sub_match = sec_st == "match" or ph_st == "match"
    has_sub_conflict = sec_st == "conflict" or ph_st == "conflict"
    has_micro_match = blk_st == "match" or rd_st == "match"

    if city_st == "match":
        if loc_st == "match":
            if has_sub_match and has_micro_match and not has_sub_conflict:
                geo_depth = 5
                geo_rel = 84.0
            elif has_sub_match and not has_sub_conflict:
                geo_depth = 4
                geo_rel = 74.0
            elif has_micro_match and not has_sub_conflict:
                geo_depth = 3
                geo_rel = 68.0
            elif not has_sub_conflict:
                geo_depth = 2
                geo_rel = 58.0
            else:
                geo_depth = 1
                geo_rel = 46.0
            geo_rel += 12.0 * (locality_sim / 100.0)
            if pin_st == "match":
                geo_rel += 4.0
            elif pin_st == "conflict":
                geo_rel -= 5.0
        elif loc_st == "conflict":
            # Same city, DIFFERENT locality: phase/sector numbers belong to another area -> depth 0!
            geo_depth = 0
            geo_rel = 15.0
        else:
            # Locality missing on one or both sides
            if sec_st == "match":
                geo_depth = 3
                geo_rel = 64.0 + (8.0 if blk_st == "match" else 0.0)
            elif ph_st == "match":
                geo_depth = 1
                geo_rel = 35.0
            else:
                geo_depth = 0
                geo_rel = 20.0
    elif city_st in {"missing_both", "missing_one"}:
        # City omitted on one or both sides: fall back to Locality -> Sector/Phase -> Block/Road matching.
        # Slightly below city-confirmed matches so full City+Locality matches always rank higher.
        if loc_st == "match":
            if has_sub_match and has_micro_match and not has_sub_conflict:
                geo_depth = 4
                geo_rel = 76.0
            elif has_sub_match and not has_sub_conflict:
                geo_depth = 3
                geo_rel = 66.0
            elif has_micro_match and not has_sub_conflict:
                geo_depth = 2
                geo_rel = 60.0
            elif not has_sub_conflict:
                geo_depth = 2
                geo_rel = 52.0
            else:
                geo_depth = 1
                geo_rel = 42.0
            geo_rel += 10.0 * (locality_sim / 100.0)
        elif loc_st != "conflict":
            if sec_st == "match":
                geo_depth = 2
                geo_rel = 55.0 + (6.0 if blk_st == "match" else 0.0)
            elif ph_st == "match":
                geo_depth = 1
                geo_rel = 35.0
            elif blk_st == "match" or rd_st == "match":
                geo_depth = 1
                geo_rel = 40.0
    elif city_st == "conflict":
        geo_depth = -1
        geo_rel = 0.0

    # Address completeness (average extraction confidence of the pair)
    completeness = ((addr_a.extraction_confidence + addr_b.extraction_confidence) / 2.0) * 100.0

    return SimilaritySignals(
        text_similarity=round(text_sim, 1),
        geo_similarity=round(max(0.0, min(100.0, geo_sim)), 1),
        completeness=round(completeness, 1),
        phonetic_support=round(phon_support, 1),
        city_status=city_st,
        locality_status=loc_st,
        sector_status=sec_st,
        phase_status=ph_st,
        block_status=blk_st,
        road_status=rd_st,
        pin_status=pin_st,
        matched_components=sorted(set(matched)),
        different_components=sorted(set(different)),
        has_geo_conflict=has_geo_conflict,
        is_exact_normalized=is_exact,
        locality_similarity=round(locality_sim, 1),
        geographic_relevance=round(max(0.0, min(100.0, geo_rel)), 1),
        geo_depth=geo_depth,
    )
