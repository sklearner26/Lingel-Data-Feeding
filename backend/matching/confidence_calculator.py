"""Explainable multi-component confidence calculator."""

from __future__ import annotations

from backend.matching.engine_config import DEFAULT_ENGINE_CONFIG, EngineConfig
from backend.matching.schemas import ComponentScores, PropertyIdentityResult
from backend.matching.similarity_engine import SimilaritySignals


def calculate_component_scores(
    prop: PropertyIdentityResult,
    sig: SimilaritySignals,
    *,
    config: EngineConfig = DEFAULT_ENGINE_CONFIG,
) -> ComponentScores:
    """Calculate separate, explainable scores and conflict-guarded overall confidence."""
    if sig.is_exact_normalized and prop.status == "exact_same" and not sig.has_geo_conflict:
        return ComponentScores(
            text_similarity=100.0,
            property_identity=100.0,
            geographic_similarity=100.0,
            address_completeness=sig.completeness,
            overall_confidence=100.0,
            phonetic_support=0.0,
            locality_similarity=100.0 if sig.locality_status == "match" else sig.locality_similarity,
            geographic_relevance=100.0,
            geo_depth=sig.geo_depth,
        )

    weighted = (
        config.weight_text * sig.text_similarity
        + config.weight_property * prop.score
        + config.weight_geo * sig.geo_similarity
        + config.weight_completeness * sig.completeness
    )

    # Bounded phonetic supporting adjustment (never enough alone to create a site match)
    phon_bonus = min(config.phonetic_boost_cap, sig.phonetic_support * 0.05)
    overall = weighted + phon_bonus

    # Strong positive evidence boost when property identity AND key geography match with zero conflicts
    if (
        prop.status == "exact_same"
        and not sig.has_geo_conflict
        and sig.city_status in {"match", "missing_both"}
        and sig.locality_status in {"match", "missing_both", "missing_one"}
        and sig.sector_status in {"match", "missing_both"}
        and sig.phase_status in {"match", "missing_both"}
        and sig.block_status in {"match", "missing_both"}
        and sig.pin_status in {"match", "missing_both"}
    ):
        overall = max(overall, min(99.5, 0.30 * sig.text_similarity + 0.70 * sig.geo_similarity))

    # Strict conflict guards: high text similarity NEVER overrides hard conflicts
    if sig.city_status == "conflict":
        overall = min(overall, 35.0)
    elif prop.status == "different":
        # Natural hierarchical scoring for nearby different properties (no hard 64.0 tie-floor!)
        same_area = sig.city_status != "conflict" and sig.locality_status != "conflict" and (
            sig.locality_status == "match" or sig.sector_status == "match" or (sig.city_status == "match" and sig.phase_status == "match")
        )
        if same_area:
            geo_base = 0.60 * sig.geographic_relevance + 0.25 * sig.text_similarity
            if sig.sector_status == "match" or sig.phase_status == "match":
                overall = min(74.0, geo_base)
            elif sig.block_status == "match":
                overall = min(68.0, geo_base)
            else:
                overall = min(62.0, geo_base)
        else:
            overall = min(overall, 42.0)
    elif sig.sector_status == "conflict" or sig.phase_status == "conflict":
        overall = min(overall, 58.0)
    elif sig.block_status == "conflict":
        overall = min(overall, 72.0)
    elif sig.pin_status == "conflict":
        overall = min(overall, 78.0)
    elif sig.pin_status == "missing_one":
        overall = min(overall, 93.5)
    elif sig.locality_status == "conflict":
        overall = min(overall, 38.0)
    elif prop.status == "ambiguous":
        overall = min(overall, 88.0)
    elif prop.status in {"missing_one", "missing_both"}:
        # Missing property ID on one/both sides (including locality-only queries): cap in possible review range, never exact
        if sig.city_status != "conflict" and sig.locality_status != "conflict" and (
            sig.locality_status == "match" or sig.sector_status == "match" or sig.road_status == "match"
        ):
            base = 0.65 * sig.geographic_relevance + 0.35 * sig.text_similarity
            overall = min(max(base, 58.0 if sig.city_status == "missing_one" else 74.0), 90.0)
        else:
            overall = min(overall, 78.0)

    overall = round(max(0.0, min(100.0, overall)), 1)
    return ComponentScores(
        text_similarity=sig.text_similarity,
        property_identity=prop.score,
        geographic_similarity=sig.geo_similarity,
        address_completeness=sig.completeness,
        overall_confidence=overall,
        phonetic_support=sig.phonetic_support,
        locality_similarity=sig.locality_similarity,
        geographic_relevance=sig.geographic_relevance,
        geo_depth=sig.geo_depth,
    )
