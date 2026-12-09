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

    # Check detects matching address from Google Sheet even with no Excel file uploaded (address-only matching)
    chk = client.post("/api/check", json={
        "salutation": "Mr.",
        "customer": "Other Customer",
        "address": "959, Sec-17, Faridabad",
        "mobile": "9899887766",
        "sales_person": "Bir Singh",
        "date": "07-12-2026",
    }).json()
    assert chk["status"] == "address_duplicate"
    assert chk["duplicate_check"]["blocked"] is True
    assert chk["duplicate_check"]["address_matches"][0]["sheet_name"] == "Google Sheet · Start From-67378- Offer No."
    assert chk["duplicate_check"]["address_matches"][0]["row_number"] == 18705
    # Non-address details returned as record info
    assert chk["duplicate_check"]["address_matches"][0]["record"]["Mob. No."] == "9810115163"
    assert chk["duplicate_check"]["address_matches"][0]["record"]["Customer"] == "CA Tarun Gupta"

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
        "address": "House 1, Sector 4, Panchkula",
        "mobile": "9999999991",
        "sales_person": "Bir Singh",
        "date": "07-12-2026",
    }).json()
    assert len(chk_hist["duplicate_check"]["address_matches"]) == 1

    # Newer Google Sheet-only record blocks submit to Excel by address
    sub_blocked = client.post("/api/submit", json={
        "customer": "Different Customer",
        "address": "959, Sec-17, Faridabad",
        "mobile": "9999999992",
        "sales_person": "Bir Singh",
        "date": "07-12-2026",
    }).json()
    assert sub_blocked["ok"] is False
    assert sub_blocked["status"] == "address_duplicate"

    # Refresh endpoint works
    ref = client.post("/api/sheets/refresh")
    assert ref.status_code == 200
    assert ref.json()["google_sheet"]["total_records"] == 2

    # View All Data endpoint supports search, filter, and pagination
    recs_all = client.get("/api/records?order=newest&page=1&page_size=50").json()
    assert recs_all["total"] == 2
    assert recs_all["items"][0]["record"]["Customer"] == "CA Tarun Gupta"
    assert recs_all["items"][0]["source"] == "Google Sheet"

    recs_search = client.get("/api/records?search=Tarun").json()
    assert recs_search["total"] == 1
    assert recs_search["items"][0]["row_number"] == 18705

    # Per-column filtering works across all columns
    assert client.get("/api/records?row_number=18705").json()["total"] == 1
    assert client.get("/api/records?source=excel").json()["total"] == 1
    assert client.get("/api/records?source=google_sheet").json()["total"] == 1
    assert client.get("/api/records?salutation=Mr").json()["total"] == 2
    assert client.get("/api/records?customer=tarun").json()["items"][0]["row_number"] == 18705
    assert client.get("/api/records?address=faridabad").json()["items"][0]["row_number"] == 18705
    assert client.get("/api/records?mobile=9810115163").json()["items"][0]["row_number"] == 18705
    assert client.get("/api/records?sales_person=vivek").json()["items"][0]["row_number"] == 18705
    assert client.get("/api/records?sales_person=sukhdev").json()["items"][0]["row_number"] == 2
    assert client.get("/api/records?offer_no=85991").json()["items"][0]["row_number"] == 18705
    assert client.get("/api/records?date=07-12-2026").json()["items"][0]["row_number"] == 18705
    assert client.get("/api/records?customer=Tarun&mobile=9876141557").json()["total"] == 0


def test_local_render_cache_save_and_reload(tmp_path: Path):
    cache_file = tmp_path / "gsheet_cache.json"
    reader = GoogleSheetsReader(
        sheet_url="https://docs.google.com/spreadsheets/d/abc123/edit",
        cache_path=cache_file,
    )
    gs_rec = _make_gs_record(10, "Cached Customer", "Sector 14, Gurugram", "9811112222", "Bir Singh")
    snap = GoogleSheetSnapshot(
        connected=True,
        spreadsheet_title="Quotation Details-latest",
        spreadsheet_id="abc123",
        sheets_summary=[{"sheet_name": "Start From-67378- Offer No.", "record_count": 1}],
        records=[gs_rec],
        total_records=1,
        synced_at_iso="07-12-2026 03:20:00 PM",
    )
    reader._save_local_cache(snap)
    assert cache_file.exists()

    # Simulate app restart with a fresh GoogleSheetsReader loading from local Render cache
    reader2 = GoogleSheetsReader(
        sheet_url="https://docs.google.com/spreadsheets/d/abc123/edit",
        cache_path=cache_file,
    )
    loaded = reader2._load_local_cache()
    assert loaded is not None
    assert loaded.connected is True
    assert loaded.from_local_cache is True
    assert loaded.total_records == 1
    assert loaded.records[0]["_display"]["Customer"] == "Cached Customer"


def test_workbook_manager_never_fetches_from_repo_root():
    manager = WorkbookManager()
    assert manager.active_path.parent == manager.data_dir


def test_connect_button_always_visible_and_needs_credentials_handled(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    manager = WorkbookManager(excel_path=data_dir / "missing.xlsx", data_dir=data_dir)
    unconfigured_reader = GoogleSheetsReader(
        sheet_url="https://docs.google.com/spreadsheets/d/abc123/edit",
        credentials_json="",
        cache_path=data_dir / "gsheet_cache.json",
        saved_credentials_path=data_dir / "google_credentials.json",
        saved_config_path=data_dir / "google_sheet_config.json",
        allow_env=False,
    )
    client = TestClient(create_app(manager=manager, sheets_reader=unconfigured_reader))

    html = client.get("/").text
    assert 'id="syncSheetBtn" class="btn btn-secondary"' in html

    ref = client.post("/api/sheets/refresh").json()
    assert ref["ok"] is False
    assert ref["needs_credentials"] is True

    # Invalid JSON rejected cleanly
    bad = client.post(
        "/api/sheets/connect",
        data={"sheet_url": "https://docs.google.com/spreadsheets/d/abc123/edit", "credentials_json": "not-json"},
    )
    assert bad.status_code == 400


def test_malformed_sheet_url_falls_back_and_runtime_env_detected(tmp_path: Path, monkeypatch):
    assert extract_spreadsheet_id("https://docs.google.com/spreadsheets/dg2P3uNGPoBdIGp=sharing") == ""
    assert extract_spreadsheet_id("https://docs.google.com/spreadsheets/d/1e2WZS5aYr4DdkyXcURg2P3uNGPoBdIGs_qh8RHIRwMk/edit?") == "1e2WZS5aYr4DdkyXcURg2P3uNGPoBdIGs_qh8RHIRwMk"
    monkeypatch.setenv("GOOGLE_SHEET_URL", "https://docs.google.com/spreadsheets/dg2P3uNGPoBdIGp=sharing")
    monkeypatch.setenv(
        "GOOGLE_CREDENTIALS",
        '{"type": "service_account", "private_key": "k", "client_email": "x@y.iam.gserviceaccount.com"}',
    )
    # Even if saved files exist, Render env vars take priority as default
    saved_creds = tmp_path / "saved.json"
    saved_creds.write_text('{"type": "service_account", "private_key": "old"}', encoding="utf-8")
    reader = GoogleSheetsReader(
        credentials_json="",
        cache_path=tmp_path / "cache.json",
        saved_credentials_path=saved_creds,
        saved_config_path=tmp_path / "cfg.json",
    )
    assert reader.spreadsheet_id == "1e2WZS5aYr4DdkyXcURg2P3uNGPoBdIGs_qh8RHIRwMk"
    assert reader.is_configured() is True
    assert reader.credential_source() == "env:GOOGLE_CREDENTIALS"

    # Explicit valid GOOGLE_SHEET_URL env overrides saved config
    monkeypatch.setenv("GOOGLE_SHEET_URL", "https://docs.google.com/spreadsheets/d/ENV_SHEET_ID_123/edit")
    cfg_file = tmp_path / "cfg.json"
    cfg_file.write_text('{"sheet_url": "https://docs.google.com/spreadsheets/d/SAVED_ID/edit"}', encoding="utf-8")
    assert reader.spreadsheet_id == "ENV_SHEET_ID_123"


def test_individual_render_env_vars_assembly_and_key_normalization(tmp_path: Path, monkeypatch):
    from backend.sheets.google_sheets_reader import build_service_account_from_individual_env

    # Simulate copying individual JSON key/value lines with quotes/trailing commas and flattened spaces
    monkeypatch.setenv("type", '"service_account",')
    monkeypatch.setenv("project_id", '"quotation-checker",')
    monkeypatch.setenv("private_key_id", "abc123")
    monkeypatch.setenv("client_email", '"quotation-testing@quotation-checker.iam.gserviceaccount.com",')
    monkeypatch.setenv("private_key", '"-----BEGIN PRIVATE KEY----- MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKcwggSj -----END PRIVATE KEY-----",')
    monkeypatch.setenv("GOOGLE_SHEET_URL", "https://docs.google.com/spreadsheets/d/1e2WZS5aYr4DdkyXcURg2P3uNGPoBdIGs_qh8RHIRwMk/edit?")

    info, matched = build_service_account_from_individual_env()
    assert info is not None
    assert info["type"] == "service_account"
    assert info["project_id"] == "quotation-checker"
    assert info["client_email"] == "quotation-testing@quotation-checker.iam.gserviceaccount.com"
    assert info["token_uri"] == "https://oauth2.googleapis.com/token"
    assert info["private_key"].startswith("-----BEGIN PRIVATE KEY-----\n")
    assert info["private_key"].endswith("\n-----END PRIVATE KEY-----\n")
    matched_lower = {m.lower() for m in matched}
    assert "client_email" in matched_lower
    assert "private_key" in matched_lower

    reader = GoogleSheetsReader(
        cache_path=tmp_path / "cache.json",
        saved_credentials_path=tmp_path / "none.json",
        saved_config_path=tmp_path / "none_cfg.json",
    )
    assert reader.is_configured() is True
    assert reader.spreadsheet_id == "1e2WZS5aYr4DdkyXcURg2P3uNGPoBdIGs_qh8RHIRwMk"
    assert reader.credential_source().startswith("env:individual(")
