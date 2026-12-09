"""Mobile validation and Priority 1 mobile duplicate matching tests."""

from __future__ import annotations

from backend.matching.duplicate_engine import run_duplicate_detection
from backend.matching.mobile_matcher import find_mobile_matches
from backend.matching.normalizer import normalize_mobile_candidates
from backend.validators.mobile_validator import validate_indian_mobile


def _make_record(row_number: int, customer: str, mobile, sales_person: str = "Sukhdev", address: str = "Dhuri, Punjab"):
    return {
        "_sheet_name": "Sheet1",
        "_row_number": row_number,
        "_display": {
            "Salutation": "Mr.",
            "Customer": customer,
            "Address": address,
            "Mob. No.": str(mobile or ""),
            "E-mail": "",
            "Sales Person": sales_person,
            "Offer No.": "61385/1",
            "Dealer": "",
            "Remarks": "",
            "Date": "08-07-2023",
        },
        "Mob. No.": mobile,
        "_norm_address": "",
        "_addr_components": None,
        "_norm_sales_person": sales_person.lower(),
        "_norm_email": "",
    }


def test_mobile_validation_cases():
    assert validate_indian_mobile("9876141557").valid is True
    assert validate_indian_mobile("+91 98761-41557").normalized == "9876141557"
    assert validate_indian_mobile("09876141557").normalized == "9876141557"
    assert validate_indian_mobile("").valid is False
    assert validate_indian_mobile("1234567890").valid is False  # doesn't start with 6-9
    assert validate_indian_mobile("987654321").valid is False   # 9 digits
    assert validate_indian_mobile("9999999999").valid is False  # single repeated digit


def test_multi_mobile_cell_normalization():
    cands = normalize_mobile_candidates("9818291893 - 9953530027")
    assert cands == ["9818291893", "9953530027"]
    cands2 = normalize_mobile_candidates("9915002020 & 9815910063")
    assert cands2 == ["9915002020", "9815910063"]


def test_mobile_exact_match_same_and_different_customer_and_salesperson():
    records = [
        _make_record(2, "Sumit Kumar", 9876141557.0, "Sukhdev"),
        _make_record(99, "Another Name", "98761-41557", "Bir Singh", "Sector 93, Noida"),
        _make_record(120, "Third Row", "9818291893 - 9953530027", "Pankaj Chawla"),
    ]

    # Unit helper find_mobile_matches normalizes single and multi-number cells
    mob_hits = find_mobile_matches("9876141557", records)
    assert [m.row_number for m in mob_hits] == [2, 99]

    mob_multi = find_mobile_matches("9953530027", records)
    assert [m.row_number for m in mob_multi] == [120]

    # Combined duplicate detection blocks on mobile match even when address differs
    res = run_duplicate_detection(
        customer="Sumit Kumar",
        address="Completely Different Address, Mumbai",
        mobile="9876141557",
        email="",
        sales_person="Rajat Jain",
        records=records,
    )
    assert res.status == "mobile_duplicate"
    assert res.blocked is True
    assert [m.row_number for m in res.mobile_matches] == [2, 99]

    # Multi-number cell match blocks cleanly
    res_multi = run_duplicate_detection(
        customer="Someone",
        address="DLF Phase 1, Gurugram",
        mobile="9953530027",
        email="",
        sales_person="Rajat Jain",
        records=records,
    )
    assert res_multi.status == "mobile_duplicate"
    assert res_multi.blocked is True
    assert [m.row_number for m in res_multi.mobile_matches] == [120]


def test_empty_or_invalid_mobile_does_not_false_match_blank_rows():
    records = [_make_record(2, "No Phone", None), _make_record(3, "Broken", "#ERROR!")]
    res = run_duplicate_detection(
        customer="Fresh Person",
        address="Plot 12, Model Town, Ludhiana",
        mobile="",
        email="",
        sales_person="Sukhdev",
        records=records,
    )
    assert res.mobile_matches == []
