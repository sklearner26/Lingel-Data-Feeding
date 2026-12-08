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
    mobile_index: dict[str, list[dict]] | None = None,
) -> list[MobileMatch]:
    """Compare normalized 10-digit mobile against every existing record.

    Never uses fuzzy matching. Uses an O(1) mobile index when provided or precomputed
    '_mobile_candidates' on each record. Returns every matching row across scanned sheets.
    """
    target = normalize_single_mobile(new_mobile)
    if len(target) != 10 or not target.isdigit():
        return []

    candidate_records = mobile_index.get(target, []) if mobile_index is not None else records
    matches: list[MobileMatch] = []
    for rec in candidate_records:
        candidates = rec.get("_mobile_candidates")
        if candidates is None:
            candidates = normalize_mobile_candidates(rec.get("Mob. No."))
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
