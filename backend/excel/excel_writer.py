"""Safe atomic OpenPyXL workbook writer with backups and validation."""

from __future__ import annotations

import os
import shutil
import warnings
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl

from backend.excel.excel_reader import _detect_header_row, invalidate_cache
from backend.matching.normalizer import is_blank


def _prune_old_backups(backup_dir: Path, stem: str, keep: int = 20) -> None:
    backups = sorted(
        backup_dir.glob(f"{stem}_*.xlsx"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in backups[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def create_backup(active_path: Path, backup_dir: Path) -> Path:
    """Create a timestamped backup of the active workbook before modifying it."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_path = backup_dir / f"{active_path.stem}_{ts}.xlsx"
    shutil.copy2(active_path, backup_path)
    _prune_old_backups(backup_dir, active_path.stem)
    return backup_path


def _find_append_row(ws, header_row: int, max_col: int) -> int:
    """Find the first safe row after the last populated cell in columns 1..max_col."""
    last_non_empty = header_row
    for r_idx in range(ws.max_row, header_row, -1):
        has_val = False
        for c_idx in range(1, max_col + 1):
            val = ws.cell(row=r_idx, column=c_idx).value
            if not is_blank(val):
                has_val = True
                break
        if has_val:
            last_non_empty = r_idx
            break
    return last_non_empty + 1


def _parse_submission_date(value: str | date | datetime) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    s = str(value).strip()
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise ValueError(f"Invalid date '{value}'. Expected DD-MM-YYYY or YYYY-MM-DD.")


def append_record_safely(
    active_path: Path,
    backup_dir: Path,
    target_sheet: str,
    record: dict[str, Any],
    target_row: int | None = None,
) -> tuple[int, Path]:
    """Safely append one customer record to the active workbook.

    Steps:
    1. Backup existing workbook.
    2. Copy workbook to temporary file in same directory.
    3. Load temp workbook with OpenPyXL (preserving all sheets & formatting).
    4. Append record in exact discovered column order, keeping Offer No. blank.
    5. Save temp workbook.
    6. Re-open and validate saved temp workbook.
    7. Atomically replace active workbook via os.replace.
    """
    if not active_path.exists():
        raise FileNotFoundError(f"Active workbook not found at {active_path}")

    backup_path = create_backup(active_path, backup_dir)
    tmp_path = active_path.with_name(f".{active_path.stem}.{os.getpid()}.tmp.xlsx")

    try:
        shutil.copy2(active_path, tmp_path)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            wb = openpyxl.load_workbook(tmp_path)

        if target_sheet not in wb.sheetnames:
            wb.close()
            raise ValueError(f"Worksheet '{target_sheet}' not found in workbook.")

        ws = wb[target_sheet]
        detected = _detect_header_row(ws)
        if not detected:
            wb.close()
            raise ValueError(f"Could not detect quotation headers in worksheet '{target_sheet}'.")

        header_row, col_map, _ = detected
        max_col = max(col_map.values())
        if target_row is not None:
            if int(target_row) <= header_row:
                wb.close()
                raise ValueError(f"Row number must be at least {header_row + 1} (below header row).")
            insert_row = int(target_row)
        else:
            insert_row = _find_append_row(ws, header_row, max_col)

        date_raw = str(record.get("Date") or "").strip()
        parsed_date = _parse_submission_date(date_raw) if date_raw else None
        mob_str = str(record.get("Mob. No.") or "").strip()
        mob_val: int | str | None = int(mob_str) if mob_str.isdigit() else (mob_str or None)

        values_to_write: dict[str, Any] = {
            "Salutation": (str(record.get("Salutation") or "").strip() or None),
            "Customer": (str(record.get("Customer") or "").strip() or None),
            "Address": (str(record.get("Address") or "").strip() or None),
            "Mob. No.": mob_val,
            "E-mail": (str(record["E-mail"]).strip() or None) if record.get("E-mail") else None,
            "Sales Person": (str(record.get("Sales Person") or "").strip() or None),
            "Offer No.": (str(record["Offer No."]).strip() or None) if record.get("Offer No.") else None,
            "Dealer": (str(record["Dealer"]).strip() or None) if record.get("Dealer") else None,
            "Remarks": (str(record["Remarks"]).strip() or None) if record.get("Remarks") else None,
            "Date": parsed_date,
        }

        for logical_col, col_idx in col_map.items():
            cell = ws.cell(row=insert_row, column=col_idx)
            val = values_to_write.get(logical_col)
            cell.value = val
            if logical_col == "Mob. No." and isinstance(val, int):
                cell.number_format = "0"
            elif logical_col == "Date" and val is not None:
                cell.number_format = "dd-mm-yyyy"

        wb.save(tmp_path)
        wb.close()

        # Validate saved temporary workbook before replacing active file
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            verify_wb = openpyxl.load_workbook(tmp_path, read_only=True, data_only=True)
        try:
            if target_sheet not in verify_wb.sheetnames:
                raise IOError("Saved workbook failed validation: target worksheet missing.")
            vws = verify_wb[target_sheet]
            if "Offer No." in col_map and values_to_write["Offer No."]:
                written_offer = vws.cell(row=insert_row, column=col_map["Offer No."]).value
                if str(written_offer or "").strip() != str(values_to_write["Offer No."]):
                    raise IOError("Saved workbook failed validation: Offer No. mismatch after save.")
            if values_to_write["Customer"]:
                written_customer = vws.cell(row=insert_row, column=col_map["Customer"]).value
                if str(written_customer or "").strip() != values_to_write["Customer"]:
                    raise IOError("Saved workbook failed validation: customer mismatch after save.")
            if mob_val is not None:
                written_mobile = vws.cell(row=insert_row, column=col_map["Mob. No."]).value
                if str(written_mobile or "").strip() != str(mob_val):
                    raise IOError("Saved workbook failed validation: mobile mismatch after save.")
        finally:
            verify_wb.close()

        os.replace(tmp_path, active_path)
        invalidate_cache(active_path)
        return insert_row, backup_path

    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
