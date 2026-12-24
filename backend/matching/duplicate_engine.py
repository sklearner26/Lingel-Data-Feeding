"""Combined Mobile + Address duplicate detection engine with multi-bucket in-memory indexing."""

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
    USE_NEW_ADDRESS_ENGINE,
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
from backend.matching.candidate_retriever import MultiBucketCandidateRetriever
from backend.matching.engine_config import DEFAULT_ENGINE_CONFIG, EngineConfig
from backend.matching.mobile_matcher import MobileMatch, find_mobile_matches, prioritize_mobile_matches
from backend.matching.normalizer import normalize_address, normalize_mobile_candidates, normalize_single_mobile
from backend.matching.site_duplicate_engine import run_site_duplicate_detection

logger = logging.getLogger("smart_quotation.duplicate")


class RecordIndex:
    """In-memory multi-bucket normalized index for fast ~18.5k–24k-row mobile + address retrieval."""

    def __init__(self, records: list[dict]) -> None:
        self.records = records
        self.mobile_index: dict[str, list[dict]] = defaultdict(list)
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
            mobs = rec.get("_mobile_candidates")
            if mobs is None:
                mobs = normalize_mobile_candidates(rec.get("Mob. No."))
            for mob in mobs:
                self.mobile_index[mob].append(rec)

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

        raw_tokens = [
            t for t in norm_new.split()
            if len(t) >= 4 and t not in STATE_TOKENS and t not in GENERIC_ADDRESS_TOKENS and t not in CITY_AND_STATE_TOKENS
        ]
        for tok in raw_tokens:
            _add_bucket(self.token_index.get(tok))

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
    status: str  # "clear" | "high_priority_duplicate" | "mobile_duplicate" | "address_duplicate" | "possible_duplicate"
    blocked: bool
    requires_manual_review: bool
    summary: str
    high_priority_matches: list[AddressMatch] = field(default_factory=list)
    mobile_matches: list[MobileMatch] = field(default_factory=list)
    address_matches: list[AddressMatch] = field(default_factory=list)
    weak_matches: list[AddressMatch] = field(default_factory=list)
    suspicious_matches: list[SuspiciousMatch] = field(default_factory=list)
    prioritized_matches: list[dict[str, Any]] = field(default_factory=list)
    diagnostics: dict[str, Any] = field(default_factory=dict)


def _build_prioritized_matches(
    high_priority_matches: list[AddressMatch],
    mobile_matches: list[MobileMatch],
    address_only_matches: list[AddressMatch],
) -> list[dict[str, Any]]:
    """Build single ordered match list: (1) Both Mobile+Address, (2) Mobile Exact, (3) Address Similarity."""
    ordered: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, int]] = set()

    for m in high_priority_matches:
        key = (m.sheet_name, m.row_number)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        ordered.append(
            {
                "sheet_name": m.sheet_name,
                "row_number": m.row_number,
                "match_source": "both",
                "duplicacy_priority": 1,
                "priority_label": m.priority_label,
                "mobile_matched": True,
                "matched_mobile": m.matched_mobile,
                "address_matched": True,
                "similarity_score": m.similarity_score,
                "classification": m.classification,
                "matching_components": list(m.matching_components),
                "record": m.record,
            }
        )

    for m in mobile_matches:
        key = (m.sheet_name, m.row_number)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        ordered.append(
            {
                "sheet_name": m.sheet_name,
                "row_number": m.row_number,
                "match_source": "mobile",
                "duplicacy_priority": 2,
                "priority_label": m.priority_label,
                "mobile_matched": True,
                "matched_mobile": m.matched_mobile,
                "address_matched": False,
                "similarity_score": m.address_similarity_score,
                "classification": m.address_classification,
                "matching_components": list(m.address_differences),
                "record": m.record,
            }
        )

    tier_priority = {"strong": 3, "possible": 4, "weak": 5, "related": 6}
    for m in address_only_matches:
        key = (m.sheet_name, m.row_number)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        ordered.append(
            {
                "sheet_name": m.sheet_name,
                "row_number": m.row_number,
                "match_source": "address",
                "duplicacy_priority": tier_priority.get(m.classification, 5),
                "priority_label": m.priority_label,
                "mobile_matched": False,
                "matched_mobile": "",
                "address_matched": m.classification != "related",
                "similarity_score": m.similarity_score,
                "classification": m.classification,
                "matching_components": list(m.matching_components),
                "record": m.record,
            }
        )

    return ordered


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
    use_new_engine: bool | None = None,
    site_retriever: MultiBucketCandidateRetriever | None = None,
) -> DuplicateCheckResult:
    """Run duplicate detection (routes to upgraded site-identity engine when USE_NEW_ADDRESS_ENGINE is enabled)."""
    del customer, email, sales_person
    active_new = USE_NEW_ADDRESS_ENGINE if use_new_engine is None else use_new_engine
    if active_new:
        cfg = EngineConfig(
            use_new_engine=True,
            strong_threshold=strong_threshold,
            possible_threshold=possible_threshold,
            weak_threshold=weak_threshold,
        )
        res = run_site_duplicate_detection(
            address=address,
            mobile=mobile,
            records=records,
            retriever=site_retriever,
            config=cfg,
        )
        return DuplicateCheckResult(
            status=res["status"],
            blocked=res["blocked"],
            requires_manual_review=res["requires_manual_review"],
            summary=res["summary"],
            high_priority_matches=res["high_priority_matches"],
            mobile_matches=res["mobile_matches"],
            address_matches=res["address_matches"],
            weak_matches=res["weak_matches"],
            prioritized_matches=res["prioritized_matches"],
            diagnostics=res["diagnostics"],
        )

    t0 = time.monotonic()
    records_list = records if isinstance(records, list) else list(records)

    # 1. Exact normalized 10-digit mobile matching (always run, never skip address matching)
    mobile_matches = find_mobile_matches(
        mobile,
        records_list,
        mobile_index=record_index.mobile_index if record_index is not None else None,
    )
    mobile_by_key: dict[tuple[str, int], str] = {
        (m.sheet_name, m.row_number): m.matched_mobile for m in mobile_matches
    }

    # 2. Address similarity matching (always include mobile-matched rows in candidate pool)
    norm_new = normalize_address(address)
    all_matches: list[AddressMatch] = []
    diag: dict[str, Any] = {
        "normalized_address": norm_new,
        "candidates_retrieved": 0,
        "fallback_used": False,
        "records_compared": 0,
        "top_scores": [],
        "mobile_match_count": len(mobile_matches),
    }

    if norm_new:
        comp_new = extract_address_components(norm_new)
        if record_index is not None:
            addr_cands = record_index.address_candidates(norm_new, comp_new)
            target_mob = normalize_single_mobile(mobile)
            mob_recs = record_index.mobile_index.get(target_mob, []) if len(target_mob) == 10 else []
            # Only augment non-empty address buckets with mobile records; an empty addr_cands
            # must remain empty so find_address_matches triggers full candidate_fallback.
            if addr_cands and mob_recs:
                seen_ids = {id(r) for r in addr_cands}
                candidate_records = list(addr_cands) + [r for r in mob_recs if id(r) not in seen_ids]
            else:
                candidate_records = addr_cands
        else:
            candidate_records = None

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

    # 3. Assign duplicacy priority:
    #    1 = BOTH Mobile Exact + Address Similarity (top most)
    #    2 = Mobile Exact Match (before address-only matches)
    #    3/4/5 = Strong / Possible / Weak Address Similarity (after all mobile matches)
    addr_by_key: dict[tuple[str, int], tuple[float, str]] = {}
    for m in all_matches:
        key = (m.sheet_name, m.row_number)
        # Only strong/possible count as an address match. "weak" is just the same area or
        # city, and "related" rows have conflicts.
        if m.classification in ("strong", "possible"):
            addr_by_key[key] = (m.similarity_score, m.classification)
        if key in mobile_by_key and m.classification in ("strong", "possible"):
            m.mobile_matched = True
            m.matched_mobile = mobile_by_key[key]
            m.duplicacy_priority = 1
            m.priority_label = "Top Priority: Mobile Exact + Address Match"
        elif m.classification == "strong":
            m.duplicacy_priority = 3
            m.priority_label = "Strong Address Match"
        elif m.classification == "possible":
            m.duplicacy_priority = 4
            m.priority_label = "Possible Address Match"
        elif m.classification == "weak":
            m.duplicacy_priority = 5
            m.priority_label = "Weak Locality / City Match"
        else:
            m.duplicacy_priority = 6
            m.priority_label = "Similar Address (has differences)"

    prioritize_mobile_matches(mobile_matches, addr_by_key)
    related_by_key = {(m.sheet_name, m.row_number): m for m in all_matches if m.classification in ("weak", "related")}
    for mm in mobile_matches:
        rel = related_by_key.get((mm.sheet_name, mm.row_number))
        if rel is not None:
            mm.address_classification = rel.classification
            mm.address_similarity_score = rel.similarity_score
            mm.address_differences = list(rel.matching_components)

    # Rank strictly by duplicacy priority first (Both on top), then address tier & similarity score
    tier_order = {"strong": 0, "possible": 1, "weak": 2, "related": 3}
    all_matches.sort(
        key=lambda m: (
            m.duplicacy_priority,
            tier_order.get(m.classification, 3),
            -m.similarity_score,
            m.row_number,
        )
    )

    high_priority_matches = [m for m in all_matches if m.mobile_matched and m.classification != "related"]
    strong_only_matches = [m for m in all_matches if m.classification == "strong" and not m.mobile_matched]
    possible_only_matches = [m for m in all_matches if m.classification == "possible" and not m.mobile_matched]
    weak_only_matches = [m for m in all_matches if m.classification == "weak" and not m.mobile_matched]
    related_only_matches = [m for m in all_matches if m.classification == "related" and not m.mobile_matched]
    # Every weak and related row is returned; paginate in the UI if the list is long.
    capped_weak = weak_only_matches + related_only_matches
    prioritized_matches = _build_prioritized_matches(
        high_priority_matches,
        mobile_matches,
        strong_only_matches + possible_only_matches + capped_weak,
    )

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    diag["elapsed_ms"] = elapsed_ms
    diag["high_priority_count"] = len(high_priority_matches)
    diag["mobile_match_count"] = len(mobile_matches)
    diag["strong_count"] = len(strong_only_matches)
    diag["possible_count"] = len(possible_only_matches)
    diag["weak_count"] = len(weak_only_matches)

    if high_priority_matches:
        top = high_priority_matches[0]
        logger.info(
            "duplicate_check status=high_priority_duplicate norm=%r mob_and_addr=%d mob=%d strong=%d possible=%d top=%.1f ms=%d",
            norm_new,
            len(high_priority_matches),
            len(mobile_matches),
            len(strong_only_matches),
            len(possible_only_matches),
            top.similarity_score,
            elapsed_ms,
        )
        return DuplicateCheckResult(
            status="high_priority_duplicate",
            blocked=True,
            requires_manual_review=False,
            summary=(
                f"Top Priority Duplicate: {len(high_priority_matches)} record(s) matched BOTH mobile number "
                f"and address (top address similarity {top.similarity_score}%). Insertion is blocked."
            ),
            high_priority_matches=high_priority_matches,
            mobile_matches=mobile_matches,
            address_matches=high_priority_matches + strong_only_matches + possible_only_matches,
            weak_matches=capped_weak,
            prioritized_matches=prioritized_matches,
            diagnostics=diag,
        )

    if mobile_matches:
        logger.info(
            "duplicate_check status=mobile_duplicate norm=%r mob=%d strong=%d possible=%d ms=%d",
            norm_new,
            len(mobile_matches),
            len(strong_only_matches),
            len(possible_only_matches),
            elapsed_ms,
        )
        extra_addr_count = len(strong_only_matches) + len(possible_only_matches) + len(capped_weak)
        return DuplicateCheckResult(
            status="mobile_duplicate",
            blocked=True,
            requires_manual_review=False,
            summary=(
                f"Duplicate detected: Mobile number exact matches {len(mobile_matches)} existing record(s)"
                + (
                    f" (plus {extra_addr_count} address similarity match(es) listed below)"
                    if extra_addr_count
                    else ""
                )
                + ". Insertion is blocked."
            ),
            mobile_matches=mobile_matches,
            address_matches=strong_only_matches + possible_only_matches,
            weak_matches=capped_weak,
            prioritized_matches=prioritized_matches,
            diagnostics=diag,
        )

    if strong_only_matches:
        top = strong_only_matches[0]
        logger.info(
            "duplicate_check status=address_duplicate norm=%r candidates=%s fallback=%s compared=%s strong=%d possible=%d weak=%d top=%.1f ms=%d",
            diag.get("normalized_address", norm_new),
            diag.get("candidates_retrieved"),
            diag.get("fallback_used"),
            diag.get("records_compared"),
            len(strong_only_matches),
            len(possible_only_matches),
            len(weak_only_matches),
            top.similarity_score,
            elapsed_ms,
        )
        return DuplicateCheckResult(
            status="address_duplicate",
            blocked=True,
            requires_manual_review=False,
            summary=(
                f"Strong address match detected ({len(strong_only_matches)} matching record(s), "
                f"top similarity {top.similarity_score}%). Insertion is blocked."
            ),
            address_matches=strong_only_matches + possible_only_matches,
            weak_matches=capped_weak,
            prioritized_matches=prioritized_matches,
            diagnostics=diag,
        )

    if possible_only_matches:
        top = possible_only_matches[0]
        suspicious = [
            SuspiciousMatch(
                sheet_name=m.sheet_name,
                row_number=m.row_number,
                reason=f"Possible address match ({m.similarity_score}% similarity)",
                confidence=m.similarity_score,
                record=m.record,
            )
            for m in possible_only_matches[:25]
        ]
        logger.info(
            "duplicate_check status=possible_duplicate norm=%r candidates=%s fallback=%s compared=%s possible=%d weak=%d top=%.1f ms=%d",
            diag.get("normalized_address", norm_new),
            diag.get("candidates_retrieved"),
            diag.get("fallback_used"),
            diag.get("records_compared"),
            len(possible_only_matches),
            len(weak_only_matches),
            top.similarity_score,
            elapsed_ms,
        )
        return DuplicateCheckResult(
            status="possible_duplicate",
            blocked=False,
            requires_manual_review=True,
            summary=(
                f"Possible address match found ({len(possible_only_matches)} record(s), "
                f"top similarity {top.similarity_score}%). Please verify before inserting."
            ),
            address_matches=possible_only_matches,
            weak_matches=capped_weak,
            suspicious_matches=suspicious,
            prioritized_matches=prioritized_matches,
            diagnostics=diag,
        )

    logger.info(
        "duplicate_check status=clear norm=%r candidates=%s fallback=%s compared=%s weak=%d ms=%d",
        diag.get("normalized_address", norm_new),
        diag.get("candidates_retrieved"),
        diag.get("fallback_used"),
        diag.get("records_compared"),
        len(weak_only_matches),
        elapsed_ms,
    )
    return DuplicateCheckResult(
        status="clear",
        blocked=False,
        requires_manual_review=False,
        summary=(
            f"No duplicate mobile or strong/possible address match found ({len(weak_only_matches)} weak locality match(es))."
            if weak_only_matches
            else "No duplicate mobile or similar address found."
        ),
        weak_matches=capped_weak,
        prioritized_matches=prioritized_matches,
        diagnostics=diag,
    )
