"""Multi-bucket candidate retriever with incremental updates and smart pruning."""

from __future__ import annotations

import re
import time
from collections import defaultdict
from functools import lru_cache
from typing import Any

from rapidfuzz import fuzz, process

from backend.matching.address_parser import parse_address
from backend.matching.engine_config import DEFAULT_ENGINE_CONFIG, EngineConfig
from backend.matching.normalizer import normalize_mobile_candidates
from backend.matching.schemas import StructuredAddress


class MultiBucketCandidateRetriever:
    """Fast in-memory multi-bucket index supporting O(1) incremental inserts."""

    def __init__(
        self,
        records: list[dict[str, Any]] | None = None,
        *,
        config: EngineConfig = DEFAULT_ENGINE_CONFIG,
    ) -> None:
        self.config = config
        self.records: list[dict[str, Any]] = []
        self._seen_keys: set[tuple[str, int]] = set()
        self._parsed_by_key: dict[tuple[str, int], StructuredAddress] = {}

        self.mobile_index: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.exact_addr_index: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.property_index: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.digit_index: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.sector_index: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.block_index: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.road_index: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.locality_index: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.city_index: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.pin_index: dict[str, list[dict[str, Any]]] = defaultdict(list)

        self._locality_keys_dirty = True
        self._locality_keys: tuple[str, ...] = ()
        self._locality_fuzzy_cache: dict[str, list[str]] = {}

        t0 = time.monotonic()
        if records:
            for rec in records:
                self.add_record(rec)
        self.build_ms = int((time.monotonic() - t0) * 1000)

    def _record_key(self, rec: dict[str, Any]) -> tuple[str, int]:
        return (str(rec.get("_sheet_name") or ""), int(rec.get("_row_number") or 0))

    def get_parsed(self, rec: dict[str, Any]) -> StructuredAddress:
        key = self._record_key(rec)
        cached = self._parsed_by_key.get(key)
        if cached is not None:
            return cached
        existing = rec.get("_structured_address")
        if isinstance(existing, StructuredAddress):
            self._parsed_by_key[key] = existing
            return existing
        parsed = parse_address(rec.get("Address"), apply_spelling=True)
        self._parsed_by_key[key] = parsed
        return parsed

    def add_record(self, rec: dict[str, Any]) -> bool:
        """Incrementally add one record without rebuilding the full index. Returns False if duplicate."""
        key = self._record_key(rec)
        if key in self._seen_keys:
            return False
        self._seen_keys.add(key)
        self.records.append(rec)

        mobs = rec.get("_mobile_candidates")
        if mobs is None:
            mobs = normalize_mobile_candidates(rec.get("Mob. No."))
        for mob in mobs:
            self.mobile_index[mob].append(rec)

        parsed = self.get_parsed(rec)
        if not parsed.normalized_address:
            return True

        self.exact_addr_index[parsed.normalized_address].append(rec)

        for val in parsed.property_identifiers.all_values():
            self.property_index[val].append(rec)
            for dig in re.findall(r"\d+", val):
                if len(dig) >= 2:
                    self.digit_index[dig].append(rec)

        for sp in parsed.sector + parsed.phase:
            self.sector_index[sp].append(rec)
        for blk in parsed.block:
            self.block_index[blk].append(rec)
        for rd in parsed.road:
            self.road_index[rd].append(rec)
        for loc in parsed.locality:
            if loc not in self.locality_index:
                self._locality_keys_dirty = True
                self._locality_fuzzy_cache.clear()
            self.locality_index[loc].append(rec)
        for c in parsed.cities:
            self.city_index[c].append(rec)
        if parsed.pincode:
            self.pin_index[parsed.pincode].append(rec)

        return True

    def _fuzzy_locality_keys(self, probe: str) -> list[str]:
        if len(probe) < 4:
            return []
        if self._locality_keys_dirty:
            self._locality_keys = tuple(self.locality_index.keys())
            self._locality_keys_dirty = False
            self._locality_fuzzy_cache.clear()
        cached = self._locality_fuzzy_cache.get(probe)
        if cached is not None:
            return cached
        if not self._locality_keys:
            return []
        matches = [
            key
            for key, _, _ in process.extract(
                probe,
                self._locality_keys,
                scorer=fuzz.ratio,
                score_cutoff=self.config.locality_fuzzy_cutoff,
                limit=self.config.locality_fuzzy_limit,
            )
        ]
        if len(self._locality_fuzzy_cache) < 2048:
            self._locality_fuzzy_cache[probe] = matches
        return matches

    def retrieve(
        self,
        parsed_query: StructuredAddress,
        *,
        mobile_target: str = "",
    ) -> list[dict[str, Any]]:
        """Retrieve deduplicated candidates across all relevant buckets."""
        seen: set[int] = set()
        out: list[dict[str, Any]] = []

        def _add_bucket(bucket: list[dict[str, Any]] | None) -> None:
            if not bucket:
                return
            for rec in bucket:
                rid = id(rec)
                if rid not in seen:
                    seen.add(rid)
                    out.append(rec)

        # 1. Exact mobile bucket (supporting signal — always included)
        if len(mobile_target) == 10 and mobile_target.isdigit():
            _add_bucket(self.mobile_index.get(mobile_target))

        # 2. Exact normalized address match (O(1))
        if parsed_query.normalized_address:
            _add_bucket(self.exact_addr_index.get(parsed_query.normalized_address))

        # 3. Specific component buckets
        for val in parsed_query.property_identifiers.all_values():
            _add_bucket(self.property_index.get(val))
            for dig in re.findall(r"\d+", val):
                if len(dig) >= 2:
                    _add_bucket(self.digit_index.get(dig))

        for sp in parsed_query.sector + parsed_query.phase:
            _add_bucket(self.sector_index.get(sp))
        for blk in parsed_query.block:
            _add_bucket(self.block_index.get(blk))
        for rd in parsed_query.road:
            _add_bucket(self.road_index.get(rd))
        if parsed_query.pincode:
            _add_bucket(self.pin_index.get(parsed_query.pincode))

        for loc in parsed_query.locality:
            _add_bucket(self.locality_index.get(loc))
            for fkey in self._fuzzy_locality_keys(loc):
                _add_bucket(self.locality_index.get(fkey))

        # 4. City fallback only when specific buckets are sparse
        if len(out) < 25 and parsed_query.cities:
            cap = self.config.max_city_fallback_candidates
            for c in parsed_query.cities:
                bucket = self.city_index.get(c)
                if bucket:
                    _add_bucket(bucket[:cap])

        return out
