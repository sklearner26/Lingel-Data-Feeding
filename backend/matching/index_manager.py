"""Versioned index lifecycle manager with incremental updates and stale-cache tracking."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any

from backend.matching.candidate_retriever import MultiBucketCandidateRetriever
from backend.matching.engine_config import DEFAULT_ENGINE_CONFIG, EngineConfig


class IndexManager:
    """Thread-safe lifecycle manager for MultiBucketCandidateRetriever."""

    def __init__(self, *, config: EngineConfig = DEFAULT_ENGINE_CONFIG) -> None:
        self.config = config
        self._lock = threading.RLock()
        self._retriever: MultiBucketCandidateRetriever | None = None
        self._source_signature: tuple[Any, ...] | None = None
        self._index_version: int = 0
        self._built_at_iso: str | None = None
        self._source_synced_at: str | None = None
        self._stale: bool = True

    def get_or_build(
        self,
        records: list[dict[str, Any]],
        *,
        source_signature: tuple[Any, ...],
        source_synced_at: str | None = None,
    ) -> MultiBucketCandidateRetriever:
        with self._lock:
            if (
                self._retriever is not None
                and self._source_signature == source_signature
                and not self._stale
            ):
                return self._retriever

            retriever = MultiBucketCandidateRetriever(records, config=self.config)
            self._retriever = retriever
            self._source_signature = source_signature
            self._index_version += 1
            self._built_at_iso = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
            self._source_synced_at = source_synced_at
            self._stale = False
            return retriever

    def add_record_incrementally(
        self,
        record: dict[str, Any],
        *,
        new_source_signature: tuple[Any, ...] | None = None,
    ) -> bool:
        """Append a newly saved record to the live index without full rebuild."""
        with self._lock:
            if self._retriever is None:
                self._stale = True
                return False
            added = self._retriever.add_record(record)
            if added:
                self._index_version += 1
            if new_source_signature is not None:
                self._source_signature = new_source_signature
            return added

    def mark_stale(self) -> None:
        with self._lock:
            self._stale = True

    def invalidate(self) -> None:
        with self._lock:
            self._retriever = None
            self._source_signature = None
            self._stale = True

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "ready": self._retriever is not None,
                "index_version": self._index_version,
                "record_count": len(self._retriever.records) if self._retriever is not None else 0,
                "built_at": self._built_at_iso,
                "source_synced_at": self._source_synced_at,
                "build_ms": self._retriever.build_ms if self._retriever is not None else None,
                "stale": self._stale,
            }
