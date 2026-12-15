"""Regression tests for duplicate detection priority, address matching, conflict protection, and Google Sheets caching."""

from __future__ import annotations

import openpyxl
from pathlib import Path

from backend.excel.excel_reader import build_indexed_record, load_workbook_data
from backend.excel.workbook_manager import WorkbookManager
from backend.matching.address_matcher import compute_address_similarity, extract_address_components, find_address_matches
from backend.matching.duplicate_engine import RecordIndex, run_duplicate_detection
from backend.matching.normalizer import normalize_address, normalize_sales_person
from backend.services.submission_service import SubmissionService
from backend.sheets.google_sheets_reader import GoogleSheetSnapshot, GoogleSheetsReader


def _rec(
    row_number: int,
    customer: str,
    address: str,
    sales_person: str,
    mobile: str = "",
    email: str = "",
) -> dict:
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
        "Google Sheet · Start From-67378- Offer No.",
        row_number,
        ["Mr.", customer, address, mobile, email, sales_person, "70001/1", "", "", "07-12-2026"],
        col_map,
        source_label="Google Sheet",
    )
    assert rec is not None
    rec["_raw_sheet_title"] = "Start From-67378- Offer No."
    return rec


def test_1_mobile_and_address_combined_highest_duplicacy_priority():
    records = [
        _rec(10, "Mobile Only Row", "Plot 99, Sector 62, Noida", "Bir Singh", mobile="+91 98101-69596"),
        _rec(11, "Address Strong Row", "House No. 151, Sector 4, MDC, Panchkula", "Sukhdev", mobile="9999000111"),
        _rec(12, "Mobile + Address Row", "H.No 151, Sec 4, MDC, Panchkula", "Rajat Jain", mobile="9810169596"),
        _rec(13, "Address Weak Row", "House No. 152, Sector 4, MDC, Panchkula", "Sukhdev", mobile="8888000222"),
        _rec(14, "Address Possible Row", "Sector 4, MDC, Panchkula", "Bir Singh", mobile="7777000333"),
    ]
    idx = RecordIndex(records)

    # Order MUST be:
    # 1. Both Mobile Exact + Address Similarity (row 12) at top most
    # 2. All remaining Mobile Exact matches (row 10) at first before address-only
    # 3. All remaining Address Similarity matches (row 11 strong, row 14 possible, row 13 weak) after that
    res_both = run_duplicate_detection(
        customer="New Buyer",
        address="House No. 151, Sector 4, MDC, Panchkula",
        mobile="09810169596",
        email="new@example.com",
        sales_person="Bir Singh",
        records=records,
        record_index=idx,
    )
    assert res_both.status == "high_priority_duplicate"
    assert res_both.blocked is True
    assert len(res_both.high_priority_matches) == 1
    assert res_both.high_priority_matches[0].row_number == 12
    assert res_both.high_priority_matches[0].duplicacy_priority == 1
    assert res_both.high_priority_matches[0].mobile_matched is True
    # mobile_matches itself puts the row matching BOTH (row 12) ahead of mobile-only (row 10)
    assert [m.row_number for m in res_both.mobile_matches] == [12, 10]
    assert res_both.mobile_matches[0].address_matched is True
    assert res_both.mobile_matches[1].address_matched is False
    # prioritized_matches gives exact end-to-end order: Both -> Mobile Exact -> Address Similarity
    assert [m["row_number"] for m in res_both.prioritized_matches] == [12, 10, 11, 14, 13]
    assert [m["match_source"] for m in res_both.prioritized_matches] == [
        "both",
        "mobile",
        "address",
        "address",
        "address",
    ]
    assert res_both.address_matches[0].row_number == 12  # Ranked first above row 11 (address-only)

    # Empty address index buckets + non-empty mobile match must still trigger address fallback across all records
    fallback_records = [
        _rec(20, "Mobile Only Unrelated", "Flat 1, MG Road, Bengaluru", "Bir Singh", mobile="9810169596"),
        _rec(21, "Unindexed Row", "Plot 5, Sector 99, Chandigarh", "Sukhdev", mobile="9555512345"),
    ]
    fallback_idx = RecordIndex(fallback_records)
    fallback_res = run_duplicate_detection(
        customer="Test Fallback",
        address="CompletelyUnmatchedHamlet, UnknownState",
        mobile="9810169596",
        email="",
        sales_person="Bir Singh",
        records=fallback_records,
        record_index=fallback_idx,
    )
    assert fallback_res.status == "mobile_duplicate"
    assert fallback_res.diagnostics["fallback_used"] is True
    assert fallback_res.diagnostics["records_compared"] == 2
    assert [m.row_number for m in fallback_res.mobile_matches] == [20]

    # Mobile-only match (different address) still blocks cleanly as mobile_duplicate and keeps address matches after
    res_mob_only = run_duplicate_detection(
        customer="Other Buyer",
        address="House No. 151, Sector 4, MDC, Panchkula",
        mobile="9999000111",
        email="",
        sales_person="Bir Singh",
        records=records,
        record_index=idx,
    )
    assert res_mob_only.blocked is True
    assert res_mob_only.mobile_matches[0].row_number == 11

    # Address-only strong match (different mobile) still blocks cleanly as address_duplicate
    res_addr_only = run_duplicate_detection(
        customer="New Customer",
        address="H.No 151, Sec-4, MDC, Panchkula",
        mobile="9777712345",
        email="",
        sales_person="Bir Singh",
        records=records,
        record_index=idx,
    )
    assert res_addr_only.status == "address_duplicate"
    assert res_addr_only.blocked is True
    assert res_addr_only.address_matches[0].record["Mob. No."] in {"9999000111", "9810169596"}


def test_2_same_address_different_punctuation():
    records = [
        _rec(13, "Customer A", "Add.-670, A-Block, Sec -19, Noida", "Suraj Kumar", mobile="8860415610"),
        _rec(2, "Customer B", "D-52 Prashant Vihar Delhi", "Praphul", mobile="9811000001"),
    ]
    idx = RecordIndex(records)

    res1 = run_duplicate_detection(
        customer="Customer A2",
        address="670 A Block Sector 19, Noida",
        mobile="9999000011",
        email="",
        sales_person="Suraj Kumar",
        records=records,
        record_index=idx,
    )
    assert res1.status == "address_duplicate"
    assert res1.blocked is True

    res2 = run_duplicate_detection(
        customer="Customer B2",
        address="D-52, Prashant Vihar, Delhi",
        mobile="9999000012",
        email="",
        sales_person="Praphul",
        records=records,
        record_index=idx,
    )
    assert res2.status == "address_duplicate"
    assert res2.blocked is True


def test_3_same_address_with_spelling_mistakes():
    records = [
        _rec(18, "Buyer One", "G 95a aipl Dreamcity, Ludhiana, Panjab", "Sukhdev", mobile="9478658692"),
        _rec(19, "Buyer Two", "House No 151, Sector 4, Panchkula, Haryana", "Bir Singh", mobile="9876141557"),
    ]
    idx = RecordIndex(records)

    res1 = run_duplicate_detection(
        customer="Buyer One Alt",
        address="G-95A, AIPL Dream City, Ludhiana, Punjab",
        mobile="9999111122",
        email="",
        sales_person="Sukhdev",
        records=records,
        record_index=idx,
    )
    assert res1.status == "address_duplicate"
    assert res1.blocked is True

    res2 = run_duplicate_detection(
        customer="Buyer Two Alt",
        address="House No 151, Sec 4, Panchkulla, Hry",
        mobile="9999111133",
        email="",
        sales_person="Bir Singh",
        records=records,
        record_index=idx,
    )
    assert res2.status == "address_duplicate"
    assert res2.blocked is True


def test_4_same_address_with_reordered_components():
    score, _, _ = compute_address_similarity(
        "H.N.-A3/210, Tower-5, Silver City, Sector-93, Noida",
        "Sector 93, Silver City, Tower 5, House No A3/210, Noida",
    )
    assert score >= 95.0


def test_5_same_locality_different_house_number_not_blocked():
    records = [
        _rec(30, "Neighbor A", "House No. 151, Sector 4, MDC, Panchkula", "Bir Singh", mobile="9811110001"),
        _rec(31, "Neighbor B", "House No. A-26, Sector 4, Panchkula", "Bir Singh", mobile="9811110002"),
        _rec(32, "Neighbor C", "D-52 Prashant Vihar Delhi", "Praphul", mobile="9811110003"),
    ]
    idx = RecordIndex(records)

    for addr, sp in [
        ("House No. 152, Sector 4, MDC, Panchkula", "Bir Singh"),
        ("House No. B-26, Sector 4, Panchkula", "Bir Singh"),
        ("D-53 Prashant Vihar Delhi", "Praphul"),
    ]:
        res = run_duplicate_detection(
            customer="Other Buyer",
            address=addr,
            mobile="9999222233",
            email="",
            sales_person=sp,
            records=records,
            record_index=idx,
        )
        assert res.blocked is False
        assert res.status == "clear"


def test_6_same_sector_different_customer_address_clear():
    records = [
        _rec(40, "Customer X", "Plot 12, Block A, Sector 17, Faridabad", "Vivek Lingel", mobile="9810001111"),
    ]
    idx = RecordIndex(records)
    res = run_duplicate_detection(
        customer="Customer Y",
        address="House 89, Block C, Sector 17, Faridabad",
        mobile="9810002222",
        email="",
        sales_person="Vivek Lingel",
        records=records,
        record_index=idx,
    )
    assert res.status == "clear"
    assert res.blocked is False


def test_7_incomplete_address_never_blocks_specific_property():
    records = [
        _rec(50, "Full Buyer", "House No. 151, Sector 4, MDC, Panchkula", "Bir Singh", mobile="9811223300"),
    ]
    idx = RecordIndex(records)

    res_partial = run_duplicate_detection(
        customer="Incomplete Entry",
        address="Sector 4, Panchkula",
        mobile="9811223399",
        email="",
        sales_person="Bir Singh",
        records=records,
        record_index=idx,
    )
    assert res_partial.blocked is False

    res_city_only = run_duplicate_detection(
        customer="City Only",
        address="Panchkula",
        mobile="9811223398",
        email="",
        sales_person="Bir Singh",
        records=records,
        record_index=idx,
    )
    assert res_city_only.status == "clear"


def test_8_missing_mobile_number_falls_through_cleanly_to_address_check():
    records = [
        _rec(2, "Row Without Phone", "D-52 Prashant Vihar Delhi", "Praphul", mobile=""),
        _rec(3, "Another No Phone", "Vasco", "Gowthman T", mobile=""),
    ]
    idx = RecordIndex(records)

    # New entry with missing mobile falls through to address check without matching blank mobiles
    res = run_duplicate_detection(
        customer="New Check",
        address="D-52, Prashant Vihar, New Delhi",
        mobile="",
        email="",
        sales_person="Praphul",
        records=records,
        record_index=idx,
    )
    assert res.status == "address_duplicate"
    assert res.mobile_matches == []

    # Different address with missing mobile does not match row with blank mobile
    res_clear = run_duplicate_detection(
        customer="Fresh Buyer",
        address="House 88, Block C, Sector 17, Faridabad",
        mobile="",
        email="",
        sales_person="Praphul",
        records=records,
        record_index=idx,
    )
    assert res_clear.status == "clear"


def test_9_different_pin_codes_reduce_confidence():
    score, ms, _ = compute_address_similarity(
        "House No 151, Sector 4, Panchkula 134114",
        "House No 151, Sector 4, Panchkula 134109",
    )
    assert ms["penalty"] >= 20.0
    assert score < 85.0


def test_10_new_address_with_additional_locality_city_state_pin():
    records = [
        _rec(24, "Historical 1", "Sec-56 Gurgaon", "Digvijay Sir", mobile="9940069118"),
        _rec(7, "Historical 2", "H-19,South City-2,Gurgaon", "Krishna Singh", mobile="9873778445"),
        _rec(60, "Historical 3", "House No 151, Sector 4, Panchkula", "Bir Singh", mobile="9876141557"),
    ]
    idx = RecordIndex(records)

    r1 = run_duplicate_detection(
        customer="Check 1",
        address="Sec-56, Gurgaon, Haryana",
        mobile="9999333301",
        email="",
        sales_person="Digvijay Sir",
        records=records,
        record_index=idx,
    )
    # Sector + city alone (no house/property number) flags possible review, never hard-blocks as exact property
    assert r1.status == "possible_duplicate"
    assert r1.blocked is False
    assert r1.requires_manual_review is True

    r2 = run_duplicate_detection(
        customer="Check 2",
        address="H-19, South City 2, Gurugram, Haryana",
        mobile="9999333302",
        email="",
        sales_person="Krishna Singh",
        records=records,
        record_index=idx,
    )
    assert r2.status == "address_duplicate"
    assert r2.blocked is True

    r3 = run_duplicate_detection(
        customer="Check 3",
        address="House No 151, Sector 4, MDC, Panchkula, Haryana, 134114",
        mobile="9999333303",
        email="",
        sales_person="Bir Singh",
        records=records,
        record_index=idx,
    )
    assert r3.status in {"address_duplicate", "possible_duplicate"}
    assert r3.address_matches


def test_section_9_audit_matrix_and_edge_cases():
    # Granular component extraction keeps floors, towers, and roads separate from property numbers
    c = extract_address_components(normalize_address("Plot 12, Flat 4B, 2nd Floor, Tower 5, Road No 4, Block A, Sector 40, Phase 1, Noida, UP, 201303"))
    assert "12" in c.plot_numbers
    assert "4b" in c.flat_numbers
    assert "2nd" in c.floors
    assert "tower:5" in c.buildings_towers
    assert "road:4" in c.roads
    assert "a" in c.blocks
    assert "sector:40" in c.sectors
    assert "phase:1" in c.phases
    assert "noida" in c.cities
    assert "uttar" in c.states and "pradesh" in c.states
    assert "201303" in c.pins
    assert "2nd" not in c.house_numbers
    assert "5" not in c.house_numbers
    assert "4" not in c.house_numbers

    # Matrix pairs
    s1, ms1, _ = compute_address_similarity("E-57, Sector-40, Noida", "E-57 Sector 40 Noida")
    assert s1 == 100.0 and ms1["tier"] == "strong"

    s2, ms2, _ = compute_address_similarity("E-57, Sector-40, Noida", "E 57, Sec 40, Noida")
    assert s2 >= 95.0 and ms2["tier"] == "strong"

    s3, ms3, _ = compute_address_similarity("E-57, Sector-40, Noida", "E-58, Sector-40, Noida")
    assert s3 < 85.0 and ms3["tier"] == "weak"
    assert ms3["category"] == "same_locality_different_property"

    s4, ms4, _ = compute_address_similarity("E-57, Sector-40, Noida", "Sector 40, Noida City Centre, Noida, UP, 201303")
    assert 85.0 <= s4 < 95.0
    assert ms4["tier"] == "possible"

    s5, ms5, _ = compute_address_similarity("B-12, Sector-40, Noida", "E-57, Sector-40, Noida")
    assert s5 < 85.0 and ms5["category"] == "same_locality_different_property"

    s6, ms6, _ = compute_address_similarity("Sector 40, Noida", "Sector 62, Noida")
    assert s6 < 85.0 and ms6["category"] == "conflicting_address"

    # Matching states alone (UP == UP) must NOT increase city similarity or mask different cities
    s7, ms7, _ = compute_address_similarity("Sector 40, Noida, UP", "Sector 40, Ghaziabad, UP")
    assert s7 < 70.0 and ms7["category"] == "conflicting_address"

    # Broad city mismatch -> no match
    s_city_diff, ms_cd, _ = compute_address_similarity("Noida", "Ghaziabad")
    assert s_city_diff == 0.0 and ms_cd["tier"] == "no_match"

    # Broad incomplete vs full -> possible match (Sector 40, Noida vs E-57, Sector 40, Noida)
    s_part, ms_part, _ = compute_address_similarity("Sector 40, Noida", "E-57, Sector 40, Noida")
    assert 85.0 <= s_part < 95.0 and ms_part["tier"] == "possible"

    s8, ms8, _ = compute_address_similarity("Sectr 40, Nodia", "Sector 40, Noida")
    assert 85.0 <= s8 < 95.0 and ms8["tier"] == "possible"

    s9, ms9, _ = compute_address_similarity("E-57, Sector-40, Noida", "E-57, Sector-40, Noida, 201301")
    assert 85.0 <= s9 < 95.0 and ms9["tier"] == "possible"

    # Engine-level ranking strictly by similarity (ignoring salesperson), empty address, & candidate fallback
    records = [
        _rec(101, "Existing 1", "Sector 40, Noida", "Bir Singh", mobile="9810000101"),
        _rec(102, "Existing 2", "E-57 Sector 40 Noida", "Rajat Jain", mobile="9810000102"),
        _rec(103, "Existing 3", "E-58, Sector-40, Noida", "Bir Singh", mobile="9810000103"),
        _rec(104, "Existing 4", "Sector 40, Ghaziabad", "Rajat Jain", mobile="9810000104"),
    ]
    idx = RecordIndex(records)

    # Ranking must put exact E-57 (100%) above possible Sector 40 (possible) regardless of salesperson
    multi = run_duplicate_detection(
        customer="Any Name",
        address="E 57, Sec 40, Noida",
        mobile="9999888777",
        email="any@example.com",
        sales_person="",
        records=records,
        record_index=idx,
    )
    assert multi.status == "address_duplicate"
    assert multi.blocked is True
    assert multi.address_matches[0].row_number == 102
    assert multi.address_matches[0].similarity_score == 100.0
    assert [m.row_number for m in multi.weak_matches] == [103]
    assert multi.diagnostics["candidates_retrieved"] >= 2
    assert multi.diagnostics["records_compared"] >= 2

    # Empty candidate list MUST trigger fallback rather than skipping comparisons
    fallback_hits = find_address_matches(
        "E-57, Sector 40, Noida",
        records=records,
        candidate_records=[],
        candidate_fallback=True,
    )
    assert len(fallback_hits) >= 1
    assert fallback_hits[0].row_number == 102

    # Empty address returns clear without crash
    empty_res = run_duplicate_detection(
        customer="Empty Addr",
        address="",
        mobile="",
        email="",
        sales_person="Bir Singh",
        records=records,
        record_index=idx,
    )
    assert empty_res.status == "clear"


def test_real_excel_records_address_only_matching():
    xlsx = Path("Quotation Details-latest.xlsx")
    if not xlsx.exists():
        return
    wb = load_workbook_data(xlsx, use_cache=True)
    idx = RecordIndex(wb.records)

    # Spelling variation + added state on real row ("G 95a aipl Dreamcity, Ludhiana, Panjab")
    r_spell = run_duplicate_detection(
        address="G-95A, AIPL Dream City, Ludhiana, Punjab",
        records=wb.records,
        record_index=idx,
    )
    assert r_spell.status == "address_duplicate"
    assert r_spell.diagnostics["records_compared"] > 0

    # Different house number in same locality on real row ("D-52 Prashant Vihar Delhi")
    r_diff = run_duplicate_detection(
        address="D-53, Prashant Vihar, Delhi",
        records=wb.records,
        record_index=idx,
    )
    assert r_diff.status == "clear"
    assert r_diff.blocked is False

    # Incomplete locality-only vs real row ("Prashant Vihar, Delhi") -> never hard-blocks
    r_inc = run_duplicate_detection(
        address="Prashant Vihar, Delhi",
        records=wb.records,
        record_index=idx,
    )
    assert r_inc.blocked is False

    # Broad city-only query ("Noida") -> weak broad match only, never strong/possible duplicate
    r_city = run_duplicate_detection(
        address="Noida",
        records=wb.records,
        record_index=idx,
    )
    assert r_city.status == "clear"
    assert r_city.blocked is False
    assert len(r_city.weak_matches) > 0


def test_submission_reuses_gsheet_cache_and_refreshes_index_after_insert(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    excel_path = data_dir / "Quotation Details-latest.xlsx"

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Start From-67378- Offer No."
    ws.append([None, "Customer", "Address", "Mob. No.", "E-mail", "Sales Person", "Offer No.", "Dealer", "Remarks", "Date"])
    wb.save(excel_path)
    wb.close()

    fetch_calls = {"force_true": 0, "total": 0}
    gs_rec = _rec(2, "Sheet Customer", "Sec-56 Gurgaon", "Digvijay Sir", mobile="9810112233")
    snap = GoogleSheetSnapshot(
        connected=True,
        spreadsheet_title="Quotation Details-latest",
        spreadsheet_id="abc123",
        sheets_summary=[{"sheet_name": "Start From-67378- Offer No.", "record_count": 1}],
        records=[gs_rec],
        total_records=1,
        fetched_at=100.0,
    )

    class _CountingSheetsReader(GoogleSheetsReader):
        def is_configured(self) -> bool:
            return True

        def fetch_snapshot(self, *, force_refresh: bool = False) -> GoogleSheetSnapshot:
            fetch_calls["total"] += 1
            if force_refresh:
                fetch_calls["force_true"] += 1
            return snap

        def append_record(self, record: dict, target_sheet: str | None = None) -> tuple[str, int]:
            # Duplicate pre-check inside submit_record must NOT have forced a refresh
            assert fetch_calls["force_true"] == 0
            new_rec = _rec(
                3,
                record["Customer"],
                record["Address"],
                record["Sales Person"],
                mobile=record["Mob. No."],
            )
            snap.records.append(new_rec)
            snap.total_records = len(snap.records)
            snap.fetched_at += 1.0
            return "Start From-67378- Offer No.", 3

    manager = WorkbookManager(excel_path=excel_path, data_dir=data_dir)
    service = SubmissionService(manager=manager, sheets_reader=_CountingSheetsReader(sheet_url="https://docs.google.com/spreadsheets/d/abc123/edit"))

    # Submitting a new customer must NOT trigger force_refresh=True before append,
    # and after saving to connected Google Sheet the index refreshes for immediate duplicate checks
    res = service.submit_record({
        "salutation": "Mr.",
        "customer": "Fresh Buyer",
        "address": "House No 10, Block A, Sector 14, Gurugram",
        "mobile": "9811998877",
        "sales_person": "Bir Singh",
        "offer_no": "70009/1",
        "date": "07-12-2026",
    })
    assert res["ok"] is True
    assert res["storage"] == "google_sheet"
    assert fetch_calls["force_true"] == 0

    # Immediately checking the newly inserted address must catch it via refreshed index
    chk = service.validate_and_check({
        "salutation": "Mr.",
        "customer": "Duplicate Check",
        "address": "House No 10, Block A, Sector 14, Gurugram, Haryana",
        "mobile": "9811990000",
        "sales_person": "Bir Singh",
        "date": "07-12-2026",
    })
    assert chk["status"] == "address_duplicate"
    assert chk["duplicate_check"]["blocked"] is True
