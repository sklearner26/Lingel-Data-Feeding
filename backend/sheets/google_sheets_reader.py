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
    SAVED_GOOGLE_CREDENTIALS_PATH,
    SAVED_GOOGLE_SHEET_CONFIG_PATH,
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
    # Only treat raw input as an ID if it has no URL/path characters
    if "/" in s or ":" in s or "=" in s:
        return ""
    return s


def _parse_service_account_json(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if (text.startswith("'") and text.endswith("'")) or (text.startswith('"') and text.endswith('"')):
        # Only strip wrapping quotes if inner text looks like JSON object
        inner = text[1:-1].strip()
        if inner.startswith("{"):
            text = inner
    try:
        info = json.loads(text)
    except json.JSONDecodeError:
        info = json.loads(text, strict=False)
    if not isinstance(info, dict) or info.get("type") != "service_account" or "private_key" not in info:
        raise ValueError("Invalid Google service account credential JSON.")
    # Normalize literal \n in private_key if double-escaped
    if isinstance(info.get("private_key"), str) and "\\n" in info["private_key"] and "\n" not in info["private_key"]:
        info["private_key"] = info["private_key"].replace("\\n", "\n")
    return info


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
        saved_credentials_path: Path | None = None,
        saved_config_path: Path | None = None,
        cache_ttl_seconds: int = GOOGLE_SHEET_CACHE_TTL_SECONDS,
    ) -> None:
        self.default_sheet_url = (sheet_url if sheet_url is not None else GOOGLE_SHEET_URL).strip()
        self.credentials_path = credentials_path if credentials_path is not None else GOOGLE_CREDENTIALS_PATH
        self.credentials_json = credentials_json if credentials_json is not None else GOOGLE_CREDENTIALS_JSON
        self.cache_path = cache_path if cache_path is not None else GSHEET_CACHE_PATH
        self.saved_credentials_path = (
            saved_credentials_path if saved_credentials_path is not None else SAVED_GOOGLE_CREDENTIALS_PATH
        )
        self.saved_config_path = (
            saved_config_path if saved_config_path is not None else SAVED_GOOGLE_SHEET_CONFIG_PATH
        )
        self.cache_ttl_seconds = cache_ttl_seconds
        self._cache: GoogleSheetSnapshot | None = None

    @property
    def sheet_url(self) -> str:
        env_url = os.getenv("GOOGLE_SHEET_URL", "").strip()
        if env_url and extract_spreadsheet_id(env_url):
            return env_url
        if self.saved_config_path and self.saved_config_path.exists():
            try:
                cfg = json.loads(self.saved_config_path.read_text(encoding="utf-8"))
                saved_url = str(cfg.get("sheet_url") or "").strip()
                if saved_url and extract_spreadsheet_id(saved_url):
                    return saved_url
            except Exception:
                pass
        return self.default_sheet_url

    @property
    def spreadsheet_id(self) -> str:
        return extract_spreadsheet_id(self.sheet_url)

    def _resolve_runtime_credentials(self) -> tuple[str | None, Path | None, str]:
        """Locate credentials with Render/OS environment variables as highest-priority default."""
        for env_key in (
            "GOOGLE_CREDENTIALS_JSON",
            "GOOGLE_CREDENTIAL_JSON",
            "GOOGLE_CREDENTIALS",
            "GOOGLE_SERVICE_ACCOUNT_JSON",
        ):
            val = os.getenv(env_key, "").strip()
            if val:
                return val, None, f"env:{env_key}"

        if self.credentials_json:
            return self.credentials_json, None, "env:GOOGLE_CREDENTIALS_JSON"

        for env_key in ("GOOGLE_CREDENTIALS_PATH", "GOOGLE_APPLICATION_CREDENTIALS"):
            raw = os.getenv(env_key, "").strip()
            if raw and Path(raw).exists():
                return None, Path(raw), f"env_path:{env_key}"

        if self.saved_credentials_path is not None and self.saved_credentials_path.exists():
            return None, self.saved_credentials_path, "saved_file"
        if self.credentials_path is not None and self.credentials_path.exists():
            return None, self.credentials_path, "local_file"

        secrets_dir = Path("/etc/secrets")
        if secrets_dir.exists() and secrets_dir.is_dir():
            for f in sorted(secrets_dir.iterdir()):
                if f.is_file() and f.stat().st_size < 100_000:
                    try:
                        txt = f.read_text(encoding="utf-8", errors="ignore")
                        if '"service_account"' in txt and '"private_key"' in txt:
                            return None, f, f"secret_file:{f.name}"
                    except OSError:
                        continue

        return None, None, "none"

    def credential_source(self) -> str:
        _, _, src = self._resolve_runtime_credentials()
        return src

    def is_configured(self) -> bool:
        raw_json, cred_path, _ = self._resolve_runtime_credentials()
        has_creds = bool(raw_json) or (cred_path is not None and cred_path.exists())
        return bool(self.spreadsheet_id and has_creds)

    def _build_credentials(self) -> Credentials:
        raw_json, cred_path, _ = self._resolve_runtime_credentials()
        if raw_json:
            info = _parse_service_account_json(raw_json)
            return Credentials.from_service_account_info(info, scopes=READONLY_SCOPES)
        if cred_path is not None and cred_path.exists():
            info = _parse_service_account_json(cred_path.read_text(encoding="utf-8"))
            return Credentials.from_service_account_info(info, scopes=READONLY_SCOPES)
        raise FileNotFoundError("Google service account credentials not found.")

    def save_credentials_and_url(self, *, sheet_url: str | None = None, credentials_raw: str | None = None) -> None:
        """Persist Google Sheet URL and/or service account JSON privately into DATA_DIR."""
        if credentials_raw is not None and credentials_raw.strip():
            info = _parse_service_account_json(credentials_raw)
            self.saved_credentials_path.parent.mkdir(parents=True, exist_ok=True)
            self.saved_credentials_path.write_text(json.dumps(info, indent=2), encoding="utf-8")

        cleaned_url = (sheet_url or self.sheet_url).strip()
        if cleaned_url:
            if not extract_spreadsheet_id(cleaned_url):
                raise ValueError("Invalid Google Sheet URL or ID.")
            self.saved_config_path.parent.mkdir(parents=True, exist_ok=True)
            self.saved_config_path.write_text(json.dumps({"sheet_url": cleaned_url}, indent=2), encoding="utf-8")
        self._cache = None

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
                error="Google Sheet credentials not configured yet.",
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
            disk_snap = self._cache or self._load_local_cache()
            if disk_snap is not None:
                disk_snap.error = err_msg
                return disk_snap
            return GoogleSheetSnapshot(
                connected=False,
                spreadsheet_id=self.spreadsheet_id,
                error=err_msg,
            )
