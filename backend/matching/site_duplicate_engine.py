"""Upgraded physical-site duplicate detection engine (enabled via USE_NEW_ADDRESS_ENGINE)."""

from __future__ import annotations

import logging
import time
from typing import Any, Iterable

from backend.matching.address_matcher import AddressMatch
from backend.matching.address_parser import parse_address
from backend.matching.candidate_retriever import MultiBucketCandidateRetriever
from backend.matching.confidence_calculator import calculate_component_scores
from backend.matching.engine_config import DEFAULT_ENGINE_CONFIG, EngineConfig
from backend.matching.match_classifier import classify_site_match
from backend.matching.mobile_matcher import MobileMatch
from backend.matching.normalizer import normalize_mobile_candidates, normalize_single_mobile
from backend.matching.property_identity import analyze_property_identity
from backend.matching.schemas import MatchExplanation
from backend.matching.similarity_engine import compute_similarity_signals

logger = logging.getLogger("smart_quotation.site_engine")

_PRIORITY_LABELS: dict[str, str] = {
    "exact_site_match": "Exact Site Match",
    "strong_site_match": "Strong Site Match",
    "possible_site_match": "Possible Site Match",
    "same_locality_different_property": "Same Locality, Different Property",
    "mobile_only_match": "Mobile-Only Match (Different Site)",
    "insufficient_information": "Insufficient Address Information",
    "no_match": "No Match",
}


def run_site_duplicate_detection(
    *,
    address: str | None,
    mobile: str | None,
    records: Iterable[dict[str, Any]],
    retriever: MultiBucketCandidateRetriever | None = None,
    config: EngineConfig = DEFAULT_ENGINE_CONFIG,
) -> dict[str, Any]:
    """Run the upgraded multi-stage physical-site duplicate detection pipeline."""
    t0 = time.monotonic()
    records_list = records if isinstance(records, list) else list(records)
    active_retriever = retriever if retriever is not None else MultiBucketCandidateRetriever(records_list, config=config)

    parsed_query = parse_address(address, apply_spelling=True)
    target_mobile = normalize_single_mobile(mobile)
    has_valid_mobile = len(target_mobile) == 10 and target_mobile.isdigit()

    t_ret0 = time.monotonic()
    candidates = active_retriever.retrieve(parsed_query, mobile_target=target_mobile)
    fallback_used = False
    if not candidates and parsed_query.has_specific_components:
        candidates = records_list
        fallback_used = True
    retrieval_ms = (time.monotonic() - t_ret0) * 1000.0

    explanations: list[MatchExplanation] = []
    mobile_hits = 0

    for rec in candidates:
        sheet_name = str(rec.get("_sheet_name") or "")
        row_number = int(rec.get("_row_number") or 0)
        mobs = rec.get("_mobile_candidates")
        if mobs is None:
            mobs = normalize_mobile_candidates(rec.get("Mob. No."))
        mob_matched = has_valid_mobile and target_mobile in mobs
        if mob_matched:
            mobile_hits += 1

        parsed_existing = active_retriever.get_parsed(rec)
        prop_res = analyze_property_identity(parsed_query, parsed_existing)
        sig = compute_similarity_signals(parsed_query, parsed_existing, config=config)
        scores = calculate_component_scores(prop_res, sig, config=config)
        exp = classify_site_match(
            parsed_query,
            parsed_existing,
            prop_res,
            sig,
            scores,
            sheet_name=sheet_name,
            row_number=row_number,
            mobile_matched=mob_matched,
            matched_mobile=target_mobile if mob_matched else "",
            config=config,
        )

        # Keep meaningful matches (or any mobile match)
        if exp.classification == "no_match" and not mob_matched:
            continue
        explanations.append(exp)

    # Sort strictly descending by Similarity Score (overall_confidence), then Geographic Depth,
    # Geographic Relevance, Exact Mobile tie-breaker, and Sheet Row Number.
    def _rank_key(e: MatchExplanation) -> tuple:
        return (
            -round(e.scores.overall_confidence, 1),
            -e.scores.geo_depth,
            -round(e.scores.geographic_relevance, 1),
            0 if e.mobile_matched else 1,
            e.row_number,
        )

    explanations.sort(key=_rank_key)
    cls_order = {
        "exact_site_match": 0,
        "strong_site_match": 1,
        "possible_site_match": 2,
        "same_locality_different_property": 3,
        "mobile_only_match": 4,
        "insufficient_information": 5,
        "no_match": 6,
    }

    rec_by_key = {(str(r.get("_sheet_name") or ""), int(r.get("_row_number") or 0)): r for r in candidates}

    high_priority_matches: list[AddressMatch] = []
    address_matches: list[AddressMatch] = []
    weak_matches: list[AddressMatch] = []
    mobile_matches: list[MobileMatch] = []
    prioritized: list[dict[str, Any]] = []

    exact_or_strong = [e for e in explanations if e.classification in {"exact_site_match", "strong_site_match"}]
    possible_sites = [e for e in explanations if e.classification == "possible_site_match"]
    nearby_diff = [e for e in explanations if e.classification == "same_locality_different_property"]
    mobile_only = [e for e in explanations if e.classification == "mobile_only_match"]
    insufficient = [e for e in explanations if e.classification == "insufficient_information"]

    for exp in explanations:
        rec = rec_by_key.get((exp.sheet_name, exp.row_number))
        display = rec.get("_display", {}) if rec is not None else {}
        label = _PRIORITY_LABELS.get(exp.classification, exp.classification)
        if exp.mobile_matched and exp.classification in {"exact_site_match", "strong_site_match"}:
            label = f"Top Priority: Mobile Exact + {label}"

        comp_notes = list(exp.matched_components) + [f"DIFFERENT {d}" for d in exp.different_components] + list(exp.ambiguous_components)
        am = AddressMatch(
            sheet_name=exp.sheet_name,
            row_number=exp.row_number,
            similarity_score=exp.scores.overall_confidence,
            classification=exp.legacy_tier,
            same_sales_person=False,
            existing_sales_person=display.get("Sales Person", "") or "Blank",
            submitted_sales_person="",
            matching_components=comp_notes,
            method_scores={
                **exp.scores.to_dict(),
                "site_classification": exp.classification,
                "reason": exp.reason,
                "recommended_action": exp.recommended_action,
            },
            record=display,
            mobile_matched=exp.mobile_matched,
            matched_mobile=exp.matched_mobile,
            duplicacy_priority=cls_order.get(exp.classification, 6) + 1,
            priority_label=label,
        )

        if exp.classification in {"exact_site_match", "strong_site_match"}:
            if exp.mobile_matched:
                high_priority_matches.append(am)
            address_matches.append(am)
        elif exp.classification == "possible_site_match":
            address_matches.append(am)
        elif exp.classification in {"same_locality_different_property", "insufficient_information"}:
            weak_matches.append(am)

        if exp.mobile_matched:
            mobile_matches.append(
                MobileMatch(
                    sheet_name=exp.sheet_name,
                    row_number=exp.row_number,
                    matched_mobile=exp.matched_mobile,
                    record=display,
                    address_matched=exp.classification in {"exact_site_match", "strong_site_match", "possible_site_match"},
                    address_similarity_score=exp.scores.overall_confidence,
                    address_classification=exp.classification,
                    duplicacy_priority=cls_order.get(exp.classification, 6) + 1,
                    priority_label=label,
                    address_differences=list(exp.different_components),
                )
            )

        prioritized.append(
            {
                "record_id": exp.record_id,
                "sheet_name": exp.sheet_name,
                "row_number": exp.row_number,
                "match_source": (
                    "both"
                    if (exp.mobile_matched and exp.classification in {"exact_site_match", "strong_site_match", "possible_site_match"})
                    else ("mobile" if exp.classification == "mobile_only_match" else "address")
                ),
                "duplicacy_priority": cls_order.get(exp.classification, 6) + 1,
                "priority_label": label,
                "mobile_matched": exp.mobile_matched,
                "matched_mobile": exp.matched_mobile,
                "address_matched": exp.classification in {"exact_site_match", "strong_site_match", "possible_site_match"},
                "similarity_score": exp.scores.overall_confidence,
                "classification": exp.legacy_tier,
                "site_classification": exp.classification,
                "scores": exp.scores.to_dict(),
                "matching_components": comp_notes,
                "different_components": list(exp.different_components),
                "ambiguous_components": list(exp.ambiguous_components),
                "reason": exp.reason,
                "recommended_action": exp.recommended_action,
                "record": display,
            }
        )

    total_ms = (time.monotonic() - t0) * 1000.0
    diagnostics: dict[str, Any] = {
        "engine": "site_identity_v2",
        "normalized_address": parsed_query.normalized_address,
        "structured_query": parsed_query.to_dict(),
        "candidates_retrieved": len(candidates),
        "records_compared": len(candidates),
        "fallback_used": fallback_used,
        "retrieval_ms": round(retrieval_ms, 2),
        "elapsed_ms": int(round(total_ms)),
        "exact_or_strong_count": len(exact_or_strong),
        "possible_count": len(possible_sites),
        "nearby_different_property_count": len(nearby_diff),
        "mobile_only_count": len(mobile_only),
        "insufficient_info_count": len(insufficient),
        "mobile_match_count": mobile_hits,
        "high_priority_count": len(high_priority_matches),
    }

    # Separated decision logic: site identity drives blocking; mobile-only NEVER hard-blocks by default!
    if high_priority_matches:
        top = high_priority_matches[0]
        status = "high_priority_duplicate"
        blocked = config.block_on_strong_site or config.block_on_exact_site
        requires_review = not blocked
        summary = (
            f"Top Priority Site Duplicate: {len(high_priority_matches)} record(s) matched BOTH physical site "
            f"and mobile number (top confidence {top.similarity_score}%)."
        )
    elif exact_or_strong:
        top = exact_or_strong[0]
        is_exact = top.classification == "exact_site_match"
        status = "address_duplicate"
        blocked = config.block_on_exact_site if is_exact else config.block_on_strong_site
        requires_review = not blocked
        summary = (
            f"Likely same physical site detected ({len(exact_or_strong)} record(s), "
            f"top confidence {top.scores.overall_confidence}%)."
        )
    elif possible_sites:
        top = possible_sites[0]
        status = "possible_duplicate"
        blocked = False
        requires_review = True
        summary = (
            f"Possible site match found ({len(possible_sites)} record(s), "
            f"top confidence {top.scores.overall_confidence}%). Manual review required."
        )
    elif mobile_only:
        status = "mobile_only_match"
        blocked = config.block_on_mobile_only
        requires_review = any(e.classification == "insufficient_information" for e in explanations)
        summary = (
            f"Informational notice: Exact mobile match found on {len(mobile_only)} record(s) "
            f"at a different physical address. You may continue saving."
        )
    elif insufficient and has_valid_mobile and any(e.mobile_matched for e in insufficient):
        status = "possible_duplicate"
        blocked = False
        requires_review = True
        summary = "Mobile matches an existing record whose address is too incomplete to confirm site identity. Please review."
    else:
        status = "clear"
        blocked = False
        requires_review = False
        extra = f" ({len(nearby_diff)} nearby different property record(s) shown for context)" if nearby_diff else ""
        summary = f"No duplicate physical site found{extra}."

    logger.info(
        "site_dup_check status=%s cand=%d exact_strong=%d possible=%d nearby_diff=%d mob_only=%d ret_ms=%.2f total_ms=%.2f",
        status,
        len(candidates),
        len(exact_or_strong),
        len(possible_sites),
        len(nearby_diff),
        len(mobile_only),
        retrieval_ms,
        total_ms,
    )

    return {
        "status": status,
        "blocked": blocked,
        "requires_manual_review": requires_review,
        "summary": summary,
        "high_priority_matches": high_priority_matches,
        "mobile_matches": mobile_matches,
        "address_matches": address_matches,
        "weak_matches": weak_matches,
        "prioritized_matches": prioritized,
        "diagnostics": diagnostics,
    }
