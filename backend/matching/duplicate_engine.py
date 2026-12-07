"""Priority-based Duplicate Detection Engine & Clever-Variation Alerting."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from rapidfuzz import fuzz

from backend.config import (
    ADDRESS_POSSIBLE_THRESHOLD,
    ADDRESS_STRONG_THRESHOLD,
    CUSTOMER_SUSPICIOUS_THRESHOLD,
)
from backend.matching.address_matcher import AddressMatch, find_address_matches
from backend.matching.mobile_matcher import MobileMatch, find_mobile_matches
from backend.matching.normalizer import (
    normalize_customer_name,
    normalize_email,
)


@dataclass
class SuspiciousMatch:
    sheet_name: str
    row_number: int
    reason: str
    confidence: float
    record: dict[str, str]


@dataclass
class DuplicateCheckResult:
    status: str  # "clear" | "mobile_duplicate" | "address_duplicate" | "ownership_conflict" | "possible_duplicate"
    blocked: bool
    requires_manual_review: bool
    summary: str
    mobile_matches: list[MobileMatch] = field(default_factory=list)
    address_matches: list[AddressMatch] = field(default_factory=list)
    suspicious_matches: list[SuspiciousMatch] = field(default_factory=list)


def run_duplicate_detection(
    *,
    customer: str | None,
    address: str | None,
    mobile: str | None,
    email: str | None,
    sales_person: str | None,
    records: Iterable[dict],
    strong_threshold: float = ADDRESS_STRONG_THRESHOLD,
    possible_threshold: float = ADDRESS_POSSIBLE_THRESHOLD,
) -> DuplicateCheckResult:
    """Execute priority-based duplicate checks across all existing Excel records.

    Priority 1: Normalized 10-digit Mobile Number -> hard block if any match exists.
    Priority 2: Normalized Address + Sales Person:
      - Strong match (>=95%) + Same Sales Person -> Address Duplicate (hard block).
      - Strong match (>=95%) + Different Sales Person -> Area Ownership Conflict (manual review, do not silently insert).
    Smart Clever-Variation Alerting (when Priority 1 & Strong Priority 2 don't trigger):
      - Possible Address Match (85-94%)
      - Exact E-mail Match
      - High Customer Name similarity (>=88%) + shared city/locality
    """
    records_list = list(records)

    # PRIORITY 1: MOBILE NUMBER
    mobile_matches = find_mobile_matches(mobile, records_list)
    if mobile_matches:
        return DuplicateCheckResult(
            status="mobile_duplicate",
            blocked=True,
            requires_manual_review=False,
            summary=(
                f"Duplicate detected: Mobile number matches {len(mobile_matches)} "
                f"existing Excel record(s). Insertion is blocked."
            ),
            mobile_matches=mobile_matches,
        )

    # PRIORITY 2: ADDRESS + SALES PERSON
    address_matches = find_address_matches(
        address,
        sales_person,
        records_list,
        strong_threshold=strong_threshold,
        possible_threshold=possible_threshold,
    )

    strong_same_sp = [
        m for m in address_matches if m.classification == "strong" and m.same_sales_person
    ]
    strong_diff_sp = [
        m for m in address_matches if m.classification == "strong" and not m.same_sales_person
    ]
    possible_addr = [m for m in address_matches if m.classification == "possible"]

    if strong_same_sp:
        return DuplicateCheckResult(
            status="address_duplicate",
            blocked=True,
            requires_manual_review=False,
            summary=(
                f"Address duplicate detected: {len(strong_same_sp)} strong address match(es) "
                f"under the same Sales Person ({sales_person}). Insertion is blocked."
            ),
            address_matches=strong_same_sp + strong_diff_sp + possible_addr,
        )

    if strong_diff_sp:
        return DuplicateCheckResult(
            status="ownership_conflict",
            blocked=False,
            requires_manual_review=True,
            summary=(
                f"Area ownership conflict: Strong address match found under a different Sales Person "
                f"({strong_diff_sp[0].existing_sales_person} vs submitted {sales_person}). "
                f"Manual review is required before proceeding."
            ),
            address_matches=strong_diff_sp + possible_addr,
        )

    # SMART CLEVER-VARIATION CHECKS (Email, Possible 85-94% Address, Customer+City)
    suspicious: list[SuspiciousMatch] = []
    seen_keys: set[tuple[str, int]] = set()

    for m in possible_addr:
        key = (m.sheet_name, m.row_number)
        if key not in seen_keys:
            seen_keys.add(key)
            sp_note = "same salesperson" if m.same_sales_person else f"different salesperson ({m.existing_sales_person})"
            suspicious.append(
                SuspiciousMatch(
                    sheet_name=m.sheet_name,
                    row_number=m.row_number,
                    reason=f"Possible address match ({m.similarity_score}% similarity, {sp_note})",
                    confidence=m.similarity_score,
                    record=m.record,
                )
            )

    norm_email = normalize_email(email)
    norm_cust = normalize_customer_name(customer)
    addr_cities = set()
    if address_matches:
        pass
    from backend.matching.address_matcher import extract_address_components
    from backend.matching.normalizer import normalize_address

    new_comp = extract_address_components(normalize_address(address))
    addr_cities = new_comp.cities_states

    for rec in records_list:
        key = (rec["_sheet_name"], rec["_row_number"])
        # Exact Email match
        if norm_email:
            rec_email = rec.get("_norm_email", "")
            if rec_email and rec_email == norm_email:
                if key not in seen_keys:
                    seen_keys.add(key)
                    suspicious.append(
                        SuspiciousMatch(
                            sheet_name=rec["_sheet_name"],
                            row_number=rec["_row_number"],
                            reason=f"Exact E-mail match ({norm_email})",
                            confidence=99.0,
                            record=rec["_display"],
                        )
                    )
                continue

        # Customer Name + City/Locality clever-variation match
        if norm_cust and len(norm_cust) >= 4:
            rec_cust = rec.get("_norm_customer", "")
            if not rec_cust:
                continue
            name_sim = float(fuzz.token_sort_ratio(norm_cust, rec_cust))
            if name_sim >= CUSTOMER_SUSPICIOUS_THRESHOLD:
                rec_comp = rec.get("_addr_components")
                shared_city = bool(addr_cities and rec_comp and (addr_cities & rec_comp.cities_states))
                shared_loc = bool(
                    new_comp.locality_tokens
                    and rec_comp
                    and (new_comp.locality_tokens & rec_comp.locality_tokens)
                )
                if shared_city or shared_loc or name_sim >= 96.0:
                    if key not in seen_keys:
                        seen_keys.add(key)
                        where_note = "same city/locality" if (shared_city or shared_loc) else "very high name match"
                        suspicious.append(
                            SuspiciousMatch(
                                sheet_name=rec["_sheet_name"],
                                row_number=rec["_row_number"],
                                reason=f"Similar customer name ({round(name_sim, 1)}%, {where_note})",
                                confidence=round(name_sim, 1),
                                record=rec["_display"],
                            )
                        )

    if suspicious:
        suspicious.sort(key=lambda s: (-s.confidence, s.row_number))
        return DuplicateCheckResult(
            status="possible_duplicate",
            blocked=False,
            requires_manual_review=True,
            summary=(
                f"Potential duplicate variation flagged ({len(suspicious)} similar record(s) found). "
                f"Please verify before confirming insertion."
            ),
            address_matches=possible_addr,
            suspicious_matches=suspicious[:25],
        )

    return DuplicateCheckResult(
        status="clear",
        blocked=False,
        requires_manual_review=False,
        summary="No duplicate or ownership conflict detected.",
    )
