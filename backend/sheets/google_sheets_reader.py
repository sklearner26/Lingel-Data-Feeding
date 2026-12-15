"""Read-only Google Sheets reader with direct Render environment credential assembly & local cache."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import gspread
from google.oauth2.service_account import Credentials

from backend.config import (
    GOOGLE_SHEET_CACHE_TTL_SECONDS,
    GOOGLE_SHEET_URL,
    GOOGLE_SHEET_WORKSHEET_NAME,
    GSHEET_CACHE_PATH,
    SAVED_GOOGLE_CREDENTIALS_PATH,
    SAVED_GOOGLE_SHEET_CONFIG_PATH,
)
from backend.excel.excel_reader import _parse_date_sort_key, build_indexed_record, detect_header_from_rows
from backend.matching.normalizer import is_blank

READONLY_SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
SHEETS_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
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

# Individual Google Service Account field -> accepted environment variable names (in priority order)
INDIVIDUAL_ENV_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "type": ("GOOGLE_TYPE", "TYPE", "type"),
    "project_id": ("GOOGLE_PROJECT_ID", "GCP_PROJECT_ID", "PROJECT_ID", "project_id"),
    "private_key_id": ("GOOGLE_PRIVATE_KEY_ID", "PRIVATE_KEY_ID", "private_key_id"),
    "private_key": ("GOOGLE_PRIVATE_KEY", "GCP_PRIVATE_KEY", "PRIVATE_KEY", "private_key"),
    "client_email": ("GOOGLE_CLIENT_EMAIL", "GCP_CLIENT_EMAIL", "CLIENT_EMAIL", "client_email"),
    "client_id": ("GOOGLE_CLIENT_ID", "CLIENT_ID", "client_id"),
    "auth_uri": ("GOOGLE_AUTH_URI", "AUTH_URI", "auth_uri"),
    "token_uri": ("GOOGLE_TOKEN_URI", "TOKEN_URI", "token_uri"),
    "auth_provider_x509_cert_url": (
        "GOOGLE_AUTH_PROVIDER_X509_CERT_URL",
        "AUTH_PROVIDER_X509_CERT_URL",
        "auth_provider_x509_cert_url",
    ),
    "client_x509_cert_url": (
        "GOOGLE_CLIENT_X509_CERT_URL",
        "CLIENT_X509_CERT_URL",
        "client_x509_cert_url",
    ),
    "universe_domain": ("GOOGLE_UNIVERSE_DOMAIN", "UNIVERSE_DOMAIN", "universe_domain"),
}

DEFAULT_SERVICE_ACCOUNT_META: dict[str, str] = {
    "type": "service_account",
    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
    "token_uri": "https://oauth2.googleapis.com/token",
    "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
    "universe_domain": "googleapis.com",
}


def _clean_env_scalar(value: str) -> str:
    """Clean accidental trailing commas and wrapping quotes when copied from JSON."""
    s = (value or "").strip()
    if s.endswith(","):
        s = s[:-1].strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        s = s[1:-1]
    return s.strip()


def _normalize_pem_private_key(raw_key: str) -> str:
    """Normalize PEM private key pasted into env vars (escaped \\n, CRLF, quotes, or flattened spaces)."""
    key = _clean_env_scalar(raw_key)
    if not key:
        return ""
    key = key.replace("\r\n", "\n").replace("\r", "\n")
    if "\\n" in key:
        key = key.replace("\\n", "\n")

    # Reconstruct valid PEM lines if newlines were flattened into spaces
    pem_match = re.match(
        r"^(-----BEGIN [A-Z0-9 ]+-----)\s*(.*?)\s*(-----END [A-Z0-9 ]+-----)$",
        key,
        flags=re.DOTALL,
    )
    if pem_match:
        header, body, footer = pem_match.groups()
        compact_body = re.sub(r"\s+", "", body)
        wrapped = "\n".join(compact_body[i : i + 64] for i in range(0, len(compact_body), 64))
        return f"{header}\n{wrapped}\n{footer}\n"
    return key


def extract_spreadsheet_id(url_or_id: str) -> str:
    s = _clean_env_scalar(url_or_id)
    if not s:
        return ""
    m = SHEET_ID_RE.search(s)
    if m:
        return m.group(1)
    if "/" in s or ":" in s or "=" in s or "?" in s:
        return ""
    return s


def _parse_service_account_json(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if (text.startswith("'") and text.endswith("'")) or (text.startswith('"') and text.endswith('"')):
        inner = text[1:-1].strip()
        if inner.startswith("{"):
            text = inner
    try:
        info = json.loads(text)
    except json.JSONDecodeError:
        info = json.loads(text, strict=False)
    if not isinstance(info, dict) or info.get("type") != "service_account" or "private_key" not in info:
        raise ValueError("Invalid Google service account credential JSON.")
    info["private_key"] = _normalize_pem_private_key(str(info["private_key"]))
    return info


def build_service_account_from_individual_env() -> tuple[dict[str, Any] | None, list[str]]:
    """Assemble service account dict directly from individual Render/OS environment variables."""
    assembled: dict[str, Any] = {}
    matched_keys: list[str] = []

    for field_name, env_names in INDIVIDUAL_ENV_FIELD_ALIASES.items():
        for env_name in env_names:
            raw_val = os.getenv(env_name, "")
            if raw_val and raw_val.strip():
                cleaned = (
                    _normalize_pem_private_key(raw_val)
                    if field_name == "private_key"
                    else _clean_env_scalar(raw_val)
                )
                if cleaned:
                    assembled[field_name] = cleaned
                    matched_keys.append(env_name)
                    break

    if not assembled.get("client_email") or not assembled.get("private_key"):
        return None, matched_keys

    for k, default_val in DEFAULT_SERVICE_ACCOUNT_META.items():
        assembled.setdefault(k, default_val)

    return assembled, matched_keys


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
    primary_sheet: str | None = None
    next_blank_row: int | None = None


def compute_snapshot_next_row(snapshot: GoogleSheetSnapshot) -> tuple[str | None, int | None]:
    """Return (active_sheet_title, next_blank_row) for a connected GoogleSheetSnapshot."""
    if not snapshot.connected:
        return None, None
    active_sheet: str | None = None
    header_row = 1
    if snapshot.sheets_summary:
        best = max(
            snapshot.sheets_summary,
            key=lambda s: (int(s.get("record_count", 0)), str(s.get("sheet_name", ""))),
        )
        active_sheet = best.get("sheet_name") or None
        header_row = int(best.get("header_row") or 1)
    if not active_sheet and snapshot.records:
        counts: dict[str, int] = {}
        for rec in snapshot.records:
            sname = rec.get("_raw_sheet_title") or ""
            counts[sname] = counts.get(sname, 0) + 1
        if counts:
            active_sheet = max(counts, key=lambda k: counts[k])
    if not active_sheet:
        return None, None
    sheet_rows = [
        int(rec["_row_number"])
        for rec in snapshot.records
        if (rec.get("_raw_sheet_title") or "") == active_sheet
    ]
    next_row = (max(sheet_rows) + 1) if sheet_rows else (header_row + 1)
    return active_sheet, next_row


class GoogleSheetsReader:
    """Reads quotation rows from Google Sheets (read-only) using direct env credentials & local cache."""

    def __init__(
        self,
        sheet_url: str | None = None,
        credentials_json: str | None = None,
        cache_path: Path | None = None,
        saved_credentials_path: Path | None = None,
        saved_config_path: Path | None = None,
        cache_ttl_seconds: int = GOOGLE_SHEET_CACHE_TTL_SECONDS,
        allow_env: bool = True,
        target_worksheet: str | None = None,
    ) -> None:
        self._explicit_sheet_url = (sheet_url or "").strip() if sheet_url is not None else ""
        self.default_sheet_url = (sheet_url if sheet_url is not None else GOOGLE_SHEET_URL).strip()
        self.credentials_json = (credentials_json or "").strip()
        self.cache_path = cache_path if cache_path is not None else GSHEET_CACHE_PATH
        self.saved_credentials_path = (
            saved_credentials_path if saved_credentials_path is not None else SAVED_GOOGLE_CREDENTIALS_PATH
        )
        self.saved_config_path = (
            saved_config_path if saved_config_path is not None else SAVED_GOOGLE_SHEET_CONFIG_PATH
        )
        self.cache_ttl_seconds = cache_ttl_seconds
        self.allow_env = allow_env
        self.target_worksheet = (
            target_worksheet.strip()
            if target_worksheet is not None
            else GOOGLE_SHEET_WORKSHEET_NAME
        )
        self._cache: GoogleSheetSnapshot | None = None
        self._io_lock = threading.RLock()

    @staticmethod
    def _norm_ws_name(name: str) -> str:
        return " ".join(str(name or "").strip().lower().split())

    def _matches_target_worksheet(self, ws_title: str) -> bool:
        if not self.target_worksheet:
            return True
        return self._norm_ws_name(ws_title) == self._norm_ws_name(self.target_worksheet)

    def invalidate_cache(self) -> None:
        with self._io_lock:
            self._cache = None

    @property
    def sheet_url(self) -> str:
        if self._explicit_sheet_url:
            return self._explicit_sheet_url
        if self.allow_env:
            env_url = _clean_env_scalar(os.getenv("GOOGLE_SHEET_URL", ""))
            if env_url and extract_spreadsheet_id(env_url):
                return env_url
        if self.saved_config_path and self.saved_config_path.exists():
            try:
                cfg = json.loads(self.saved_config_path.read_text(encoding="utf-8"))
                saved_url = _clean_env_scalar(str(cfg.get("sheet_url") or ""))
                if saved_url and extract_spreadsheet_id(saved_url):
                    return saved_url
            except Exception:
                pass
        return self.default_sheet_url

    @property
    def spreadsheet_id(self) -> str:
        return extract_spreadsheet_id(self.sheet_url)

    def _resolve_runtime_credentials(self) -> tuple[dict[str, Any] | None, str | None, Path | None, str]:
        """Resolve credentials directly from environment variables (individual fields or JSON), or saved UI data."""
        if self.allow_env:
            # 1. Individual Render/OS env vars (type, project_id, private_key_id, private_key, client_email, etc.)
            info_dict, matched = build_service_account_from_individual_env()
            if info_dict is not None:
                return info_dict, None, None, f"env:individual({','.join(matched)})"

            # 2. Combined JSON env var if provided
            for env_key in (
                "GOOGLE_CREDENTIALS_JSON",
                "GOOGLE_CREDENTIAL_JSON",
                "GOOGLE_CREDENTIALS",
                "GOOGLE_SERVICE_ACCOUNT_JSON",
            ):
                val = os.getenv(env_key, "").strip()
                if val:
                    return None, val, None, f"env:{env_key}"

        if self.credentials_json:
            return None, self.credentials_json, None, "explicit_json"

        # 3. Saved credentials uploaded through the UI Connect modal (stored privately in DATA_DIR)
        if self.saved_credentials_path is not None and self.saved_credentials_path.exists():
            return None, None, self.saved_credentials_path, "saved_ui_credentials"

        return None, None, None, "none"

    def credential_source(self) -> str:
        _, _, _, src = self._resolve_runtime_credentials()
        return src

    def is_configured(self) -> bool:
        info_dict, raw_json, saved_path, _ = self._resolve_runtime_credentials()
        has_creds = (
            info_dict is not None
            or bool(raw_json)
            or (saved_path is not None and saved_path.exists())
        )
        return bool(self.spreadsheet_id and has_creds)

    def _build_credentials(self) -> Credentials:
        info_dict, raw_json, saved_path, _ = self._resolve_runtime_credentials()
        if info_dict is not None:
            return Credentials.from_service_account_info(info_dict, scopes=SHEETS_SCOPES)
        if raw_json:
            info = _parse_service_account_json(raw_json)
            return Credentials.from_service_account_info(info, scopes=SHEETS_SCOPES)
        if saved_path is not None and saved_path.exists():
            info = _parse_service_account_json(saved_path.read_text(encoding="utf-8"))
            return Credentials.from_service_account_info(info, scopes=SHEETS_SCOPES)
        raise FileNotFoundError(
            "Google service account credentials not found in environment variables "
            "(set client_email + private_key or GOOGLE_CLIENT_EMAIL + GOOGLE_PRIVATE_KEY)."
        )

    def _service_account_email(self) -> str:
        info_dict, raw_json, saved_path, _ = self._resolve_runtime_credentials()
        try:
            if info_dict is not None:
                return str(info_dict.get("client_email") or "").strip()
            if raw_json:
                return str(_parse_service_account_json(raw_json).get("client_email") or "").strip()
            if saved_path is not None and saved_path.exists():
                return str(
                    _parse_service_account_json(saved_path.read_text(encoding="utf-8")).get("client_email") or ""
                ).strip()
        except Exception:
            pass
        return ""

    def save_credentials_and_url(self, *, sheet_url: str | None = None, credentials_raw: str | None = None) -> None:
        """Persist Google Sheet URL and/or service account JSON privately into DATA_DIR."""
        if credentials_raw is not None and credentials_raw.strip():
            info = _parse_service_account_json(credentials_raw)
            self.saved_credentials_path.parent.mkdir(parents=True, exist_ok=True)
            self.saved_credentials_path.write_text(json.dumps(info, indent=2), encoding="utf-8")

        cleaned_url = _clean_env_scalar(sheet_url or self.sheet_url)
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
        tmp_path = self.cache_path.with_name(
            f".{self.cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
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
                if not self._matches_target_worksheet(sheet_title):
                    continue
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

            raw_summary = payload.get("sheets_summary", [])
            filtered_summary = [
                s for s in raw_summary
                if self._matches_target_worksheet(str(s.get("sheet_name") or ""))
            ]
            # If disk cache has zero matching entries for the target worksheet (e.g. old Sheet1-only cache),
            # do not serve stale unrelated data.
            if self.target_worksheet and not filtered_summary and not records and payload.get("rows"):
                return None

            snap = GoogleSheetSnapshot(
                connected=True,
                spreadsheet_title=payload.get("spreadsheet_title"),
                spreadsheet_id=payload.get("spreadsheet_id", self.spreadsheet_id),
                sheets_summary=filtered_summary,
                records=records,
                total_records=len(records),
                fetched_at=time.monotonic(),
                synced_at_iso=payload.get("synced_at_iso"),
                from_local_cache=True,
                error=None,
            )
            snap.primary_sheet, snap.next_blank_row = compute_snapshot_next_row(snap)
            return snap
        except Exception:
            return None

    def fetch_snapshot(self, *, force_refresh: bool = False) -> GoogleSheetSnapshot:
        """Return memory/disk cached or freshly fetched Google Sheet records (target worksheet only)."""
        with self._io_lock:
            if not self.is_configured():
                _, matched = build_service_account_from_individual_env() if self.allow_env else (None, [])
                hint = (
                    f"Detected partial env keys ({', '.join(matched)}); ensure both client_email and private_key are set."
                    if matched
                    else "Google Sheet credentials not configured in environment variables yet."
                )
                return GoogleSheetSnapshot(
                    connected=False,
                    spreadsheet_id=self.spreadsheet_id,
                    error=hint,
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
                    if not self._matches_target_worksheet(ws.title):
                        continue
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
                    sheets_summary.append({
                        "sheet_name": ws.title,
                        "record_count": sheet_count,
                        "header_row": header_row,
                    })

                if self.target_worksheet and not sheets_summary:
                    raise ValueError(
                        f"Worksheet '{self.target_worksheet}' was not found in the connected Google Sheet."
                    )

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
                snapshot.primary_sheet, snapshot.next_blank_row = compute_snapshot_next_row(snapshot)
                self._save_local_cache(snapshot)
                self._cache = snapshot
                return snapshot
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
                disk_snap = self._cache or self._load_local_cache()
                if disk_snap is not None:
                    return replace(disk_snap, error=err_msg)
                return GoogleSheetSnapshot(
                    connected=False,
                    spreadsheet_id=self.spreadsheet_id,
                    error=err_msg,
                )

    def append_record(
        self,
        record: dict[str, Any],
        target_sheet: str | None = None,
        target_row: int | None = None,
    ) -> tuple[str, int]:
        """Append a new quotation row (or write to explicit target_row) in active worksheet and refresh cache."""
        with self._io_lock:
            if not self.is_configured():
                raise RuntimeError("Google Sheet credentials or URL are not configured.")

            creds = self._build_credentials()
            gc = gspread.authorize(creds)
            sh = gc.open_by_key(self.spreadsheet_id)

            desired_sheet = (target_sheet or self.target_worksheet or "").strip()
            candidates: list[tuple[int, str, Any, int, dict[str, int], list[list[str]]]] = []
            for ws in sh.worksheets():
                if desired_sheet and self._norm_ws_name(ws.title) != self._norm_ws_name(desired_sheet):
                    continue
                values = ws.get_all_values()
                if not values:
                    continue
                detected = detect_header_from_rows(values[:10])
                if not detected:
                    continue
                header_row, col_map, _ = detected
                max_col = max(col_map.values())
                non_empty_rows = 0
                latest_date = ""
                date_col = col_map.get("Date")
                for row in values[header_row:]:
                    sliced = row[:max_col]
                    if any(str(cell).strip() for cell in sliced):
                        non_empty_rows += 1
                        if date_col and date_col - 1 < len(sliced):
                            d_sort = _parse_date_sort_key(str(sliced[date_col - 1]).strip())
                            if d_sort and d_sort >= latest_date:
                                latest_date = d_sort
                candidates.append((non_empty_rows, latest_date, ws, header_row, col_map, values))

            if not candidates:
                msg_sheet = desired_sheet or "target quotation worksheet"
                raise ValueError(f"Worksheet '{msg_sheet}' not found in connected Google Sheet.")

            # Select active worksheet (target_worksheet or highest record_count)
            _, _, active_ws, header_row, col_map, values = max(
                candidates,
                key=lambda item: (item[0], item[1]),
            )
            max_col = max(col_map.values())

            if target_row is not None:
                if int(target_row) <= header_row:
                    raise ValueError(f"Row number must be at least {header_row + 1} (below header row).")
                insert_row = int(target_row)
            else:
                # Ignore Date-only pre-filled rows & trailing blank rows just like build_indexed_record()
                # so the new record is inserted strictly into the exact next quotation row.
                core_col_indices = [
                    col_idx
                    for logical, col_idx in col_map.items()
                    if logical != "Date"
                ]
                last_non_empty = header_row
                for r_idx in range(len(values), header_row, -1):
                    row = values[r_idx - 1]
                    if any(
                        1 <= c_idx <= len(row) and not is_blank(row[c_idx - 1])
                        for c_idx in core_col_indices
                    ):
                        last_non_empty = r_idx
                        break
                insert_row = last_non_empty + 1

            mob_str = str(record.get("Mob. No.") or "").strip()
            mob_val: int | str = int(mob_str) if mob_str.isdigit() else mob_str
            row_values: list[Any] = [""] * max_col
            field_values: dict[str, Any] = {
                "Salutation": str(record.get("Salutation") or "").strip(),
                "Customer": str(record["Customer"]).strip(),
                "Address": str(record["Address"]).strip(),
                "Mob. No.": mob_val,
                "E-mail": str(record.get("E-mail") or "").strip(),
                "Sales Person": str(record["Sales Person"]).strip(),
                "Offer No.": str(record["Offer No."]).strip(),
                "Dealer": str(record.get("Dealer") or "").strip(),
                "Remarks": str(record.get("Remarks") or "").strip(),
                "Date": str(record["Date"]).strip(),
            }
            for logical_col, col_idx in col_map.items():
                if 1 <= col_idx <= max_col:
                    row_values[col_idx - 1] = field_values.get(logical_col, "")

            try:
                current_row_count = int(getattr(active_ws, "row_count", 0) or 0)
                if current_row_count and insert_row > current_row_count and hasattr(active_ws, "add_rows"):
                    active_ws.add_rows(insert_row - current_row_count + 20)

                row_start = gspread.utils.rowcol_to_a1(insert_row, 1)
                row_end = gspread.utils.rowcol_to_a1(insert_row, max_col)
                active_ws.update(
                    range_name=f"{row_start}:{row_end}",
                    values=[row_values],
                    value_input_option="RAW",
                )
            except Exception as exc:
                err_low = str(exc).lower()
                if "403" in err_low or "permission" in err_low or "insufficient" in err_low:
                    sa_email = self._service_account_email()
                    hint = f" ({sa_email})" if sa_email else ""
                    raise PermissionError(
                        f"Permission denied writing to Google Sheet. Grant 'Editor' access to service account{hint}."
                    ) from exc
                raise

            self.invalidate_cache()
            self.fetch_snapshot(force_refresh=True)
            return active_ws.title, insert_row
