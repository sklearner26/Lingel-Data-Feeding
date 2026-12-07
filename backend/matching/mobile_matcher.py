"""Priority 1: Exact normalized 10-digit mobile number matching."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from backend.matching.normalizer import normalize_mobile_candidates, normalize_single_mobile


@dataclass
class MobileMatch:
    sheet_name: str
    row_number: int
    matched_mobile: str
    record: dict[str, str]


def find_mobile_matches(
    new_mobile: str | None,
    records: Iterable[dict],
) -> list[MobileMatch]:
    """Compare normalized 10-digit mobile against every existing record.

    Never uses fuzzy matching. Returns every matching row across all scanned sheets.
    """
    target = normalize_single_mobile(new_mobile)
    if len(target) != 10 or not target.isdigit():
        return []

    matches: list[MobileMatch] = []
    for rec in records:
        existing_raw = rec.get("Mob. No.")
        candidates = normalize_mobile_candidates(existing_raw)
        if target in candidates:
            matches.append(
                MobileMatch(
                    sheet_name=rec["_sheet_name"],
                    row_number=rec["_row_number"],
                    matched_mobile=target,
                    record=rec["_display"],
                )
            )
    return matches
