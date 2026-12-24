"""Business classification, human-readable explanations, and recommended actions."""

from __future__ import annotations

from backend.matching.engine_config import DEFAULT_ENGINE_CONFIG, EngineConfig
from backend.matching.schemas import (
    ComponentScores,
    MatchExplanation,
    PropertyIdentityResult,
    RecommendedAction,
    SiteClassification,
    StructuredAddress,
)
from backend.matching.similarity_engine import SimilaritySignals

_CLASSIFICATION_TO_LEGACY_TIER: dict[SiteClassification, str] = {
    "exact_site_match": "strong",
    "strong_site_match": "strong",
    "possible_site_match": "possible",
    "same_locality_different_property": "weak",
    "mobile_only_match": "no_match",
    "insufficient_information": "weak",
    "no_match": "no_match",
}


def classify_site_match(
    addr_new: StructuredAddress,
    addr_existing: StructuredAddress,
    prop: PropertyIdentityResult,
    sig: SimilaritySignals,
    scores: ComponentScores,
    *,
    sheet_name: str,
    row_number: int,
    mobile_matched: bool = False,
    matched_mobile: str = "",
    config: EngineConfig = DEFAULT_ENGINE_CONFIG,
) -> MatchExplanation:
    """Classify two addresses into one of 7 business classifications with full explanation."""
    matched = list(prop.matched_identifiers) + list(sig.matched_components)
    different = list(prop.conflicting_identifiers) + list(sig.different_components)
    ambiguous = sorted(set(prop.ambiguous_notes + addr_new.ambiguous_components + addr_existing.ambiguous_components))

    classification: SiteClassification = "no_match"
    action: RecommendedAction = "allow_save"
    reason = "Insufficient matching evidence to link these two addresses."

    # 1. Hard city conflict
    if sig.city_status == "conflict":
        if mobile_matched:
            classification = "mobile_only_match"
            action = "informational_warning"
            reason = "Same mobile number, but addresses are in different cities (different physical site)."
        else:
            classification = "no_match"
            action = "allow_save"
            reason = "Addresses are in different cities."

    # 2. Insufficient information (e.g. city-only / blank specific components)
    elif not addr_new.has_specific_components or not addr_existing.has_specific_components:
        if sig.city_status == "match":
            classification = "insufficient_information"
            action = "manual_review" if mobile_matched else "allow_save_with_warning"
            reason = "Shared city only; one or both addresses lack property/locality details."
        elif mobile_matched:
            classification = "mobile_only_match"
            action = "informational_warning"
            reason = "Same mobile number, but address is too incomplete to confirm the site."
        else:
            classification = "no_match"
            action = "allow_save"
            reason = "Address does not contain enough details for site matching."

    # 3. Same property identifier + clean geography
    elif (
        prop.status == "exact_same"
        and not sig.has_geo_conflict
        and sig.locality_status != "conflict"
        and sig.block_status != "conflict"
        and scores.overall_confidence >= config.exact_site_threshold
    ):
        classification = "exact_site_match"
        action = "block_or_explicit_confirm"
        reason = "Exact same property identifier and matching geographical details after normalization."

    elif (
        prop.status == "exact_same"
        and not sig.has_geo_conflict
        and sig.locality_status != "conflict"
        and sig.block_status != "conflict"
        and scores.overall_confidence >= config.strong_threshold
    ):
        classification = "strong_site_match"
        action = "manual_confirmation"
        reason = "Same property identifier with strong geographical match (likely same physical site)."

    # 4. Different property identifier in same locality/sector -> separate nearby property, NOT duplicate
    elif prop.status == "different":
        same_area = sig.city_status != "conflict" and sig.locality_status != "conflict" and (
            sig.locality_status == "match" or sig.sector_status == "match" or (sig.city_status == "match" and sig.phase_status == "match")
        )
        if same_area:
            classification = "same_locality_different_property"
            action = "informational_warning" if mobile_matched else "allow_save"
            reason = (
                "Same locality, but different property identifier"
                + (" (same mobile number — verify if new site for existing customer)." if mobile_matched else " — nearby property, not an automatic duplicate.")
            )
        elif mobile_matched:
            classification = "mobile_only_match"
            action = "informational_warning"
            reason = "Same mobile number, but different property/address (likely another project)."
        else:
            classification = "no_match"
            action = "allow_save"
            reason = "Different property identifier and insufficient shared geography."

    # 5. Ambiguous property identifier (e.g. A-254 vs 254, house vs plot) — ONLY when locality/block/city don't conflict!
    elif (
        prop.status == "ambiguous"
        and not sig.has_geo_conflict
        and sig.locality_status != "conflict"
        and sig.block_status != "conflict"
        and sig.city_status != "conflict"
    ):
        classification = "possible_site_match"
        action = "manual_review"
        reason = "Geography matches, but property identifier is ambiguous and requires manual verification."

    # 6. Possible site match (missing property ID on one side, locality/sector/road fallback without city, or strong text+geo)
    elif (
        scores.overall_confidence >= config.possible_threshold
        and not sig.has_geo_conflict
        and sig.locality_status != "conflict"
    ) or (
        prop.status in {"missing_one", "missing_both"}
        and sig.city_status != "conflict"
        and sig.locality_status != "conflict"
        and (
            sig.locality_status == "match"
            or sig.sector_status == "match"
            or sig.road_status == "match"
            or (sig.city_status == "match" and sig.phase_status == "match")
        )
        and not sig.has_geo_conflict
    ):
        classification = "possible_site_match"
        action = "manual_review"
        if prop.status == "missing_one":
            reason = "Matching area/city, but property identifier is missing on one address — please verify."
        elif prop.status == "missing_both":
            reason = "Matching sector/locality and city, but both addresses lack a property identifier — please verify."
        else:
            reason = "Significant address similarity detected; manual review recommended."

    # 7. Exact mobile match with unrelated/conflicting address
    elif mobile_matched:
        classification = "mobile_only_match"
        action = "informational_warning"
        reason = "Exact mobile number match, but address does not establish the same physical site."

    # 8. Unrelated localities
    elif sig.locality_status == "conflict":
        classification = "no_match"
        action = "allow_save"
        reason = "Different localities."

    legacy_tier = _CLASSIFICATION_TO_LEGACY_TIER[classification]
    if classification == "same_locality_different_property":
        legacy_tier = "weak"

    return MatchExplanation(
        record_id=f"{sheet_name}:{row_number}",
        sheet_name=sheet_name,
        row_number=row_number,
        existing_address=addr_existing.original_address,
        entered_address=addr_new.original_address,
        classification=classification,
        legacy_tier=legacy_tier,
        scores=scores,
        matched_components=sorted(set(matched)),
        different_components=sorted(set(different)),
        ambiguous_components=ambiguous,
        reason=reason,
        recommended_action=action,
        mobile_matched=mobile_matched,
        matched_mobile=matched_mobile,
    )
