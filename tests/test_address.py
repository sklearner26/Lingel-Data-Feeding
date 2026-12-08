"""Address normalization, validation, similarity matching, and ownership conflict tests."""

from __future__ import annotations

from backend.matching.address_matcher import compute_address_similarity, extract_address_components
from backend.matching.duplicate_engine import run_duplicate_detection
from backend.matching.normalizer import normalize_address, normalize_sales_person
from backend.validators.address_validator import validate_address


def _rec(row_number: int, customer: str, address: str, sales_person: str, mobile: str = "9811111111"):
    norm_addr = normalize_address(address)
    return {
        "_sheet_name": "Start From-67378- Offer No.",
        "_row_number": row_number,
        "_display": {
            "Salutation": "Mr.",
            "Customer": customer,
            "Address": address,
            "Mob. No.": mobile,
            "E-mail": "",
            "Sales Person": sales_person,
            "Offer No.": "70000/1",
            "Dealer": "",
            "Remarks": "",
            "Date": "10-05-2025",
        },
        "Mob. No.": mobile,
        "_norm_address": norm_addr,
        "_addr_components": extract_address_components(norm_addr),
        "_norm_sales_person": normalize_sales_person(sales_person),
        "_norm_email": "",
    }


def test_address_normalization_and_exact_match():
    a = normalize_address("BLOCK B, CIVIL LINES, PRAYAGRAJ")
    b = normalize_address("Blk-B, Civil Lines, Allahabad")
    assert a == "block b civil lines prayagraj"
    assert a == b
    score, _, _ = compute_address_similarity(a, b)
    assert score == 100.0


def test_case_spaces_punctuation_and_word_order():
    score, _, _ = compute_address_similarity(
        "H.N.-A3/210,Tower-5,Sliver City Sector-93,Noida",
        "sector 93, silver city, tower 5, h no a3 210, noida",
    )
    assert score >= 95.0


def test_different_block_or_sector_not_strong_match():
    score_block, _, _ = compute_address_similarity(
        "Block A, Civil Lines, Prayagraj",
        "Block B, Civil Lines, Prayagraj",
    )
    assert score_block < 85.0

    score_sector, _, _ = compute_address_similarity(
        "House No. 151, Sector 4, Panchkula",
        "House No. 151, Sector 15, Panchkula",
    )
    assert score_sector < 85.0


def test_city_only_does_not_false_flag_duplicate():
    score, ms, _ = compute_address_similarity("Chandigarh", "Chandigarh")
    assert score < 85.0
    assert ms["tier"] == "weak"

    score2, ms2, _ = compute_address_similarity("Chandigarh", "Sector 28, Chandigarh")
    assert score2 < 85.0
    assert ms2["tier"] == "weak"


def test_same_address_ignores_salesperson_and_returns_record_details():
    records = [
        _rec(50, "Amit Sareen", "H.N.-A3/210, Tower-5, Silver City, Sector-93, Noida", "Bir Singh", "9810169596"),
    ]

    # Same address + same salesperson -> address_duplicate
    same_sp = run_duplicate_detection(
        customer="Amit Sareen",
        address="A3/210 Tower 5 Silver City Sec-93 Noida",
        mobile="9999888877",
        email="",
        sales_person="Bir Singh",
        records=records,
    )
    assert same_sp.status == "address_duplicate"
    assert same_sp.blocked is True

    # Same address + different salesperson -> STILL address_duplicate (strict address-only matching),
    # while returning original Sales Person & Customer in record details
    diff_sp = run_duplicate_detection(
        customer="Suresh Sareen",
        address="A3/210 Tower 5 Silver City Sec-93 Noida",
        mobile="9999888877",
        email="",
        sales_person="Rajat Jain",
        records=records,
    )
    assert diff_sp.status == "address_duplicate"
    assert diff_sp.blocked is True
    assert diff_sp.address_matches[0].record["Sales Person"] == "Bir Singh"
    assert diff_sp.address_matches[0].record["Customer"] == "Amit Sareen"


def test_same_customer_name_different_address_not_flagged():
    records = [
        _rec(88, "Rahul Mahajan", "House No. 151, Sector 4, MDC, Panchkula", "Rajat Jain", "9812345678"),
    ]
    res = run_duplicate_detection(
        customer="Mr. Rahul Mahajan Ji",
        address="Plot 152, MDC, Panchkula",
        mobile="9777766666",
        email="",
        sales_person="Praphul",
        records=records,
    )
    assert res.status == "clear"
    assert res.blocked is False
    assert res.requires_manual_review is False
    assert res.suspicious_matches == []


def test_offline_address_validator_spelling_and_missing_components():
    res = validate_address("Dhuri, Panjab")
    assert res.valid is True
    assert res.detected_city == "Dhuri"
    assert res.detected_state == "Punjab"
    assert any(s.suggested == "Punjab" for s in res.spelling_suggestions)
    assert "6-digit PIN code (recommended)" in res.missing_components
    assert "does not guarantee physical/geographic existence" in res.notice
