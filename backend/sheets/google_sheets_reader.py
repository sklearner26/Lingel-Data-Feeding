"""Read-only Google Sheets reader with persistent local Render disk caching."""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import gspread
from google.oauth2.service_account import Credentials

from backend.config import (
    GOOGLE_CREDENTIALS_JSON,
    GOOGLE_CREDENTIALS_PATH,
    GOOGLE_SHEET_CACHE_TTL_SECONDS,
    GOOGLE_SHEET_URL,
    GSHEET_CACHE_PATH,
)
from backend.excel.excel_reader import build_indexed_record, detect_header_from_rows

READONLY_SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
SHEET_ID_RE = re.compile(r"/spreadsheets/d/([a-zA-Z0-9-_]+)")

CANONICAL_CACHE_COL_MAP: dict[str, int] = {
    "Salutation": 1,
    "Customer": 2,
    "Address": 3,
    "Mob. No.": 4,
    "E-mail": 5,
    "Sales Person": 6,
    "Offer No.": 7,
    "Dealer": 8,
    "Remarks": 9,
    "Date": 10,
}


def extract_spreadsheet_id(url_or_id: str) -> str:
    s = (url_or_id or "").strip()
    if not s:
        return ""
    m = SHEET_ID_RE.search(s)
    if m:
        return m.group(1)
    return s


@dataclass
class GoogleSheetSnapshot:
    connected: bool
    spreadsheet_title: str | None = None
    spreadsheet_id: str = ""
    sheets_summary: list[dict[str, Any]] = field(default_factory=list)
    records: list[dict[str, Any]] = field(default_factory=list)
    total_records: int = 0
    fetched_at: float = 0.0
    synced_at_iso: str | None = None
    from_local_cache: bool = False
    error: str | None = None


class GoogleSheetsReader:
    """Reads quotation rows from Google Sheets (read-only) and persists local Render cache."""

    def __init__(
        self,
        sheet_url: str | None = None,
        credentials_path: Path | None = None,
        credentials_json: str | None = None,
        cache_path: Path | None = None,
        cache_ttl_seconds: int = GOOGLE_SHEET_CACHE_TTL_SECONDS,
    ) -> None:
        self.sheet_url = (sheet_url if sheet_url is not None else GOOGLE_SHEET_URL).strip()
        self.spreadsheet_id = extract_spreadsheet_id(self.sheet_url)
        self.credentials_path = credentials_path if credentials_path is not None else GOOGLE_CREDENTIALS_PATH
        self.credentials_json = credentials_json if credentials_json is not None else GOOGLE_CREDENTIALS_JSON
        self.cache_path = cache_path if cache_path is not None else GSHEET_CACHE_PATH
        self.cache_ttl_seconds = cache_ttl_seconds
        self._cache: GoogleSheetSnapshot | None = None

    def is_configured(self) -> bool:
        has_creds = bool(self.credentials_json) or (
            self.credentials_path is not None and self.credentials_path.exists()
        )
        return bool(self.spreadsheet_id and has_creds)

    def _build_credentials(self) -> Credentials:
        if self.credentials_json:
            info = json.loads(self.credentials_json)
            return Credentials.from_service_account_info(info, scopes=READONLY_SCOPES)
        if self.credentials_path is not None and self.credentials_path.exists():
            return Credentials.from_service_account_file(str(self.credentials_path), scopes=READONLY_SCOPES)
        raise FileNotFoundError("Google service account credentials not found.")

    def _save_local_cache(self, snapshot: GoogleSheetSnapshot) -> None:
        if not self.cache_path:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        compact_rows = [
            {
                "sheet": rec.get("_raw_sheet_title", ""),
                "row": rec["_row_number"],
                "vals": [
                    rec["_display"]["Salutation"],
                    rec["_display"]["Customer"],
                    rec["_display"]["Address"],
                    rec["_display"]["Mob. No."],
                    rec["_display"]["E-mail"],
                    rec["_display"]["Sales Person"],
                    rec["_display"]["Offer No."],
                    rec["_display"]["Dealer"],
                    rec["_display"]["Remarks"],
                    rec["_display"]["Date"],
                ],
            }
            for rec in snapshot.records
        ]
        payload = {
            "spreadsheet_title": snapshot.spreadsheet_title,
            "spreadsheet_id": snapshot.spreadsheet_id,
            "synced_at_iso": snapshot.synced_at_iso,
            "sheets_summary": snapshot.sheets_summary,
            "rows": compact_rows,
        }
        tmp_path = self.cache_path.with_name(f".{self.cache_path.name}.{os.getpid()}.tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_path, self.cache_path)

    def _load_local_cache(self) -> GoogleSheetSnapshot | None:
        if not self.cache_path or not self.cache_path.exists():
            return None
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if self.spreadsheet_id and payload.get("spreadsheet_id") != self.spreadsheet_id:
                return None
            records: list[dict[str, Any]] = []
            for entry in payload.get("rows", []):
                sheet_title = entry.get("sheet", "")
                row_num = int(entry.get("row", 0))
                vals = entry.get("vals", [])
                rec = build_indexed_record(
                    f"Google Sheet · {sheet_title}",
                    row_num,
                    vals,
                    CANONICAL_CACHE_COL_MAP,
                    source_label="Google Sheet",
                )
                if rec is not None:
                    rec["_raw_sheet_title"] = sheet_title
                    records.append(rec)

            return GoogleSheetSnapshot(
                connected=True,
                spreadsheet_title=payload.get("spreadsheet_title"),
                spreadsheet_id=payload.get("spreadsheet_id", self.spreadsheet_id),
                sheets_summary=payload.get("sheets_summary", []),
                records=records,
                total_records=len(records),
                fetched_at=time.monotonic(),
                synced_at_iso=payload.get("synced_at_iso"),
                from_local_cache=True,
                error=None,
            )
        except Exception:
            return None

    def fetch_snapshot(self, *, force_refresh: bool = False) -> GoogleSheetSnapshot:
        """Return memory/disk cached or freshly fetched Google Sheet records."""
        if not self.is_configured():
            return GoogleSheetSnapshot(
                connected=False,
                spreadsheet_id=self.spreadsheet_id,
                error="Google Sheet credentials or URL not configured.",
            )

        now = time.monotonic()
        if (
            not force_refresh
            and self._cache is not None
            and self._cache.connected
            and (now - self._cache.fetched_at) < self.cache_ttl_seconds
        ):
            return self._cache

        if not force_refresh and self._cache is None:
            disk_snap = self._load_local_cache()
            if disk_snap is not None:
                self._cache = disk_snap
                return disk_snap

        try:
            creds = self._build_credentials()
            gc = gspread.authorize(creds)
            sh = gc.open_by_key(self.spreadsheet_id)

            all_records: list[dict[str, Any]] = []
            sheets_summary: list[dict[str, Any]] = []

            for ws in sh.worksheets():
                values = ws.get_all_values()
                if not values:
                    continue
                detected = detect_header_from_rows(values[:10])
                if not detected:
                    continue
                header_row, col_map, _ = detected
                sheet_count = 0
                for r_idx, row in enumerate(values[header_row:], header_row + 1):
                    rec = build_indexed_record(
                        f"Google Sheet · {ws.title}",
                        r_idx,
                        row,
                        col_map,
                        source_label="Google Sheet",
                    )
                    if rec is not None:
                        rec["_raw_sheet_title"] = ws.title
                        all_records.append(rec)
                        sheet_count += 1
                sheets_summary.append({"sheet_name": ws.title, "record_count": sheet_count})

            synced_iso = datetime.now(timezone.utc).astimezone().strftime("%d-%m-%Y %I:%M:%S %p")
            snapshot = GoogleSheetSnapshot(
                connected=True,
                spreadsheet_title=sh.title,
                spreadsheet_id=self.spreadsheet_id,
                sheets_summary=sheets_summary,
                records=all_records,
                total_records=len(all_records),
                fetched_at=time.monotonic(),
                synced_at_iso=synced_iso,
                from_local_cache=False,
                error=None,
            )
            self._save_local_cache(snapshot)
            self._cache = snapshot
            return snapshot
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            # Fall back to disk cache if available when offline, while surfacing error message
            disk_snap = self._cache or self._load_local_cache()
            if disk_snap is not None:
                disk_snap.error = err_msg
                return disk_snap
            return GoogleSheetSnapshot(
                connected=False,
                spreadsheet_id=self.spreadsheet_id,
                error=err_msg,
            )
