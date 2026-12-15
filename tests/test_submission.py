"""End-to-end submission, API, locking, upload, and persistence restart tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import openpyxl
from fastapi.testclient import TestClient

from backend.excel.workbook_manager import WorkbookManager
from backend.main import create_app


def _create_sample_workbook(path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Start From-67378- Offer No."
    ws.append([None, "Customer", "Address", "Mob. No.", "E-mail", "Sales Person", "Offer No.", "Dealer", "Remarks", "Date"])
    ws.append([
        "Mr.",
        "Sumit Kumar",
        "House No 25, Block B, Civil Lines, Prayagraj",
        9876141557,
        "sumit@example.com",
        "Sukhdev",
        "61385/1",
        "Haldwani Dealer",
        "",
        "08-07-2023",
    ])
    wb.save(path)
    wb.close()


def _make_client(tmp_path: Path, with_workbook: bool = True) -> tuple[TestClient, WorkbookManager]:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    excel_path = data_dir / "Quotation Details-latest.xlsx"
    if with_workbook:
        _create_sample_workbook(excel_path)
    manager = WorkbookManager(excel_path=excel_path, data_dir=data_dir)
    app = create_app(manager=manager)
    return TestClient(app), manager


def test_workbook_unavailable_and_upload_workflow(tmp_path: Path):
    client, _ = _make_client(tmp_path, with_workbook=False)

    health = client.get("/health").json()
    assert health["status"] == "ok"
    assert health["workbook_available"] is False

    # Reject non-xlsx upload
    bad_resp = client.post("/api/upload/inspect", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert bad_resp.status_code == 400

    # Valid upload inspect -> confirm
    wb_bytes_path = tmp_path / "upload_src.xlsx"
    _create_sample_workbook(wb_bytes_path)
    inspect_resp = client.post(
        "/api/upload/inspect",
        files={"file": ("Quotation Details-latest.xlsx", wb_bytes_path.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert inspect_resp.status_code == 200
    preview = inspect_resp.json()
    assert preview["primary_sheet"] == "Start From-67378- Offer No."
    assert preview["record_count"] == 1

    confirm_resp = client.post("/api/upload/confirm", json={"staging_token": preview["staging_token"]})
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["total_records"] == 1

    assert client.get("/health").json()["workbook_available"] is True


def test_submission_flows_and_restart_persistence(tmp_path: Path):
    client, manager = _make_client(tmp_path, with_workbook=True)

    # 1. /api/check still detects mobile duplicates even when address differs
    dup_mob_chk = client.post("/api/check", json={
        "salutation": "Mr.",
        "customer": "Other Person",
        "address": "House 99, Sector 12, Noida",
        "mobile": "9876141557",
        "sales_person": "Bir Singh",
        "offer_no": "70001/1",
        "date": "28-11-2026",
    }).json()
    assert dup_mob_chk["ok"] is False
    assert dup_mob_chk["status"] == "mobile_duplicate"

    # 2. /api/check detects address duplicates under same or different salesperson
    dup_addr_chk = client.post("/api/check", json={
        "salutation": "Mr.",
        "customer": "Different Name",
        "address": "H.No 25, Blk B, Civil Lines, Allahabad",
        "mobile": "9111222333",
        "sales_person": "Bir Singh",
        "offer_no": "70001/3",
        "date": "28-11-2026",
    }).json()
    assert dup_addr_chk["ok"] is False
    assert dup_addr_chk["status"] == "address_duplicate"
    assert dup_addr_chk["duplicate_check"]["address_matches"][0]["record"]["Sales Person"] == "Sukhdev"

    # 3. Missing Offer No. MUST deny saving via /api/submit
    missing_offer = client.post("/api/submit", json={
        "salutation": "Ms.",
        "customer": "Priya Nair",
        "address": "Flat 402, Green Park Extension, New Delhi 110016",
        "mobile": "9811223344",
        "email": "priya@example.com",
        "sales_person": "Bir Singh",
        "offer_no": "",
        "date": "28-11-2026",
    }).json()
    assert missing_offer["ok"] is False
    assert missing_offer["status"] == "validation_error"
    assert "offer_no" in missing_offer["field_errors"]

    # 4. Saving WITH Offer No. adds record directly even without mobile/validation blocking
    direct_dup_save = client.post("/api/submit", json={
        "salutation": "",
        "customer": "Ludhiana Showroom",
        "address": "House No 25, Block B, Civil Lines, Prayagraj",
        "mobile": "",
        "sales_person": "Bir Singh",
        "offer_no": "70001/4",
        "date": "28-11-2026",
    }).json()
    assert direct_dup_save["ok"] is True
    assert direct_dup_save["status"] == "inserted"
    assert direct_dup_save["inserted_row"] == 3
    assert direct_dup_save["record"]["Offer No."] == "70001/4"

    # 5. Another customer inserted sequentially at next row 4
    ok_resp = client.post("/api/submit", json={
        "salutation": "Ms.",
        "customer": "Priya Nair",
        "address": "Flat 402, Green Park Extension, New Delhi 110016",
        "mobile": "9811223344",
        "email": "priya@example.com",
        "sales_person": "Bir Singh",
        "offer_no": "70002/1",
        "dealer": "Shubh Décor",
        "remarks": "First visit",
        "date": "28-11-2026",
    }).json()
    assert ok_resp["ok"] is True
    assert ok_resp["status"] == "inserted"
    assert ok_resp["inserted_row"] == 4
    assert ok_resp["record"]["Offer No."] == "70002/1"
    assert ok_resp["total_records"] == 3

    # 6. Download updated Excel works
    dl = client.get("/api/download")
    assert dl.status_code == 200
    assert len(dl.content) > 1000

    # 7. Simulate app restart on same persistent data_dir
    new_manager = WorkbookManager(excel_path=manager.active_path, data_dir=manager.data_dir)
    new_client = TestClient(create_app(manager=new_manager))
    status = new_client.get("/api/status").json()
    assert status["workbook_available"] is True
    assert status["total_records"] == 3


def test_dealer_cannot_be_added_as_sales_person(tmp_path: Path):
    client, _ = _make_client(tmp_path, with_workbook=True)
    resp = client.post("/api/catalog/add", json={"kind": "sales_person", "name": "Haldwani Dealer"})
    assert resp.status_code == 400


def test_simultaneous_duplicate_submission_blocked_by_lock(tmp_path: Path):
    client, _ = _make_client(tmp_path, with_workbook=True)
    payload = {
        "salutation": "Mr.",
        "customer": "Concurrent Buyer",
        "address": "Plot 77, Sector 45, Gurugram 122003",
        "mobile": "9899887766",
        "sales_person": "Rajat Jain",
        "offer_no": "70003/1",
        "date": "28-11-2026",
    }

    def _send():
        return client.post("/api/submit", json=payload).json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        r1, r2 = list(pool.map(lambda _: _send(), range(2)))

    assert r1["status"] == "inserted"
    assert r2["status"] == "inserted"
    assert sorted([r1["inserted_row"], r2["inserted_row"]]) == [3, 4]
