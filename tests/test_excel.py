"""Excel reading, schema discovery, dropdown hygiene, and safe appending tests."""

from __future__ import annotations

import shutil
from pathlib import Path

import openpyxl
import pytest

from backend.catalog import is_dealer_name
from backend.excel.excel_reader import load_workbook_data
from backend.excel.excel_writer import append_record_safely

SOURCE_WORKBOOK = Path(__file__).resolve().parent.parent / "Quotation Details-latest.xlsx"


@pytest.fixture(scope="module")
def real_wb_data():
    if not SOURCE_WORKBOOK.exists():
        pytest.skip("Supplied Quotation Details-latest.xlsx not present")
    return load_workbook_data(SOURCE_WORKBOOK, use_cache=True)


def test_load_supplied_workbook_and_headers(real_wb_data):
    wb_data = real_wb_data
    assert wb_data.primary_sheet == "Start From-67378- Offer No."
    assert wb_data.primary_record_count > 18000
    assert wb_data.total_scanned_records > wb_data.primary_record_count

    primary_schema = next(s for s in wb_data.sheets if s.sheet_name == wb_data.primary_sheet)
    assert primary_schema.header_row == 1
    assert primary_schema.column_map["Customer"] == 2
    assert primary_schema.column_map["Address"] == 3
    assert primary_schema.column_map["Mob. No."] == 4
    assert primary_schema.column_map["Sales Person"] == 6
    assert primary_schema.column_map["Offer No."] == 7
    assert primary_schema.column_map["Dealer"] == 8
    assert primary_schema.column_map["Date"] == 10


def test_exact_row_numbers_from_supplied_workbook(real_wb_data):
    wb_data = real_wb_data
    # Row 2 in 'Start From-67378- Offer No.' is Arch. Parvesh
    row2 = next(
        r for r in wb_data.records
        if r["_sheet_name"] == "Start From-67378- Offer No." and r["_row_number"] == 2
    )
    assert row2["_display"]["Customer"] == "Parvesh"
    assert row2["_display"]["Sales Person"] == "Praphul"
    assert row2["_display"]["Offer No."] == "67380/1"

    # Row 2 in 'Sheet1' is Sumit Kumar, Mob 9876141557
    sheet1_row2 = next(
        r for r in wb_data.records
        if r["_sheet_name"] == "Sheet1" and r["_row_number"] == 2
    )
    assert sheet1_row2["_display"]["Customer"] == "Sumit Kumar"
    assert sheet1_row2["_display"]["Mob. No."] == "9876141557"


def test_dropdown_values_exclude_dealers_from_sales_person(real_wb_data):
    wb_data = real_wb_data
    assert len(wb_data.sales_persons) > 50
    assert len(wb_data.dealers) > 40
    for sp in wb_data.sales_persons:
        assert not is_dealer_name(sp), f"Dealer '{sp}' leaked into sales_persons list!"


def test_append_without_losing_existing_records(tmp_path: Path):
    wb_path = tmp_path / "test_quotes.xlsx"
    backup_dir = tmp_path / "backups"

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Quotations"
    ws.append([None, "Customer", "Address", "Mob. No.", "E-mail", "Sales Person", "Offer No.", "Dealer", "Remarks", "Date"])
    ws.append(["Mr.", "Existing One", "D-52 Prashant Vihar Delhi", 9811067540, None, "Praphul", "67422/1", "Shubh Décor", None, "13-05-2024"])
    wb.save(wb_path)
    wb.close()

    inserted_row, backup_path = append_record_safely(
        active_path=wb_path,
        backup_dir=backup_dir,
        target_sheet="Quotations",
        record={
            "Salutation": "Mrs.",
            "Customer": "New Customer",
            "Address": "Block B, Civil Lines, Prayagraj",
            "Mob. No.": "9876543210",
            "E-mail": "new@example.com",
            "Sales Person": "Ravish Tiwari",
            "Offer No.": "",
            "Dealer": "Haldwani Dealer",
            "Remarks": "Test note",
            "Date": "28-11-2026",
        },
    )

    assert inserted_row == 3
    assert backup_path.exists()

    wb_after = load_workbook_data(wb_path, use_cache=False)
    assert wb_after.primary_record_count == 2
    assert wb_after.records[0]["_display"]["Customer"] == "Existing One"
    assert wb_after.records[1]["_display"]["Customer"] == "New Customer"
    assert wb_after.records[1]["_display"]["Offer No."] == ""
    assert wb_after.records[1]["_display"]["Date"] == "28-11-2026"


def test_append_on_copy_of_real_workbook(tmp_path: Path):
    if not SOURCE_WORKBOOK.exists():
        pytest.skip("Supplied Quotation Details-latest.xlsx not present")

    copy_path = tmp_path / "real_copy.xlsx"
    shutil.copy2(SOURCE_WORKBOOK, copy_path)
    before = load_workbook_data(copy_path, use_cache=False)

    inserted_row, _ = append_record_safely(
        active_path=copy_path,
        backup_dir=tmp_path / "backups",
        target_sheet=before.primary_sheet,
        record={
            "Salutation": "Mr.",
            "Customer": "Integration Probe Customer",
            "Address": "Plot 44, Sector 18, Gurugram, Haryana 122015",
            "Mob. No.": "9123456780",
            "E-mail": "",
            "Sales Person": "Bir Singh",
            "Offer No.": "",
            "Dealer": "",
            "Remarks": "",
            "Date": "28-11-2026",
        },
    )

    after = load_workbook_data(copy_path, use_cache=False)
    assert after.primary_record_count == before.primary_record_count + 1
    assert inserted_row > 18494
    assert inserted_row < 18600  # Did not jump past 500 blank rows to 19054
