"""Priority 1: Exact normalized 10-digit mobile number matching."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from backend.matching.normalizer import normalize_mobile_candidates, normalize_single_mobile


@dataclass
class MobileMatch:
    sheet_name: str
    row_number: int
    matched_mobile: str
    record: dict[str, str]
    address_matched: bool = False
    address_similarity_score: float = 0.0
    address_classification: str = "no_match"
    duplicacy_priority: int = 2
    priority_label: str = "Mobile Exact Match"
    address_differences: list[str] = field(default_factory=list)


def find_mobile_matches(
    new_mobile: str | None,
    records: Iterable[dict],
    mobile_index: dict[str, list[dict]] | None = None,
) -> list[MobileMatch]:
    """Find exact normalized 10-digit mobile matches without fuzzy matching."""

    target = normalize_single_mobile(new_mobile)

    if len(target) != 10 or not target.isdigit():
        return []

    # Use the index when available; otherwise scan records.
    candidate_records = (
        mobile_index.get(target, [])
        if mobile_index is not None
        else records
    )

    matches: list[MobileMatch] = []
    seen: set[tuple[str, int]] = set()

    for rec in candidate_records:
        candidates = rec.get("_mobile_candidates")

        if candidates is None:
            candidates = normalize_mobile_candidates(
                rec.get("Mob. No.")
            )

        if target not in candidates:
            continue

        sheet_name = rec["_sheet_name"]
        row_number = rec["_row_number"]

        # Prevent duplicate results for the same sheet row.
        key = (sheet_name, row_number)

        if key in seen:
            continue

        seen.add(key)

        matches.append(
            MobileMatch(
                sheet_name=sheet_name,
                row_number=row_number,
                matched_mobile=target,
                record=rec["_display"],
            )
        )

    return matches


def prioritize_mobile_matches(
    mobile_matches: list[MobileMatch],
    address_matches_by_key: dict[tuple[str, int], tuple[float, str]],
) -> list[MobileMatch]:
    """Prioritize exact mobile matches so rows also matching address come at the very top."""
    for m in mobile_matches:
        key = (m.sheet_name, m.row_number)
        addr_info = address_matches_by_key.get(key)
        if addr_info is not None:
            score, classification = addr_info
            m.address_matched = True
            m.address_similarity_score = score
            m.address_classification = classification
            m.duplicacy_priority = 1
            m.priority_label = "Top Priority: Mobile Exact + Address Match"
        else:
            m.address_matched = False
            m.address_similarity_score = 0.0
            m.address_classification = "no_match"
            m.duplicacy_priority = 2
            m.priority_label = "Mobile Exact Match"

    tier_order = {"strong": 0, "possible": 1, "weak": 2, "no_match": 3}
    mobile_matches.sort(
        key=lambda m: (
            m.duplicacy_priority,
            tier_order.get(m.address_classification, 3),
            -m.address_similarity_score,
            m.row_number,
        )
    )
    return mobile_matches