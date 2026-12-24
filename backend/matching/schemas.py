"""Structured schemas for the upgraded physical-site address matching engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

SiteClassification = Literal[
    "exact_site_match",
    "strong_site_match",
    "possible_site_match",
    "same_locality_different_property",
    "mobile_only_match",
    "insufficient_information",
    "no_match",
]

RecommendedAction = Literal[
    "block_or_explicit_confirm",
    "manual_confirmation",
    "manual_review",
    "allow_save",
    "informational_warning",
    "allow_save_with_warning",
]

CorrectionConfidence = Literal["high", "medium", "low"]


@dataclass
class SpellingCorrection:
    original: str
    corrected: str
    confidence: CorrectionConfidence
    score: float
    method: str  # "alias" | "fuzzy" | "phonetic"


@dataclass
class PropertyIdentifiers:
    house_number: list[str] = field(default_factory=list)
    plot_number: list[str] = field(default_factory=list)
    flat_number: list[str] = field(default_factory=list)
    building_number: list[str] = field(default_factory=list)

    def all_values(self) -> set[str]:
        return set(
            self.house_number
            + self.plot_number
            + self.flat_number
            + self.building_number
        )

    def typed_values(self) -> dict[str, set[str]]:
        return {
            "house_number": set(self.house_number),
            "plot_number": set(self.plot_number),
            "flat_number": set(self.flat_number),
            "building_number": set(self.building_number),
        }

    def has_any(self) -> bool:
        return bool(
            self.house_number
            or self.plot_number
            or self.flat_number
            or self.building_number
        )

    def to_dict(self) -> dict[str, list[str]]:
        return {
            "house_number": list(self.house_number),
            "plot_number": list(self.plot_number),
            "flat_number": list(self.flat_number),
            "building_number": list(self.building_number),
        }


@dataclass
class StructuredAddress:
    original_address: str
    normalized_address: str
    property_identifiers: PropertyIdentifiers = field(default_factory=PropertyIdentifiers)
    floors: list[str] = field(default_factory=list)
    block: list[str] = field(default_factory=list)
    sector: list[str] = field(default_factory=list)
    phase: list[str] = field(default_factory=list)
    road: list[str] = field(default_factory=list)
    locality: list[str] = field(default_factory=list)
    landmark: list[str] = field(default_factory=list)
    city: str = ""
    cities: list[str] = field(default_factory=list)
    district: str = ""
    state: str = ""
    pincode: str = ""
    country: str = "India"
    correction_applied: list[SpellingCorrection] = field(default_factory=list)
    ambiguous_components: list[str] = field(default_factory=list)
    extraction_confidence: float = 0.0

    @property
    def has_specific_components(self) -> bool:
        return bool(
            self.property_identifiers.has_any()
            or self.block
            or self.sector
            or self.phase
            or self.road
            or self.locality
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "original_address": self.original_address,
            "normalized_address": self.normalized_address,
            "property_identifiers": self.property_identifiers.to_dict(),
            "floors": list(self.floors),
            "block": list(self.block),
            "sector": list(self.sector),
            "phase": list(self.phase),
            "road": list(self.road),
            "locality": list(self.locality),
            "landmark": list(self.landmark),
            "city": self.city,
            "district": self.district,
            "state": self.state,
            "pincode": self.pincode,
            "country": self.country,
            "correction_applied": [
                {
                    "original": c.original,
                    "corrected": c.corrected,
                    "confidence": c.confidence,
                    "score": round(c.score, 1),
                    "method": c.method,
                }
                for c in self.correction_applied
            ],
            "ambiguous_components": list(self.ambiguous_components),
            "extraction_confidence": round(self.extraction_confidence, 2),
        }


@dataclass
class PropertyIdentityResult:
    status: str  # "exact_same" | "ambiguous" | "different" | "missing_one" | "missing_both"
    score: float
    matched_identifiers: list[str] = field(default_factory=list)
    conflicting_identifiers: list[str] = field(default_factory=list)
    ambiguous_notes: list[str] = field(default_factory=list)


@dataclass
class ComponentScores:
    text_similarity: float
    property_identity: float
    geographic_similarity: float
    address_completeness: float
    overall_confidence: float
    phonetic_support: float = 0.0
    locality_similarity: float = 0.0
    geographic_relevance: float = 0.0
    geo_depth: int = 0

    def to_dict(self) -> dict[str, float]:
        return {
            "text_similarity": round(self.text_similarity, 1),
            "property_identity": round(self.property_identity, 1),
            "locality_similarity": round(self.locality_similarity, 1),
            "geographic_similarity": round(self.geographic_similarity, 1),
            "geographic_relevance": round(self.geographic_relevance, 1),
            "address_completeness": round(self.address_completeness, 1),
            "overall_confidence": round(self.overall_confidence, 1),
            "phonetic_support": round(self.phonetic_support, 1),
            "geo_depth": self.geo_depth,
        }


@dataclass
class MatchExplanation:
    record_id: str
    sheet_name: str
    row_number: int
    existing_address: str
    entered_address: str
    classification: SiteClassification
    legacy_tier: str  # "strong" | "possible" | "weak" | "related" | "no_match"
    scores: ComponentScores
    matched_components: list[str] = field(default_factory=list)
    different_components: list[str] = field(default_factory=list)
    ambiguous_components: list[str] = field(default_factory=list)
    reason: str = ""
    recommended_action: RecommendedAction = "allow_save"
    mobile_matched: bool = False
    matched_mobile: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "sheet_name": self.sheet_name,
            "row_number": self.row_number,
            "existing_address": self.existing_address,
            "entered_address": self.entered_address,
            "classification": self.classification,
            "scores": self.scores.to_dict(),
            "matched_components": list(self.matched_components),
            "different_components": list(self.different_components),
            "ambiguous_components": list(self.ambiguous_components),
            "reason": self.reason,
            "recommended_action": self.recommended_action,
            "mobile_matched": self.mobile_matched,
            "matched_mobile": self.matched_mobile,
        }
