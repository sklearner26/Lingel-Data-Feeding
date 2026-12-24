"""Submission orchestration: validation, locked re-read, duplicate detection, and safe append."""

from __future__ import annotations

import re
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

from backend.catalog import (
    CANONICAL_DEALERS,
    CANONICAL_SALES_PERSONS,
    canonicalize_dealer,
    canonicalize_sales_person,
    is_dealer_name,
)
from backend.excel.excel_writer import append_record_safely
from backend.excel.workbook_manager import WorkbookManager
from backend.matching.duplicate_engine import DuplicateCheckResult, RecordIndex, run_duplicate_detection
from backend.matching.index_manager import IndexManager
from backend.matching.normalizer import normalize_mobile_candidates
from backend.sheets.google_sheets_reader import (
    GoogleSheetSnapshot,
    GoogleSheetsReader,
    compute_snapshot_next_row,
)
from backend.validators.address_validator import AddressValidationResult, validate_address
from backend.validators.mobile_validator import validate_indian_mobile

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def _serialize_address_validation(res: AddressValidationResult) -> dict[str, Any]:
    return {
        "valid": res.valid,
        "is_structurally_complete": res.is_structurally_complete,
        "detected_city": res.detected_city,
        "detected_state": res.detected_state,
        "detected_pin": res.detected_pin,
        "pin_valid": res.pin_valid,
        "has_specific_locality": res.has_specific_locality,
        "missing_components": res.missing_components,
        "spelling_suggestions": [asdict(s) for s in res.spelling_suggestions],
        "suggested_address": res.suggested_address,
        "warnings": res.warnings,
        "notice": res.notice,
    }


def _serialize_duplicate_result(res: DuplicateCheckResult) -> dict[str, Any]:
    return {
        "status": res.status,
        "blocked": res.blocked,
        "requires_manual_review": res.requires_manual_review,
        "summary": res.summary,
        "prioritized_matches": res.prioritized_matches,
        "high_priority_matches": [asdict(m) for m in res.high_priority_matches],
        "mobile_matches": [asdict(m) for m in res.mobile_matches],
        "address_matches": [asdict(m) for m in res.address_matches],
        "weak_matches": [asdict(m) for m in res.weak_matches],
        "suspicious_matches": [asdict(s) for s in res.suspicious_matches],
        "diagnostics": res.diagnostics,
    }


def _validate_fields(
    payload: dict[str, Any],
    allowed_sales_persons: list[str],
    allowed_dealers: list[str],
    *,
    require_offer_no: bool = False,
) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
    """Validate incoming form payload and return (field_errors, cleaned_data, address_validation)."""
    errors: dict[str, str] = {}

    salutation = " ".join(str(payload.get("salutation") or "").strip().split())
    customer = " ".join(str(payload.get("customer") or "").strip().split())
    address = " ".join(str(payload.get("address") or "").strip().split())
    mobile_raw = str(payload.get("mobile") or "").strip()
    email = str(payload.get("email") or "").strip()
    sales_person_raw = " ".join(str(payload.get("sales_person") or "").strip().split())
    offer_no = " ".join(str(payload.get("offer_no") or "").strip().split())
    dealer_raw = " ".join(str(payload.get("dealer") or "").strip().split())
    remarks = " ".join(str(payload.get("remarks") or "").strip().split())
    date_raw = str(payload.get("date") or "").strip()

    if not customer:
        errors["customer"] = "Customer name is required."

    addr_val = validate_address(address)
    if not addr_val.valid:
        errors["address"] = "Address is required and cannot be empty."

    mob_val = validate_indian_mobile(mobile_raw)
    if not mob_val.valid:
        errors["mobile"] = mob_val.error or "Invalid Indian mobile number."

    if email and not EMAIL_RE.match(email):
        errors["email"] = "Invalid e-mail format."

    # Sales Person strict dropdown validation (no dealers, no arbitrary unapproved names)
    allowed_sp_map = {s.lower(): s for s in allowed_sales_persons}
    sales_person = ""
    if not sales_person_raw:
        errors["sales_person"] = "Sales Person is required."
    elif is_dealer_name(sales_person_raw):
        errors["sales_person"] = f"'{sales_person_raw}' is a Dealer, not a Sales Person."
    else:
        cand_sp = canonicalize_sales_person(sales_person_raw)
        if cand_sp.lower() in allowed_sp_map:
            sales_person = allowed_sp_map[cand_sp.lower()]
        elif sales_person_raw.lower() in allowed_sp_map:
            sales_person = allowed_sp_map[sales_person_raw.lower()]
        else:
            errors["sales_person"] = (
                "Sales Person must be selected from the approved dropdown (use '+ Add New' first if new)."
            )

    # Dealer strict dropdown validation (optional field)
    allowed_dl_map = {d.lower(): d for d in allowed_dealers}
    dealer = ""
    if dealer_raw:
        cand_dl = canonicalize_dealer(dealer_raw)
        if cand_dl.lower() in allowed_dl_map:
            dealer = allowed_dl_map[cand_dl.lower()]
        elif dealer_raw.lower() in allowed_dl_map:
            dealer = allowed_dl_map[dealer_raw.lower()]
        else:
            errors["dealer"] = (
                "Dealer must be selected from the approved dropdown (use '+ Add New' first if new)."
            )

    if require_offer_no and not offer_no:
        errors["offer_no"] = "Offer No. is required before saving."

    # Date validation (DD-MM-YYYY or YYYY-MM-DD)
    formatted_date = ""
    if not date_raw:
        errors["date"] = "Date is required."
    else:
        parsed_dt = None
        for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
            try:
                parsed_dt = datetime.strptime(date_raw, fmt)
                break
            except ValueError:
                continue
        if parsed_dt is None:
            errors["date"] = "Invalid date format. Expected DD-MM-YYYY."
        else:
            formatted_date = parsed_dt.strftime("%d-%m-%Y")

    cleaned = {
        "Salutation": salutation,
        "Customer": customer,
        "Address": address,
        "Mob. No.": mob_val.normalized if mob_val.valid else mobile_raw,
        "E-mail": email,
        "Sales Person": sales_person,
        "Offer No.": offer_no,
        "Dealer": dealer,
        "Remarks": remarks,
        "Date": formatted_date,
    }
    return errors, cleaned, _serialize_address_validation(addr_val)


def _combine_records(
    excel_records: list[dict[str, Any]],
    gsheet_records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Combine Excel and Google Sheet records without duplicating identical historical rows."""
    if not gsheet_records:
        return excel_records
    if not excel_records:
        return gsheet_records

    excel_fingerprints = {
        (
            r["_sheet_name"],
            r["_row_number"],
            r["_display"]["Customer"].lower(),
            tuple(r.get("_mobile_candidates") or []),
            r.get("_norm_address", ""),
        )
        for r in excel_records
    }
    combined = list(excel_records)
    for gr in gsheet_records:
        fp = (
            gr.get("_raw_sheet_title", ""),
            gr["_row_number"],
            gr["_display"]["Customer"].lower(),
            tuple(gr.get("_mobile_candidates") or []),
            gr.get("_norm_address", ""),
        )
        if fp not in excel_fingerprints:
            combined.append(gr)
    return combined


def _build_direct_submission_record(
    payload: dict[str, Any],
    allowed_sales_persons: list[str],
    allowed_dealers: list[str],
) -> tuple[dict[str, str], dict[str, str]]:
    """Prepare record for direct save: require Offer No. only, normalize without extra validation."""
    offer_no = " ".join(str(payload.get("offer_no") or "").strip().split())
    if not offer_no:
        return {"offer_no": "Offer No. is required before saving."}, {}

    salutation = " ".join(str(payload.get("salutation") or "").strip().split())
    customer = " ".join(str(payload.get("customer") or "").strip().split())
    address = " ".join(str(payload.get("address") or "").strip().split())
    mobile_raw = str(payload.get("mobile") or "").strip()
    mob_val = validate_indian_mobile(mobile_raw)
    email = str(payload.get("email") or "").strip()
    remarks = " ".join(str(payload.get("remarks") or "").strip().split())

    sales_person_raw = " ".join(str(payload.get("sales_person") or "").strip().split())
    allowed_sp_map = {s.lower(): s for s in allowed_sales_persons}
    cand_sp = canonicalize_sales_person(sales_person_raw) if sales_person_raw else ""
    sales_person = (
        allowed_sp_map.get(cand_sp.lower())
        or allowed_sp_map.get(sales_person_raw.lower())
        or cand_sp
        or sales_person_raw
    )

    dealer_raw = " ".join(str(payload.get("dealer") or "").strip().split())
    allowed_dl_map = {d.lower(): d for d in allowed_dealers}
    cand_dl = canonicalize_dealer(dealer_raw) if dealer_raw else ""
    dealer = (
        allowed_dl_map.get(cand_dl.lower())
        or allowed_dl_map.get(dealer_raw.lower())
        or cand_dl
        or dealer_raw
    )

    date_raw = str(payload.get("date") or "").strip()
    formatted_date = ""
    if date_raw:
        for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
            try:
                formatted_date = datetime.strptime(date_raw, fmt).strftime("%d-%m-%Y")
                break
            except ValueError:
                continue
    if not formatted_date:
        formatted_date = datetime.now(timezone.utc).astimezone().strftime("%d-%m-%Y")

    cleaned = {
        "Salutation": salutation,
        "Customer": customer,
        "Address": address,
        "Mob. No.": mob_val.normalized if mob_val.valid else mobile_raw,
        "E-mail": email,
        "Sales Person": sales_person,
        "Offer No.": offer_no,
        "Dealer": dealer,
        "Remarks": remarks,
        "Date": formatted_date,
    }
    return {}, cleaned


class SubmissionService:
    """Coordinates validation, duplicate checking, and atomic Excel record insertion."""

    def __init__(
        self,
        manager: WorkbookManager,
        sheets_reader: GoogleSheetsReader | None = None,
    ) -> None:
        self.manager = manager
        self.sheets_reader = sheets_reader
        self._indexed_cache_key: tuple[Any, ...] | None = None
        self._indexed_records: list[dict[str, Any]] = []
        self._record_index: RecordIndex | None = None
        self.index_manager = IndexManager()

    def invalidate_record_index(self) -> None:
        self._indexed_cache_key = None
        self._indexed_records = []
        self._record_index = None
        self.index_manager.invalidate()

    def _get_indexed_records(
        self,
        *,
        excel_records: list[dict[str, Any]],
        excel_sig: tuple[int, int],
        gsheet_snap: GoogleSheetSnapshot | None,
    ) -> tuple[list[dict[str, Any]], RecordIndex]:
        gs_connected = bool(gsheet_snap and gsheet_snap.connected)
        gs_sig = (
            (id(gsheet_snap), gsheet_snap.total_records, gsheet_snap.fetched_at)
            if gs_connected and gsheet_snap is not None
            else None
        )
        key = (excel_sig, gs_sig)
        if self._indexed_cache_key == key and self._record_index is not None:
            return self._indexed_records, self._record_index

        all_records = _combine_records(
            excel_records,
            gsheet_snap.records if gs_connected and gsheet_snap is not None else [],
        )
        idx = RecordIndex(all_records)
        self._indexed_cache_key = key
        self._indexed_records = all_records
        self._record_index = idx
        return all_records, idx

    def _get_gsheet_snapshot(self, *, force_refresh: bool = False) -> GoogleSheetSnapshot | None:
        if self.sheets_reader is None or not self.sheets_reader.is_configured():
            return None
        return self.sheets_reader.fetch_snapshot(force_refresh=force_refresh)

    def _fallback_dropdown_lists(self) -> tuple[list[str], list[str]]:
        custom = self.manager.load_custom_entities()
        sales_set = {sp for sp in CANONICAL_SALES_PERSONS if sp and not is_dealer_name(sp)}
        for sp in custom["sales_persons"]:
            if sp and not is_dealer_name(sp):
                sales_set.add(canonicalize_sales_person(sp))
        dealer_set = set(CANONICAL_DEALERS)
        for d in custom["dealers"]:
            if d:
                dealer_set.add(canonicalize_dealer(d))
        return sorted(sales_set, key=str.lower), sorted(dealer_set, key=str.lower)

    def validate_and_check(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Validate form inputs & run duplicate detection without modifying Excel."""
        excel_available = self.manager.is_available()
        gsheet_snap = self._get_gsheet_snapshot(force_refresh=False)
        gsheet_connected = bool(gsheet_snap and gsheet_snap.connected)

        if not excel_available and not gsheet_connected:
            return {
                "ok": False,
                "status": "workbook_unavailable",
                "message": "No active Excel workbook or Google Sheet is loaded. Please upload a workbook first.",
                "field_errors": {},
            }

        if excel_available:
            wb_data = self.manager.get_workbook_data(use_cache=True)
            sales_persons = wb_data.sales_persons
            dealers = wb_data.dealers
            excel_records = wb_data.records
            excel_sig = (wb_data.mtime_ns, wb_data.size_bytes)
            primary_sheet = wb_data.primary_sheet
            total_records = wb_data.primary_record_count
        else:
            sales_persons, dealers = self._fallback_dropdown_lists()
            excel_records = []
            excel_sig = (0, 0)
            primary_sheet = None
            total_records = 0

        all_records, record_index = self._get_indexed_records(
            excel_records=excel_records,
            excel_sig=excel_sig,
            gsheet_snap=gsheet_snap,
        )
        gs_connected = bool(gsheet_snap and gsheet_snap.connected)
        gs_sig = (
            (gsheet_snap.total_records, gsheet_snap.fetched_at)
            if gs_connected and gsheet_snap is not None
            else None
        )
        site_retriever = self.index_manager.get_or_build(
            all_records,
            source_signature=(excel_sig, gs_sig),
            source_synced_at=gsheet_snap.synced_at_iso if gs_connected and gsheet_snap is not None else None,
        )

        field_errors, cleaned, addr_validation = _validate_fields(
            payload, sales_persons, dealers
        )

        dup_result = run_duplicate_detection(
            customer=cleaned["Customer"],
            address=cleaned["Address"],
            mobile=cleaned["Mob. No."],
            email=cleaned["E-mail"],
            sales_person=cleaned["Sales Person"] or str(payload.get("sales_person") or ""),
            records=all_records,
            record_index=record_index,
            site_retriever=site_retriever,
        )
        dup_result.diagnostics["index_status"] = self.index_manager.status()

        can_insert = (
            (gsheet_connected or excel_available)
            and len(field_errors) == 0
            and bool(cleaned["Offer No."])
            and not dup_result.blocked
            and not dup_result.requires_manual_review
        )

        return {
            "ok": len(field_errors) == 0 and not dup_result.blocked,
            "status": "validation_error" if field_errors else dup_result.status,
            "can_insert": can_insert,
            "excel_available": excel_available,
            "google_sheet_connected": gsheet_connected,
            "field_errors": field_errors,
            "cleaned_record": cleaned,
            "address_validation": addr_validation,
            "duplicate_check": _serialize_duplicate_result(dup_result),
            "primary_sheet": primary_sheet,
            "total_records": total_records,
        }

    def submit_record(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Acquire lock, verify Offer No. is present, and append directly as next row without duplicate/field blocking."""
        gsheet_configured = bool(self.sheets_reader is not None and self.sheets_reader.is_configured())
        excel_available = self.manager.is_available()

        if not gsheet_configured and not excel_available:
            return {
                "ok": False,
                "status": "workbook_unavailable",
                "message": "No connected Google Sheet or active Excel workbook is found. Connect Google Sheet first.",
                "field_errors": {},
            }

        with self.manager.get_lock():
            if excel_available:
                wb_data = self.manager.get_workbook_data(use_cache=False)
                sales_persons = wb_data.sales_persons
                dealers = wb_data.dealers
            else:
                wb_data = None
                sales_persons, dealers = self._fallback_dropdown_lists()

            raw_target_row = payload.get("target_row")
            parsed_target_row: int | None = None
            if raw_target_row is not None and str(raw_target_row).strip() != "":
                try:
                    parsed_target_row = int(str(raw_target_row).strip())
                except (TypeError, ValueError):
                    return {
                        "ok": False,
                        "status": "validation_error",
                        "message": "Row number must be a valid integer (2 or higher).",
                        "field_errors": {"target_row": "Row number must be a valid integer (2 or higher)."},
                    }
                if parsed_target_row < 2:
                    return {
                        "ok": False,
                        "status": "validation_error",
                        "message": "Row number must be 2 or higher (below header row).",
                        "field_errors": {"target_row": "Row number must be 2 or higher."},
                    }

            field_errors, cleaned = _build_direct_submission_record(
                payload,
                sales_persons,
                dealers,
            )

            if field_errors:
                return {
                    "ok": False,
                    "status": "validation_error",
                    "message": field_errors["offer_no"],
                    "field_errors": field_errors,
                }

            # Primary target: connected Google Sheet (next blank row or explicit target_row), refreshed immediately
            if gsheet_configured and self.sheets_reader is not None:
                try:
                    if parsed_target_row is not None:
                        target_sheet, inserted_row = self.sheets_reader.append_record(
                            cleaned, target_row=parsed_target_row
                        )
                    else:
                        target_sheet, inserted_row = self.sheets_reader.append_record(cleaned)
                    self._record_index = None
                    self._indexed_cache_key = None
                    self.index_manager.add_record_incrementally(
                        {
                            "_sheet_name": f"Google Sheet · {target_sheet}",
                            "_raw_sheet_title": target_sheet,
                            "_source": "Google Sheet",
                            "_row_number": inserted_row,
                            "_display": dict(cleaned),
                            "_mobile_candidates": normalize_mobile_candidates(cleaned.get("Mob. No.")),
                            "Address": cleaned.get("Address", ""),
                            "Mob. No.": cleaned.get("Mob. No.", ""),
                        }
                    )
                    refreshed_snap = self.sheets_reader.fetch_snapshot(force_refresh=False)
                    verified_location = self._save_verified_location(
                        payload=payload,
                        cleaned=cleaned,
                        target_sheet=target_sheet,
                        inserted_row=inserted_row,
                    )
                except Exception as exc:
                    return {
                        "ok": False,
                        "status": "file_write_failure",
                        "message": f"Failed to write record to connected Google Sheet: {exc}",
                        "field_errors": {},
                    }

                total_gs = refreshed_snap.total_records if refreshed_snap else 0
                next_sheet, next_blank = (
                    compute_snapshot_next_row(refreshed_snap)
                    if refreshed_snap is not None
                    else (target_sheet, inserted_row + 1)
                )
                return {
                    "ok": True,
                    "status": "inserted",
                    "storage": "google_sheet",
                    "message": (
                        f"Record successfully added to connected Google Sheet '{target_sheet}' "
                        f"at row {inserted_row} and refreshed."
                    ),
                    "inserted_row": inserted_row,
                    "target_sheet": target_sheet,
                    "next_blank_row": next_blank,
                    "primary_sheet": next_sheet,
                    "backup_created": None,
                    "total_records": total_gs,
                    "total_scanned_records": total_gs,
                    "google_sheet_connected": True,
                    "synced_at_iso": refreshed_snap.synced_at_iso if refreshed_snap else None,
                    "record": cleaned,
                    "verified_location": verified_location,
                }

            # Fallback only when Google Sheet is not configured (e.g., standalone local Excel workbook tests)
            assert wb_data is not None
            try:
                if parsed_target_row is not None:
                    inserted_row, backup_path = append_record_safely(
                        active_path=self.manager.active_path,
                        backup_dir=self.manager.backup_dir,
                        target_sheet=wb_data.primary_sheet,
                        record=cleaned,
                        target_row=parsed_target_row,
                    )
                else:
                    inserted_row, backup_path = append_record_safely(
                        active_path=self.manager.active_path,
                        backup_dir=self.manager.backup_dir,
                        target_sheet=wb_data.primary_sheet,
                        record=cleaned,
                    )
                self._record_index = None
                self._indexed_cache_key = None
                self.index_manager.add_record_incrementally(
                    {
                        "_sheet_name": wb_data.primary_sheet,
                        "_raw_sheet_title": wb_data.primary_sheet,
                        "_source": "Excel",
                        "_row_number": inserted_row,
                        "_display": dict(cleaned),
                        "_mobile_candidates": normalize_mobile_candidates(cleaned.get("Mob. No.")),
                        "Address": cleaned.get("Address", ""),
                        "Mob. No.": cleaned.get("Mob. No.", ""),
                    }
                )
                updated_wb = self.manager.get_workbook_data(use_cache=False)
                verified_location = self._save_verified_location(
                    payload=payload,
                    cleaned=cleaned,
                    target_sheet=wb_data.primary_sheet,
                    inserted_row=inserted_row,
                )
            except Exception as exc:
                return {
                    "ok": False,
                    "status": "file_write_failure",
                    "message": f"Failed to write record safely: {exc}",
                    "field_errors": {},
                }

            excel_next = max(
                (int(r["_row_number"]) for r in updated_wb.records if r["_sheet_name"] == wb_data.primary_sheet),
                default=1,
            ) + 1
            return {
                "ok": True,
                "status": "inserted",
                "storage": "excel",
                "message": (
                    f"Record successfully added to '{wb_data.primary_sheet}' at Excel row {inserted_row}."
                ),
                "inserted_row": inserted_row,
                "target_sheet": wb_data.primary_sheet,
                "next_blank_row": excel_next,
                "primary_sheet": wb_data.primary_sheet,
                "backup_created": backup_path.name,
                "total_records": updated_wb.primary_record_count,
                "total_scanned_records": updated_wb.total_scanned_records,
                "record": cleaned,
                "verified_location": verified_location,
            }

    def _save_verified_location(
        self,
        *,
        payload: dict[str, Any],
        cleaned: dict[str, str],
        target_sheet: str,
        inserted_row: int,
    ) -> dict[str, Any] | None:
        """Persist original address, standardized address, lat/lon & location details in DATA_DIR."""
        meta = payload.get("address_verification")
        if not isinstance(meta, dict):
            return None

        original_addr = " ".join(str(meta.get("original_address") or cleaned["Address"]).strip().split())
        standardized_addr = " ".join(str(meta.get("standardized_address") or cleaned["Address"]).strip().split())
        lat = meta.get("latitude")
        lon = meta.get("longitude")
        if lat is None and lon is None and not meta.get("location_details"):
            return None

        entry = {
            "sheet_name": target_sheet,
            "row_number": inserted_row,
            "customer": cleaned["Customer"],
            "mobile": cleaned["Mob. No."],
            "sales_person": cleaned["Sales Person"],
            "date": cleaned["Date"],
            "original_address": original_addr,
            "standardized_address": standardized_addr,
            "latitude": round(float(lat), 6) if lat is not None else None,
            "longitude": round(float(lon), 6) if lon is not None else None,
            "pin_adjusted": bool(meta.get("pin_adjusted", False)),
            "location_details": meta.get("location_details") or {},
            "saved_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        }

        loc_path = self.manager.data_dir / "verified_locations.json"
        existing: list[dict[str, Any]] = []
        if loc_path.exists():
            try:
                loaded = json.loads(loc_path.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    existing = loaded
            except Exception:
                existing = []
        existing.append(entry)
        tmp_path = loc_path.with_name(f".{loc_path.name}.{os.getpid()}.tmp")
        tmp_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_path, loc_path)
        return entry

    def list_records(
        self,
        *,
        search: str = "",
        source: str = "all",
        sheet: str = "",
        row_number: str = "",
        salutation: str = "",
        customer: str = "",
        address: str = "",
        mobile: str = "",
        email: str = "",
        sales_person: str = "",
        offer_no: str = "",
        dealer: str = "",
        remarks: str = "",
        date: str = "",
        order: str = "newest",
        page: int = 1,
        page_size: int = 50,
        refresh_google_sheet: bool = False,
    ) -> dict[str, Any]:
        """Return paginated, searchable, per-column filterable view of all cached/loaded records."""
        excel_records = (
            self.manager.get_workbook_data(use_cache=not refresh_google_sheet).records
            if self.manager.is_available()
            else []
        )
        gs_snap = self._get_gsheet_snapshot(force_refresh=refresh_google_sheet)
        if refresh_google_sheet:
            self.invalidate_record_index()
        gs_records = gs_snap.records if gs_snap and gs_snap.connected else []
        all_records = _combine_records(excel_records, gs_records)

        src_filter = source.strip().lower()
        sheet_filter = sheet.strip().lower()
        row_filter = row_number.strip().lower()
        mob_filter = " ".join(mobile.strip().lower().split())
        mob_digits = re.sub(r"\D", "", mobile) if mobile.strip() else ""
        q = " ".join(search.strip().lower().split())

        text_column_filters: list[tuple[str, str]] = [
            (col_key, " ".join(val.strip().lower().split()))
            for col_key, val in (
                ("Salutation", salutation),
                ("Customer", customer),
                ("Address", address),
                ("E-mail", email),
                ("Sales Person", sales_person),
                ("Offer No.", offer_no),
                ("Dealer", dealer),
                ("Remarks", remarks),
                ("Date", date),
            )
            if val and val.strip()
        ]

        distinct_sheets: set[str] = set()
        filtered: list[dict[str, Any]] = []

        for rec in all_records:
            raw_sheet = rec.get("_raw_sheet_title") or rec["_sheet_name"]
            distinct_sheets.add(raw_sheet)

            rec_source = rec.get("_source", "Excel")
            if src_filter == "google_sheet" and rec_source != "Google Sheet":
                continue
            if src_filter == "excel" and rec_source != "Excel":
                continue
            if sheet_filter and raw_sheet.lower() != sheet_filter:
                continue
            if row_filter and row_filter not in str(rec["_row_number"]).lower():
                continue

            disp = rec["_display"]
            if text_column_filters and any(
                needle not in disp[col_key].lower() for col_key, needle in text_column_filters
            ):
                continue

            if mob_filter:
                raw_mob_disp = disp["Mob. No."].lower()
                disp_digits = re.sub(r"\D", "", raw_mob_disp)
                cand_match = mob_digits and any(
                    mob_digits in c for c in (rec.get("_mobile_candidates") or ())
                )
                if (
                    mob_filter not in raw_mob_disp
                    and not (mob_digits and mob_digits in disp_digits)
                    and not cand_match
                ):
                    continue

            if q:
                haystack = " ".join([
                    disp["Customer"],
                    disp["Address"],
                    disp["Mob. No."],
                    disp["E-mail"],
                    disp["Sales Person"],
                    disp["Offer No."],
                    disp["Dealer"],
                    disp["Remarks"],
                    disp["Date"],
                    str(rec["_row_number"]),
                ]).lower()
                if q not in haystack:
                    continue

            filtered.append(rec)

        if order == "newest":
            filtered.reverse()

        total = len(filtered)
        safe_page_size = max(1, min(page_size, 200))
        total_pages = max(1, (total + safe_page_size - 1) // safe_page_size)
        safe_page = max(1, min(page, total_pages))
        start = (safe_page - 1) * safe_page_size
        end = start + safe_page_size

        items = [
            {
                "source": rec.get("_source", "Excel"),
                "sheet_name": rec.get("_raw_sheet_title") or rec["_sheet_name"],
                "row_number": rec["_row_number"],
                "record": rec["_display"],
            }
            for rec in filtered[start:end]
        ]

        return {
            "total": total,
            "total_all": len(all_records),
            "page": safe_page,
            "page_size": safe_page_size,
            "total_pages": total_pages,
            "sheets": sorted(distinct_sheets),
            "items": items,
        }
