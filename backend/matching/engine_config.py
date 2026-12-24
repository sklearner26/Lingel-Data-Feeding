"""Configuration for the upgraded physical-site address matching engine."""

from __future__ import annotations

import os
from dataclasses import dataclass

from backend.config import (
    ADDRESS_POSSIBLE_THRESHOLD,
    ADDRESS_STRONG_THRESHOLD,
    ADDRESS_WEAK_THRESHOLD,
    USE_NEW_ADDRESS_ENGINE,
)


@dataclass(frozen=True)
class EngineConfig:
    use_new_engine: bool = USE_NEW_ADDRESS_ENGINE

    # Classification thresholds (aligned with legacy config defaults)
    exact_site_threshold: float = float(os.getenv("ADDRESS_EXACT_THRESHOLD", "98.0"))
    strong_threshold: float = ADDRESS_STRONG_THRESHOLD
    possible_threshold: float = ADDRESS_POSSIBLE_THRESHOLD
    weak_threshold: float = ADDRESS_WEAK_THRESHOLD

    # Spelling correction confidence bands
    spelling_high_confidence: float = 91.0
    spelling_medium_confidence: float = 82.0

    # RapidFuzz primary + jellyfish phonetic supporting weights
    fuzzy_token_threshold: float = 84.0
    phonetic_boost_cap: float = 6.0  # Phonetic matching alone can never confirm a site

    # Component weights for overall duplicate confidence
    weight_text: float = 0.25
    weight_property: float = 0.35
    weight_geo: float = 0.32
    weight_completeness: float = 0.08

    # Candidate retrieval pruning
    max_city_fallback_candidates: int = 400
    locality_fuzzy_cutoff: float = 80.0
    locality_fuzzy_limit: int = 8

    # Decision policies
    block_on_exact_site: bool = os.getenv("BLOCK_ON_EXACT_SITE", "true").strip().lower() in {"1", "true", "yes", "on"}
    block_on_strong_site: bool = os.getenv("BLOCK_ON_STRONG_SITE", "true").strip().lower() in {"1", "true", "yes", "on"}
    block_on_mobile_only: bool = os.getenv("BLOCK_ON_MOBILE_ONLY", "false").strip().lower() in {"1", "true", "yes", "on"}


DEFAULT_ENGINE_CONFIG = EngineConfig()
