"""Tests for read-only Google Sheets duplicate detection integration."""

from __future__ import annotations

from pathlib import Path

import openpyxl
from fastapi.testclient import TestClient

from backend.excel.excel_reader import build_indexed_record
from backend.excel.workbook_manager import WorkbookManager
from backend.main import create_app
from backend.sheets.google_sheets_reader import (
    GoogleSheetSnapshot,
    GoogleSheetsReader,
    extract_spreadsheet_id,
)


class _StubSheetsReader(GoogleSheetsReader):
    def __init__(self, snapshot: GoogleSheetSnapshot) -> None:
        super().__init__(sheet_url="https://docs.google.com/spreadsheets/d/abc123/edit", cache_ttl_seconds=60)
        self._stub_snapshot = snapshot

    def is_configured(self) -> bool:
        return True

    def fetch_snapshot(self, *, force_refresh: bool = False) -> GoogleSheetSnapshot:
        return self._stub_snapshot


def _make_gs_record(row_num: int, customer: str, address: str, mobile: str, sp: str, sheet_title: str = "Start From-67378- Offer No."):
    col_map = {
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
    rec = build_indexed_record(
        f"Google Sheet · {sheet_title}",
        row_num,
        ["Mr.", customer, address, mobile, "", sp, "85991/1", "", "", "07-12-2026"],
        col_map,
        source_label="Google Sheet",
    )
    assert rec is not None
    rec["_raw_sheet_title"] = sheet_title
    return rec


def test_extract_spreadsheet_id():
    url = "https://docs.google.com/spreadsheets/d/1e2WZS5aYr4DdkyXcURg2P3uNGPoBdIGs_qh8RHIRwMk/edit?usp=sharing"
    assert extract_spreadsheet_id(url) == "1e2WZS5aYr4DdkyXcURg2P3uNGPoBdIGs_qh8RHIRwMk"
    assert extract_spreadsheet_id("1e2WZS5aYr4DdkyXcURg2P3uNGPoBdIGs_qh8RHIRwMk") == "1e2WZS5aYr4DdkyXcURg2P3uNGPoBdIGs_qh8RHIRwMk"


def test_google_sheet_only_check_and_excel_save_requirement(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    manager = WorkbookManager(excel_path=data_dir / "missing.xlsx", data_dir=data_dir)

    gs_rec = _make_gs_record(
        18705,
        "CA Tarun Gupta",
        "959, Sector-17, Faridabad",
        "9810115163",
        "Vivek Lingel",
    )
    stub = _StubSheetsReader(
        GoogleSheetSnapshot(
            connected=True,
            spreadsheet_title="Quotation Details-latest",
            spreadsheet_id="abc123",
            sheets_summary=[{"sheet_name": "Start From-67378- Offer No.", "record_count": 1}],
            records=[gs_rec],
            total_records=1,
        )
    )
    client = TestClient(create_app(manager=manager, sheets_reader=stub))

    st = client.get("/api/status").json()
    assert st["workbook_available"] is False
    assert st["google_sheet"]["connected"] is True
    assert st["google_sheet"]["total_records"] == 1
    assert "Abhishek Pathak" in st["sales_persons"]

    # Check detects duplicate from Google Sheet even with no Excel file uploaded
    chk = client.post("/api/check", json={
        "salutation": "Mr.",
        "customer": "Tarun Gupta",
        "address": "Sector 17, Faridabad",
        "mobile": "9810115163",
        "sales_person": "Bir Singh",
        "date": "07-12-2026",
    }).json()
    assert chk["status"] == "mobile_duplicate"
    assert chk["duplicate_check"]["blocked"] is True
    assert chk["duplicate_check"]["mobile_matches"][0]["sheet_name"] == "Google Sheet · Start From-67378- Offer No."
    assert chk["duplicate_check"]["mobile_matches"][0]["row_number"] == 18705

    # Submit requires an active Excel workbook to append to
    sub = client.post("/api/submit", json={
        "salutation": "Mr.",
        "customer": "Fresh Buyer",
        "address": "Plot 9, Sector 18, Noida",
        "mobile": "9988776655",
        "sales_person": "Bir Singh",
        "date": "07-12-2026",
    }).json()
    assert sub["ok"] is False
    assert sub["status"] == "workbook_unavailable"


def test_combined_excel_and_google_sheet_dedup_and_refresh(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    excel_path = data_dir / "Quotation Details-latest.xlsx"

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Start From-67378- Offer No."
    ws.append([None, "Customer", "Address", "Mob. No.", "E-mail", "Sales Person", "Offer No.", "Dealer", "Remarks", "Date"])
    ws.append(["Mr.", "Existing Excel", "House 1, Sector 4, Panchkula", 9876141557, "", "Sukhdev", "61385/1", "", "", "08-07-2023"])
    wb.save(excel_path)
    wb.close()

    manager = WorkbookManager(excel_path=excel_path, data_dir=data_dir)
    # Row 2 matches Excel identically (should be deduplicated), Row 18705 is newer in Google Sheet
    gs_dup_hist = _make_gs_record(2, "Existing Excel", "House 1, Sector 4, Panchkula", "9876141557", "Sukhdev")
    gs_new = _make_gs_record(18705, "CA Tarun Gupta", "959, Sector-17, Faridabad", "9810115163", "Vivek Lingel")

    stub = _StubSheetsReader(
        GoogleSheetSnapshot(
            connected=True,
            spreadsheet_title="Quotation Details-latest",
            spreadsheet_id="abc123",
            sheets_summary=[{"sheet_name": "Start From-67378- Offer No.", "record_count": 2}],
            records=[gs_dup_hist, gs_new],
            total_records=2,
        )
    )
    client = TestClient(create_app(manager=manager, sheets_reader=stub))

    # Historical row should only appear ONCE (not duplicated across Excel + Google Sheet)
    chk_hist = client.post("/api/check", json={
        "customer": "Any",
        "address": "Sector 10, Noida",
        "mobile": "9876141557",
        "sales_person": "Bir Singh",
        "date": "07-12-2026",
    }).json()
    assert len(chk_hist["duplicate_check"]["mobile_matches"]) == 1

    # Newer Google Sheet-only record blocks submit to Excel
    sub_blocked = client.post("/api/submit", json={
        "customer": "Tarun",
        "address": "Sector 10, Noida",
        "mobile": "9810115163",
        "sales_person": "Bir Singh",
        "date": "07-12-2026",
    }).json()
    assert sub_blocked["ok"] is False
    assert sub_blocked["status"] == "mobile_duplicate"

    # Refresh endpoint works
    ref = client.post("/api/sheets/refresh")
    assert ref.status_code == 200
    assert ref.json()["google_sheet"]["total_records"] == 2
