"""Read-only Google Sheets reader for duplicate detection."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import gspread
from google.oauth2.service_account import Credentials

from backend.config import (
    GOOGLE_CREDENTIALS_JSON,
    GOOGLE_CREDENTIALS_PATH,
    GOOGLE_SHEET_CACHE_TTL_SECONDS,
    GOOGLE_SHEET_URL,
)
from backend.excel.excel_reader import build_indexed_record, detect_header_from_rows

READONLY_SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
SHEET_ID_RE = re.compile(r"/spreadsheets/d/([a-zA-Z0-9-_]+)")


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
    error: str | None = None


class GoogleSheetsReader:
    """Reads quotation rows from Google Sheets (read-only) with TTL caching."""

    def __init__(
        self,
        sheet_url: str | None = None,
        credentials_path: Path | None = None,
        credentials_json: str | None = None,
        cache_ttl_seconds: int = GOOGLE_SHEET_CACHE_TTL_SECONDS,
    ) -> None:
        self.sheet_url = (sheet_url if sheet_url is not None else GOOGLE_SHEET_URL).strip()
        self.spreadsheet_id = extract_spreadsheet_id(self.sheet_url)
        self.credentials_path = credentials_path if credentials_path is not None else GOOGLE_CREDENTIALS_PATH
        self.credentials_json = credentials_json if credentials_json is not None else GOOGLE_CREDENTIALS_JSON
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

    def fetch_snapshot(self, *, force_refresh: bool = False) -> GoogleSheetSnapshot:
        """Return cached or freshly fetched read-only records from the Google Sheet."""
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

            snapshot = GoogleSheetSnapshot(
                connected=True,
                spreadsheet_title=sh.title,
                spreadsheet_id=self.spreadsheet_id,
                sheets_summary=sheets_summary,
                records=all_records,
                total_records=len(all_records),
                fetched_at=time.monotonic(),
                error=None,
            )
            self._cache = snapshot
            return snapshot
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            return GoogleSheetSnapshot(
                connected=False,
                spreadsheet_id=self.spreadsheet_id,
                error=err_msg,
            )
