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
        self.appended_rows: list[tuple[str, int, dict]] = []

    def is_configured(self) -> bool:
        return True

    def fetch_snapshot(self, *, force_refresh: bool = False) -> GoogleSheetSnapshot:
        return self._stub_snapshot

    def append_record(
        self,
        record: dict,
        target_sheet: str | None = None,
        target_row: int | None = None,
    ) -> tuple[str, int]:
        # Pick active worksheet matching fetch_snapshot summary (highest record_count)
        summary = self._stub_snapshot.sheets_summary or [{"sheet_name": "Start From-67378- Offer No.", "record_count": 0}]
        active_sheet = target_sheet or max(summary, key=lambda s: int(s.get("record_count", 0)))["sheet_name"]
        existing_rows = [
            r["_row_number"]
            for r in self._stub_snapshot.records
            if (r.get("_raw_sheet_title") or "") == active_sheet
        ]
        next_row = int(target_row) if target_row is not None else ((max(existing_rows) + 1) if existing_rows else 2)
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
        new_rec = build_indexed_record(
            f"Google Sheet · {active_sheet}",
            next_row,
            [
                record.get("Salutation", ""),
                record["Customer"],
                record["Address"],
                record["Mob. No."],
                record.get("E-mail", ""),
                record["Sales Person"],
                record["Offer No."],
                record.get("Dealer", ""),
                record.get("Remarks", ""),
                record["Date"],
            ],
            col_map,
            source_label="Google Sheet",
        )
        assert new_rec is not None
        new_rec["_raw_sheet_title"] = active_sheet
        self._stub_snapshot.records.append(new_rec)
        self._stub_snapshot.total_records = len(self._stub_snapshot.records)
        self._stub_snapshot.fetched_at += 1.0
        for s in self._stub_snapshot.sheets_summary:
            if s["sheet_name"] == active_sheet:
                s["record_count"] = int(s.get("record_count", 0)) + 1
        self.appended_rows.append((active_sheet, next_row, dict(record)))
        return active_sheet, next_row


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
    assert st["next_blank_row"] == 18706
    assert st["google_sheet"]["next_blank_row"] == 18706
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

    # Submit without Offer No. MUST be denied even when Google Sheet is connected
    sub_missing_offer = client.post("/api/submit", json={
        "salutation": "Mr.",
        "customer": "Fresh Buyer",
        "address": "Plot 9, Sector 18, Noida",
        "mobile": "9988776655",
        "sales_person": "Bir Singh",
        "offer_no": "",
        "date": "07-12-2026",
    }).json()
    assert sub_missing_offer["ok"] is False
    assert sub_missing_offer["status"] == "validation_error"
    assert "offer_no" in sub_missing_offer["field_errors"]
    assert stub.appended_rows == []

    # Submit WITH Offer No. adds new row directly to connected Google Sheet active worksheet and refreshes
    sub_ok = client.post("/api/submit", json={
        "salutation": "Mr.",
        "customer": "Fresh Buyer",
        "address": "Plot 9, Sector 18, Noida, Uttar Pradesh 201301",
        "mobile": "9988776655",
        "sales_person": "Bir Singh",
        "offer_no": "84509/1",
        "date": "07-12-2026",
    }).json()
    assert sub_ok["ok"] is True
    assert sub_ok["status"] == "inserted"
    assert sub_ok["storage"] == "google_sheet"
    assert sub_ok["target_sheet"] == "Start From-67378- Offer No."
    assert sub_ok["inserted_row"] == 18706
    assert sub_ok["next_blank_row"] == 18707
    assert sub_ok["record"]["Offer No."] == "84509/1"
    assert sub_ok["total_records"] == 2
    assert len(stub.appended_rows) == 1

    # /api/check still flags matching newly refreshed Google Sheet row as duplicate
    dup_recheck = client.post("/api/check", json={
        "salutation": "Mr.",
        "customer": "Fresh Buyer Duplicate",
        "address": "Plot 9, Sector 18, Noida, Uttar Pradesh 201301",
        "mobile": "9988776655",
        "sales_person": "Bir Singh",
        "offer_no": "84509/2",
        "date": "07-12-2026",
    }).json()
    assert dup_recheck["ok"] is False
    assert dup_recheck["status"] == "address_duplicate" or dup_recheck["duplicate_check"]["status"] == "high_priority_duplicate"
    assert dup_recheck["duplicate_check"]["blocked"] is True

    # Submitting with Offer No. directly saves next row even without mobile or duplicate blocking
    direct_save = client.post("/api/submit", json={
        "salutation": "",
        "customer": "Ludhiana Showroom",
        "address": "Plot 9, Sector 18, Noida, Uttar Pradesh 201301",
        "mobile": "",
        "sales_person": "Kunal Wagadre",
        "offer_no": "84509/2",
        "date": "15-12-2026",
    }).json()
    assert direct_save["ok"] is True
    assert direct_save["status"] == "inserted"
    assert direct_save["inserted_row"] == 18707
    assert direct_save["next_blank_row"] == 18708
    assert direct_save["record"]["Offer No."] == "84509/2"

    # Explicit custom target_row saves directly on that exact row number
    custom_row_resp = client.post("/api/submit", json={
        "salutation": "Mr.",
        "customer": "Explicit Row Buyer",
        "address": "Plot 10, Sector 18, Noida",
        "mobile": "9811009988",
        "sales_person": "Bir Singh",
        "offer_no": "84509/9",
        "target_row": 18720,
        "date": "15-12-2026",
    }).json()
    assert custom_row_resp["ok"] is True
    assert custom_row_resp["inserted_row"] == 18720
    assert custom_row_resp["next_blank_row"] == 18721
    assert client.get("/api/status").json()["next_blank_row"] == 18721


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

    # /api/check detects newer Google Sheet-only address duplicate, while /api/submit inserts directly when Offer No. is given
    chk_blocked = client.post("/api/check", json={
        "customer": "Different Customer",
        "address": "959, Sec-17, Faridabad",
        "mobile": "9999999992",
        "sales_person": "Bir Singh",
        "offer_no": "85999/1",
        "date": "07-12-2026",
    }).json()
    assert chk_blocked["ok"] is False
    assert chk_blocked["status"] == "address_duplicate"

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


def test_google_sheets_append_record_selects_active_worksheet_and_refreshes(tmp_path: Path, monkeypatch):
    import json
    import gspread

    class _FakeWorksheet:
        def __init__(self, title: str, rows: list[list[str]]) -> None:
            self.title = title
            self.rows = rows
            self.row_count = len(rows)
            self.updated_ranges: list[str] = []

        def get_all_values(self):
            return list(self.rows)

        def add_rows(self, count: int):
            for _ in range(count):
                self.rows.append([""] * 10)
            self.row_count = len(self.rows)

        def update(self, values, range_name=None, value_input_option="RAW"):
            self.updated_ranges.append(str(range_name))
            row_idx = int(str(range_name).split(":")[0][1:])
            while len(self.rows) < row_idx:
                self.rows.append([""] * 10)
            self.rows[row_idx - 1] = [str(v) if isinstance(v, int) else v for v in values[0]]
            return {"updatedRange": f"'{self.title}'!{range_name}"}

    ws_old = _FakeWorksheet(
        "Sheet1",
        [
            ["", "Customer", "Address", "Mob. No.", "E-mail", "Sales Person", "Offer No.", "Dealer", "Remarks", "Date"],
            ["Mr.", "Old Buyer", "Sector 1, Noida", "9811000001", "", "Sukhdev", "1001/1", "", "", "01-01-2023"],
        ],
    )
    # Include an internal completely blank gap row (row 3) AND trailing Date-only rows (rows 6-8)
    # to confirm writer NEVER inserts in a gap and ignores Date-only template rows,
    # writing strictly into row 6 right after row 5 ('86148/1').
    ws_active = _FakeWorksheet(
        "Start From-67378- Offer No.",
        [
            ["", "Customer", "Address", "Mob. No.", "E-mail", "Sales Person", "Offer No.", "Dealer", "Remarks", "Date"],
            ["Mr.", "Buyer 1", "Sector 10, Noida", "9811000002", "", "Bir Singh", "67380/1", "", "", "01-12-2026"],
            ["", "", "", "", "", "", "", "", "", ""],
            ["Ms.", "Buyer 2", "Sector 15, Noida", "9811000003", "", "Bir Singh", "86147/1", "", "", "05-12-2026"],
            ["", "Ludhiana Showroom", "House No.-1,Block-A1,South City Road,Ludhiana", "", "", "Kunal Wagadre", "86148/1", "", "", "15-12-2026"],
            ["", "", "", "", "", "", "", "", "", "15-12-2026"],
            ["", "", "", "", "", "", "", "", "", "15-12-2026"],
            ["", "", "", "", "", "", "", "", "", "15-12-2026"],
        ],
    )

    class _FakeSpreadsheet:
        title = "Quotation Details-latest"

        def worksheets(self):
            return [ws_old, ws_active]

    class _FakeClient:
        def open_by_key(self, key: str):
            assert key == "abc123"
            return _FakeSpreadsheet()

    monkeypatch.setattr(GoogleSheetsReader, "_build_credentials", lambda self: object())
    monkeypatch.setattr(gspread, "authorize", lambda creds: _FakeClient())

    creds_json = json.dumps({"type": "service_account", "client_email": "svc@example.com", "private_key": "k"})
    reader = GoogleSheetsReader(
        sheet_url="https://docs.google.com/spreadsheets/d/abc123/edit",
        credentials_json=creds_json,
        cache_path=tmp_path / "gsheet_cache.json",
        allow_env=False,
    )

    target_sheet, row_num = reader.append_record({
        "Salutation": "Mr.",
        "Customer": "New Offer Buyer",
        "Address": "Plot 12, Sector 40, Noida",
        "Mob. No.": "",
        "E-mail": "new@example.com",
        "Sales Person": "Kunal Wagadre",
        "Offer No.": "86149/1",
        "Dealer": "",
        "Remarks": "Direct save",
        "Date": "15-12-2026",
    })

    assert target_sheet == "Start From-67378- Offer No."
    assert row_num == 6
    assert ws_active.updated_ranges == ["A6:J6"]
    assert ws_active.rows[2] == ["", "", "", "", "", "", "", "", "", ""]  # Blank gap untouched
    assert ws_active.rows[5][1] == "New Offer Buyer"
    assert ws_active.rows[5][6] == "86149/1"
    snap = reader.fetch_snapshot(force_refresh=False)
    assert any(r["_row_number"] == 6 and r["_display"]["Offer No."] == "86149/1" for r in snap.records)
    assert snap.next_blank_row == 7

    # Custom target_row writes explicitly to that exact row (expanding grid if needed)
    target_sheet2, row_num2 = reader.append_record(
        {
            "Salutation": "Mr.",
            "Customer": "Custom Row Buyer",
            "Address": "Sector 20, Noida",
            "Mob. No.": "9911223344",
            "E-mail": "",
            "Sales Person": "Kunal Wagadre",
            "Offer No.": "86150/1",
            "Dealer": "",
            "Remarks": "",
            "Date": "15-12-2026",
        },
        target_row=10,
    )
    assert target_sheet2 == "Start From-67378- Offer No."
    assert row_num2 == 10
    assert ws_active.updated_ranges[-1] == "A10:J10"
    assert ws_active.rows[9][6] == "86150/1"
    snap2 = reader.fetch_snapshot(force_refresh=False)
    assert snap2.next_blank_row == 11
    # Must ONLY read/cache 'Start From-67378- Offer No.' and completely ignore 'Sheet1'
    assert [s["sheet_name"] for s in snap2.sheets_summary] == ["Start From-67378- Offer No."]
    assert all(r["_raw_sheet_title"] == "Start From-67378- Offer No." for r in snap2.records)
    assert not any(r["_display"]["Customer"] == "Old Buyer" for r in snap2.records)

    # Delete row 10 in Google Sheet and verify live refresh endpoints drop deleted rows immediately
    ws_active.rows[9] = [""] * 10
    app = create_app(
        manager=WorkbookManager(excel_path=tmp_path / "none.xlsx", data_dir=tmp_path / "wb_data"),
        sheets_reader=reader,
    )
    client = TestClient(app)
    recs_refreshed = client.get("/api/records?refresh_google_sheet=true").json()
    assert recs_refreshed["sheets"] == ["Start From-67378- Offer No."]
    assert all(item["record"]["Offer No."] != "86150/1" for item in recs_refreshed["items"])

    status_refreshed = client.get("/api/status?refresh_google_sheet=true").json()
    assert status_refreshed["next_blank_row"] == 7
    assert status_refreshed["google_sheet"]["total_records"] == 4
    chk_deleted = client.post("/api/check", json={
        "customer": "Check Deleted",
        "address": "Sector 20, Noida",
        "mobile": "9911223344",
        "sales_person": "Bir Singh",
        "date": "15-12-2026",
    }).json()
    assert chk_deleted["duplicate_check"]["mobile_matches"] == []

    # Refresh error surfaces ok=False + error instead of masking stale cache as success
    class _BrokenClient:
        def open_by_key(self, key: str):
            raise RuntimeError("simulated network timeout")

    monkeypatch.setattr(gspread, "authorize", lambda creds: _BrokenClient())
    err_refresh = client.post("/api/sheets/refresh").json()
    assert err_refresh["ok"] is False
    assert "simulated network timeout" in (err_refresh["google_sheet"].get("error") or "")
