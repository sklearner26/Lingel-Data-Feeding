"""Address-only similarity and duplicate detection engine with multi-bucket in-memory indexing."""

from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable

from rapidfuzz import fuzz, process

from backend.config import (
    ADDRESS_POSSIBLE_THRESHOLD,
    ADDRESS_STRONG_THRESHOLD,
    ADDRESS_WEAK_THRESHOLD,
)
from backend.matching.address_matcher import (
    CITY_AND_STATE_TOKENS,
    GENERIC_ADDRESS_TOKENS,
    STATE_TOKENS,
    AddressComponents,
    AddressMatch,
    extract_address_components,
    find_address_matches,
)
from backend.matching.mobile_matcher import MobileMatch
from backend.matching.normalizer import normalize_address

logger = logging.getLogger("smart_quotation.duplicate")


class RecordIndex:
    """In-memory multi-bucket normalized index for fast ~18.5k–24k-row address retrieval."""

    def __init__(self, records: list[dict]) -> None:
        self.records = records
        self.house_index: dict[str, list[dict]] = defaultdict(list)
        self.digit_index: dict[str, list[dict]] = defaultdict(list)
        self.sector_index: dict[str, list[dict]] = defaultdict(list)
        self.block_index: dict[str, list[dict]] = defaultdict(list)
        self.road_index: dict[str, list[dict]] = defaultdict(list)
        self.tower_index: dict[str, list[dict]] = defaultdict(list)
        self.city_index: dict[str, list[dict]] = defaultdict(list)
        self.locality_index: dict[str, list[dict]] = defaultdict(list)
        self.pin_index: dict[str, list[dict]] = defaultdict(list)
        self.token_index: dict[str, list[dict]] = defaultdict(list)

        for rec in records:
            norm_addr = rec.get("_norm_address") or normalize_address(rec.get("Address"))
            if not norm_addr:
                continue
            comp: AddressComponents | None = rec.get("_addr_components")
            if comp is None:
                comp = extract_address_components(norm_addr)

            for h in comp.property_numbers:
                self.house_index[h].append(rec)
                for dig in re.findall(r"\d+", h):
                    if len(dig) >= 2:
                        self.digit_index[dig].append(rec)
            for s in comp.sectors | comp.phases:
                self.sector_index[s].append(rec)
            for b in comp.blocks:
                self.block_index[b].append(rec)
            for rd in comp.roads:
                self.road_index[rd].append(rec)
            for tw in comp.buildings_towers:
                self.tower_index[tw].append(rec)
            for c in comp.cities:
                self.city_index[c].append(rec)
            for p in comp.pins:
                self.pin_index[p].append(rec)
            for loc in comp.locality_tokens:
                self.locality_index[loc].append(rec)
            for tok in set(norm_addr.split()):
                if len(tok) >= 3 and tok not in STATE_TOKENS and tok not in GENERIC_ADDRESS_TOKENS:
                    self.token_index[tok].append(rec)

        self._locality_keys = list(self.locality_index.keys())
        self._city_keys = list(self.city_index.keys())
        self._token_keys = list(self.token_index.keys())

    def address_candidates(self, norm_new: str, comp_new: AddressComponents) -> list[dict]:
        """Retrieve candidate union across all relevant address component buckets."""
        seen_ids: set[int] = set()
        out: list[dict] = []

        def _add_bucket(bucket: list[dict] | None) -> None:
            if not bucket:
                return
            for rec in bucket:
                rid = id(rec)
                if rid not in seen_ids:
                    seen_ids.add(rid)
                    out.append(rec)

        # Always collect from all applicable specific component buckets (never rely on just 1 bucket)
        for h in comp_new.property_numbers:
            _add_bucket(self.house_index.get(h))
            for dig in re.findall(r"\d+", h):
                if len(dig) >= 2:
                    _add_bucket(self.digit_index.get(dig))
        for s in comp_new.sectors | comp_new.phases:
            _add_bucket(self.sector_index.get(s))
        for b in comp_new.blocks:
            _add_bucket(self.block_index.get(b))
        for rd in comp_new.roads:
            _add_bucket(self.road_index.get(rd))
        for tw in comp_new.buildings_towers:
            _add_bucket(self.tower_index.get(tw))
        for p in comp_new.pins:
            _add_bucket(self.pin_index.get(p))
        for loc in comp_new.locality_tokens:
            _add_bucket(self.locality_index.get(loc))

        # Meaningful raw non-generic tokens (helps catch misparsed/unusual address forms)
        raw_tokens = [
            t for t in norm_new.split()
            if len(t) >= 4 and t not in STATE_TOKENS and t not in GENERIC_ADDRESS_TOKENS and t not in CITY_AND_STATE_TOKENS
        ]
        for tok in raw_tokens:
            _add_bucket(self.token_index.get(tok))

        # Fuzzy locality & joined-word candidate lookup
        if self._locality_keys:
            probe_tokens = set(comp_new.locality_tokens) | set(raw_tokens)
            toks = [t for t in norm_new.split() if len(t) > 1]
            for i in range(len(toks) - 1):
                joined = toks[i] + toks[i + 1]
                if len(joined) >= 5:
                    probe_tokens.add(joined)
            for pt in probe_tokens:
                if len(pt) < 4:
                    continue
                for match_key, _, _ in process.extract(
                    pt, self._locality_keys, scorer=fuzz.ratio, score_cutoff=78.0, limit=10
                ):
                    _add_bucket(self.locality_index.get(match_key))

        # Include city bucket for broad/city-only searches or when narrow buckets produced sparse hits
        if not comp_new.has_specific_components or len(out) < 25:
            for c in comp_new.cities:
                _add_bucket(self.city_index.get(c))
            if self._city_keys:
                for pt in comp_new.locality_tokens | comp_new.cities:
                    if len(pt) >= 4:
                        for match_key, _, _ in process.extract(
                            pt, self._city_keys, scorer=fuzz.ratio, score_cutoff=80.0, limit=4
                        ):
                            _add_bucket(self.city_index.get(match_key))

        return out


@dataclass
class SuspiciousMatch:
    sheet_name: str
    row_number: int
    reason: str
    confidence: float
    record: dict[str, str]


@dataclass
class DuplicateCheckResult:
    status: str  # "clear" | "address_duplicate" | "possible_duplicate"
    blocked: bool
    requires_manual_review: bool
    summary: str
    mobile_matches: list[MobileMatch] = field(default_factory=list)
    address_matches: list[AddressMatch] = field(default_factory=list)
    weak_matches: list[AddressMatch] = field(default_factory=list)
    suspicious_matches: list[SuspiciousMatch] = field(default_factory=list)
    diagnostics: dict[str, Any] = field(default_factory=dict)


def run_duplicate_detection(
    *,
    customer: str | None = None,
    address: str | None = None,
    mobile: str | None = None,
    email: str | None = None,
    sales_person: str | None = None,
    records: Iterable[dict] = (),
    strong_threshold: float = ADDRESS_STRONG_THRESHOLD,
    possible_threshold: float = ADDRESS_POSSIBLE_THRESHOLD,
    weak_threshold: float = ADDRESS_WEAK_THRESHOLD,
    record_index: RecordIndex | None = None,
) -> DuplicateCheckResult:
    """Execute address-only similarity matching across existing quotation records.

    Only the Address field is used for matching, scoring, and ranking.
    All other quotation fields (Customer, Mob. No., E-mail, Sales Person, Dealer,
    Offer No., Remarks, Date) are returned strictly as display record details.
    """
    del customer, mobile, email, sales_person  # Strictly address-only matching.
    t0 = time.monotonic()
    records_list = records if isinstance(records, list) else list(records)

    norm_new = normalize_address(address)
    if not norm_new:
        return DuplicateCheckResult(
            status="clear",
            blocked=False,
            requires_manual_review=False,
            summary="No address provided for similarity check.",
            diagnostics={
                "normalized_address": "",
                "candidates_retrieved": 0,
                "fallback_used": False,
                "records_compared": 0,
                "top_scores": [],
            },
        )

    comp_new = extract_address_components(norm_new)
    candidate_records = (
        record_index.address_candidates(norm_new, comp_new)
        if record_index is not None
        else None
    )

    diag: dict[str, Any] = {}
    all_matches = find_address_matches(
        address,
        records=records_list,
        strong_threshold=strong_threshold,
        possible_threshold=possible_threshold,
        weak_threshold=weak_threshold,
        candidate_records=candidate_records,
        include_weak=True,
        candidate_fallback=True,
        diagnostics_out=diag,
    )

    strong_matches = [m for m in all_matches if m.classification == "strong"]
    possible_matches = [m for m in all_matches if m.classification == "possible"]
    weak_matches = [m for m in all_matches if m.classification == "weak"]

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    diag["elapsed_ms"] = elapsed_ms
    diag["strong_count"] = len(strong_matches)
    diag["possible_count"] = len(possible_matches)
    diag["weak_count"] = len(weak_matches)

    if strong_matches:
        top = strong_matches[0]
        logger.info(
            "duplicate_check status=address_duplicate norm=%r candidates=%s fallback=%s compared=%s strong=%d possible=%d weak=%d top=%.1f ms=%d",
            diag.get("normalized_address", norm_new),
            diag.get("candidates_retrieved"),
            diag.get("fallback_used"),
            diag.get("records_compared"),
            len(strong_matches),
            len(possible_matches),
            len(weak_matches),
            top.similarity_score,
            elapsed_ms,
        )
        return DuplicateCheckResult(
            status="address_duplicate",
            blocked=True,
            requires_manual_review=False,
            summary=(
                f"Strong address match detected ({len(strong_matches)} matching record(s), "
                f"top similarity {top.similarity_score}%). Insertion is blocked."
            ),
            address_matches=strong_matches + possible_matches,
            weak_matches=weak_matches[:15],
            diagnostics=diag,
        )

    if possible_matches:
        top = possible_matches[0]
        suspicious = [
            SuspiciousMatch(
                sheet_name=m.sheet_name,
                row_number=m.row_number,
                reason=f"Possible address match ({m.similarity_score}% similarity)",
                confidence=m.similarity_score,
                record=m.record,
            )
            for m in possible_matches[:25]
        ]
        logger.info(
            "duplicate_check status=possible_duplicate norm=%r candidates=%s fallback=%s compared=%s possible=%d weak=%d top=%.1f ms=%d",
            diag.get("normalized_address", norm_new),
            diag.get("candidates_retrieved"),
            diag.get("fallback_used"),
            diag.get("records_compared"),
            len(possible_matches),
            len(weak_matches),
            top.similarity_score,
            elapsed_ms,
        )
        return DuplicateCheckResult(
            status="possible_duplicate",
            blocked=False,
            requires_manual_review=True,
            summary=(
                f"Possible address match found ({len(possible_matches)} record(s), "
                f"top similarity {top.similarity_score}%). Please verify before inserting."
            ),
            address_matches=possible_matches,
            weak_matches=weak_matches[:15],
            suspicious_matches=suspicious,
            diagnostics=diag,
        )

    logger.info(
        "duplicate_check status=clear norm=%r candidates=%s fallback=%s compared=%s weak=%d ms=%d",
        diag.get("normalized_address", norm_new),
        diag.get("candidates_retrieved"),
        diag.get("fallback_used"),
        diag.get("records_compared"),
        len(weak_matches),
        elapsed_ms,
    )
    return DuplicateCheckResult(
        status="clear",
        blocked=False,
        requires_manual_review=False,
        summary=(
            f"No strong or possible duplicate address found ({len(weak_matches)} broad/weak locality match(es))."
            if weak_matches
            else "No similar address found."
        ),
        weak_matches=weak_matches[:15],
        diagnostics=diag,
    )
