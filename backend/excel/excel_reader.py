"""OpenPyXL-based Excel reader with schema discovery, row indexing, and caching."""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl

from backend.catalog import (
    CANONICAL_DEALERS,
    CANONICAL_SALES_PERSONS,
    canonicalize_dealer,
    canonicalize_sales_person,
    is_dealer_name,
)
from backend.config import EXPECTED_COLUMNS, SALUTATION_OPTIONS
from backend.matching.address_matcher import extract_address_components
from backend.matching.normalizer import (
    clean_display_value,
    is_blank,
    normalize_address,
    normalize_customer_name,
    normalize_email,
    normalize_mobile_candidates,
    normalize_sales_person,
)

# Normalized header aliases -> logical column name
HEADER_ALIASES: dict[str, str] = {
    "salutation": "Salutation",
    "title": "Salutation",
    "customer": "Customer",
    "customer name": "Customer",
    "name": "Customer",
    "address": "Address",
    "mob no": "Mob. No.",
    "mob. no": "Mob. No.",
    "mob. no.": "Mob. No.",
    "mobile": "Mob. No.",
    "mobile no": "Mob. No.",
    "phone": "Mob. No.",
    "e mail": "E-mail",
    "e-mail": "E-mail",
    "email": "E-mail",
    "sales person": "Sales Person",
    "salesperson": "Sales Person",
    "salesman": "Sales Person",
    "offer no": "Offer No.",
    "offer no.": "Offer No.",
    "dealer": "Dealer",
    "remarks": "Remarks",
    "remark": "Remarks",
    "date": "Date",
}


@dataclass
class SheetSchema:
    sheet_name: str
    header_row: int
    column_map: dict[str, int]  # logical name -> 1-based column index
    raw_headers: list[str]
    record_count: int
    last_populated_row: int
    latest_date: str | None = None


@dataclass
class WorkbookData:
    file_path: Path
    primary_sheet: str
    sheets: list[SheetSchema]
    records: list[dict[str, Any]]
    sales_persons: list[str]
    dealers: list[str]
    salutations: list[str]
    primary_record_count: int
    total_scanned_records: int
    mtime_ns: int
    size_bytes: int


_CACHE: dict[str, WorkbookData] = {}


def invalidate_cache(file_path: Path | None = None) -> None:
    if file_path is None:
        _CACHE.clear()
    else:
        _CACHE.pop(str(file_path.resolve()), None)


def _norm_header_key(val: Any) -> str:
    if val is None:
        return ""
    return " ".join(str(val).strip().lower().replace(".", " ").replace("-", " ").split())


def detect_header_from_rows(
    rows: list[tuple[Any, ...] | list[Any]],
) -> tuple[int, dict[str, int], list[str]] | None:
    """Scan first 10 rows to locate the quotation header row and column positions."""
    for r_idx, row in enumerate(rows[:10], 1):
        if not row:
            continue
        col_map: dict[str, int] = {}
        for c_idx, cell_val in enumerate(row[:15], 1):
            norm_k = _norm_header_key(cell_val)
            if norm_k in HEADER_ALIASES:
                logical = HEADER_ALIASES[norm_k]
                col_map.setdefault(logical, c_idx)
        if {"Customer", "Address"}.issubset(col_map.keys()) and (
            "Mob. No." in col_map or "Sales Person" in col_map
        ):
            if "Salutation" not in col_map and col_map["Customer"] >= 2 and (row[0] is None or str(row[0]).strip() == ""):
                col_map["Salutation"] = 1
            max_col = max(col_map.values())
            raw_headers = [
                clean_display_value(row[i - 1]) if i - 1 < len(row) else ""
                for i in range(1, max_col + 1)
            ]
            return r_idx, col_map, raw_headers
    return None


def _detect_header_row(ws) -> tuple[int, dict[str, int], list[str]] | None:
    """Scan first 10 rows of an OpenPyXL worksheet to locate header row."""
    sample = list(ws.iter_rows(min_row=1, max_row=10, values_only=True))
    return detect_header_from_rows(sample)


def build_indexed_record(
    sheet_name: str,
    row_number: int,
    row_values: tuple[Any, ...] | list[Any],
    col_map: dict[str, int],
    *,
    source_label: str = "Excel",
) -> dict[str, Any] | None:
    """Convert a raw row into a normalized duplicate-engine record, or None if blank/date-only."""
    max_needed_col = max(col_map.values())
    sliced = row_values[:max_needed_col]

    core_cols = [
        col_map.get("Salutation"),
        col_map.get("Customer"),
        col_map.get("Address"),
        col_map.get("Mob. No."),
        col_map.get("E-mail"),
        col_map.get("Sales Person"),
        col_map.get("Offer No."),
        col_map.get("Dealer"),
        col_map.get("Remarks"),
    ]
    has_core_data = any(
        c is not None and c - 1 < len(sliced) and not is_blank(sliced[c - 1])
        for c in core_cols
    )
    if not has_core_data:
        return None

    def _get(logical: str) -> Any:
        c = col_map.get(logical)
        if c is None or c - 1 >= len(sliced):
            return None
        return sliced[c - 1]

    sal_raw = _get("Salutation")
    cust_raw = _get("Customer")
    addr_raw = _get("Address")
    mob_raw = _get("Mob. No.")
    email_raw = _get("E-mail")
    sp_raw = _get("Sales Person")
    offer_raw = _get("Offer No.")
    dealer_raw = _get("Dealer")
    rem_raw = _get("Remarks")
    date_raw = _get("Date")

    date_disp = _format_date_display(date_raw)
    display = {
        "Salutation": clean_display_value(sal_raw),
        "Customer": clean_display_value(cust_raw),
        "Address": clean_display_value(addr_raw),
        "Mob. No.": clean_display_value(mob_raw),
        "E-mail": clean_display_value(email_raw),
        "Sales Person": clean_display_value(sp_raw),
        "Offer No.": clean_display_value(offer_raw),
        "Dealer": clean_display_value(dealer_raw),
        "Remarks": clean_display_value(rem_raw),
        "Date": date_disp,
    }

    norm_addr = normalize_address(addr_raw)
    return {
        "_source": source_label,
        "_sheet_name": sheet_name,
        "_row_number": row_number,
        "_display": display,
        "Salutation": sal_raw,
        "Customer": cust_raw,
        "Address": addr_raw,
        "Mob. No.": mob_raw,
        "E-mail": email_raw,
        "Sales Person": sp_raw,
        "Offer No.": offer_raw,
        "Dealer": dealer_raw,
        "Remarks": rem_raw,
        "Date": date_raw,
        "_mobile_candidates": normalize_mobile_candidates(mob_raw),
        "_norm_address": norm_addr,
        "_addr_components": extract_address_components(norm_addr) if norm_addr else None,
        "_norm_sales_person": normalize_sales_person(sp_raw),
        "_norm_customer": normalize_customer_name(cust_raw),
        "_norm_email": normalize_email(email_raw),
    }


def _format_date_display(val: Any) -> str:
    if is_blank(val):
        return ""
    if isinstance(val, datetime):
        return val.strftime("%d-%m-%Y")
    if isinstance(val, date):
        return val.strftime("%d-%m-%Y")
    s = str(val).strip()
    return s


def _parse_date_sort_key(val: Any) -> str:
    if isinstance(val, (datetime, date)):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, str):
        s = val.strip()
        for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y"):
            try:
                return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
    return ""


def get_cached_workbook_data(file_path: Path) -> WorkbookData | None:
    """Return cached WorkbookData if present and up to date, without parsing disk."""
    if not file_path.exists():
        return None
    resolved = file_path.resolve()
    cached = _CACHE.get(str(resolved))
    if not cached:
        return None
    stat = resolved.stat()
    if cached.mtime_ns == stat.st_mtime_ns and cached.size_bytes == stat.st_size:
        return cached
    return None


def load_workbook_data(
    file_path: Path,
    *,
    use_cache: bool = True,
    extra_sales_persons: list[str] | None = None,
    extra_dealers: list[str] | None = None,
) -> WorkbookData:
    """Read workbook with OpenPyXL, discover schemas, index records and dropdowns."""
    resolved = file_path.resolve()
    stat = resolved.stat()
    cache_key = str(resolved)

    if use_cache and cache_key in _CACHE:
        cached = _CACHE[cache_key]
        if cached.mtime_ns == stat.st_mtime_ns and cached.size_bytes == stat.st_size:
            return _merge_custom_lists(cached, extra_sales_persons, extra_dealers)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        wb = openpyxl.load_workbook(resolved, read_only=True, data_only=True)
        base_data = _parse_open_workbook(wb, resolved, stat, cache_key)
    return _merge_custom_lists(base_data, extra_sales_persons, extra_dealers)


def _merge_custom_lists(
    base: WorkbookData,
    extra_sales_persons: list[str] | None,
    extra_dealers: list[str] | None,
) -> WorkbookData:
    if not extra_sales_persons and not extra_dealers:
        return base
    sales_set = set(base.sales_persons)
    for sp in extra_sales_persons or []:
        if sp and not is_dealer_name(sp):
            sales_set.add(canonicalize_sales_person(sp))
    dealer_set = set(base.dealers)
    for d in extra_dealers or []:
        if d:
            dealer_set.add(canonicalize_dealer(d))
    return WorkbookData(
        file_path=base.file_path,
        primary_sheet=base.primary_sheet,
        sheets=base.sheets,
        records=base.records,
        sales_persons=sorted(sales_set, key=str.lower),
        dealers=sorted(dealer_set, key=str.lower),
        salutations=base.salutations,
        primary_record_count=base.primary_record_count,
        total_scanned_records=base.total_scanned_records,
        mtime_ns=base.mtime_ns,
        size_bytes=base.size_bytes,
    )


def _parse_open_workbook(
    wb,
    resolved: Path,
    stat,
    cache_key: str,
) -> WorkbookData:
    try:
        schemas: list[SheetSchema] = []
        sheet_records: dict[str, list[dict[str, Any]]] = {}
        discovered_sales: set[str] = set()
        discovered_dealers: set[str] = set()
        discovered_salutations: set[str] = set()

        for sname in wb.sheetnames:
            ws = wb[sname]
            detected = _detect_header_row(ws)
            if not detected:
                continue
            header_row, col_map, raw_headers = detected
            max_needed_col = max(col_map.values())

            rows_list: list[dict[str, Any]] = []
            last_populated_row = header_row
            latest_date_sort = ""
            latest_date_disp: str | None = None

            for r_idx, row in enumerate(
                ws.iter_rows(min_row=header_row + 1, values_only=True), header_row + 1
            ):
                sliced = row[:max_needed_col]
                if any(not is_blank(v) for v in sliced):
                    last_populated_row = r_idx

                rec = build_indexed_record(sname, r_idx, sliced, col_map, source_label="Excel")
                if rec is None:
                    continue

                date_raw = rec["Date"]
                date_disp = rec["_display"]["Date"]
                date_sort = _parse_date_sort_key(date_raw)
                if date_sort and date_sort >= latest_date_sort:
                    latest_date_sort = date_sort
                    latest_date_disp = date_disp

                display = rec["_display"]
                if display["Salutation"] and not display["Salutation"].replace(".", "").isdigit():
                    discovered_salutations.add(display["Salutation"])
                if display["Sales Person"]:
                    if is_dealer_name(display["Sales Person"]):
                        discovered_dealers.add(canonicalize_dealer(display["Sales Person"]))
                    else:
                        discovered_sales.add(canonicalize_sales_person(display["Sales Person"]))
                if display["Dealer"]:
                    discovered_dealers.add(canonicalize_dealer(display["Dealer"]))

                rows_list.append(rec)

            schemas.append(
                SheetSchema(
                    sheet_name=sname,
                    header_row=header_row,
                    column_map=col_map,
                    raw_headers=raw_headers,
                    record_count=len(rows_list),
                    last_populated_row=last_populated_row,
                    latest_date=latest_date_disp,
                )
            )
            sheet_records[sname] = rows_list

        if not schemas:
            raise ValueError(
                "No valid quotation worksheet found. Expected columns: Customer, Address, Mob. No., Sales Person, Date."
            )

        # Pick primary active worksheet: highest record_count, breaking ties by latest_date
        primary_schema = max(
            schemas,
            key=lambda s: (
                s.record_count,
                _parse_date_sort_key(s.latest_date or ""),
            ),
        )
        primary_sheet = primary_schema.sheet_name

        # Combine records across sheets, avoiding exact mirror sheets (e.g. Sheet3)
        all_records: list[dict[str, Any]] = list(sheet_records[primary_sheet])
        primary_fingerprints = {
            (
                r["_display"]["Customer"].lower(),
                r["_display"]["Offer No."],
                r["_display"]["Address"].lower(),
            )
            for r in all_records
        }

        for s in schemas:
            if s.sheet_name == primary_sheet:
                continue
            other_rows = sheet_records[s.sheet_name]
            if not other_rows:
                continue
            # Check if this sheet is just a tiny copy/mirror of primary
            overlap = sum(
                1
                for r in other_rows
                if (
                    r["_display"]["Customer"].lower(),
                    r["_display"]["Offer No."],
                    r["_display"]["Address"].lower(),
                )
                in primary_fingerprints
            )
            if overlap == len(other_rows):
                continue
            all_records.extend(other_rows)

        # Use canonical, spell-corrected Sales Person & Dealer lists (custom additions merged on top)
        sales_set = {sp for sp in CANONICAL_SALES_PERSONS if sp and not is_dealer_name(sp)}
        dealer_set = set(CANONICAL_DEALERS)

        sal_list = list(SALUTATION_OPTIONS)
        sal_seen = {s.lower().rstrip(".") for s in sal_list}
        for s in sorted(discovered_salutations):
            if s.lower().rstrip(".") not in sal_seen:
                sal_list.append(s)
                sal_seen.add(s.lower().rstrip("."))

        result = WorkbookData(
            file_path=resolved,
            primary_sheet=primary_sheet,
            sheets=schemas,
            records=all_records,
            sales_persons=sorted(sales_set, key=str.lower),
            dealers=sorted(dealer_set, key=str.lower),
            salutations=sal_list,
            primary_record_count=primary_schema.record_count,
            total_scanned_records=len(all_records),
            mtime_ns=stat.st_mtime_ns,
            size_bytes=stat.st_size,
        )

        _CACHE[cache_key] = result
        return result
    finally:
        wb.close()
