"""Unit, symmetry, policy, and integration tests for the upgraded physical-site engine."""

from __future__ import annotations

from backend.matching.address_parser import parse_address
from backend.matching.candidate_retriever import MultiBucketCandidateRetriever
from backend.matching.confidence_calculator import calculate_component_scores
from backend.matching.duplicate_engine import run_duplicate_detection
from backend.matching.index_manager import IndexManager
from backend.matching.match_classifier import classify_site_match
from backend.matching.normalizer import normalize_mobile_candidates
from backend.matching.property_identity import analyze_property_identity
from backend.matching.similarity_engine import compute_similarity_signals
from backend.matching.spelling_corrector import correct_address_tokens, is_phonetic_match


def _rec(row: int, address: str, mobile: str = "", customer: str = "Test Customer") -> dict:
    return {
        "_sheet_name": "Sheet1",
        "_raw_sheet_title": "Sheet1",
        "_source": "Google Sheet",
        "_row_number": row,
        "_mobile_candidates": normalize_mobile_candidates(mobile),
        "_display": {
            "Salutation": "Mr.",
            "Customer": customer,
            "Address": address,
            "Mob. No.": mobile,
            "E-mail": "",
            "Sales Person": "Test SP",
            "Offer No.": f"8000{row}/1",
            "Dealer": "",
            "Remarks": "",
            "Date": "01-12-2026",
        },
        "Address": address,
        "Mob. No.": mobile,
    }


def _compare(a: str, b: str, *, mobile_matched: bool = False):
    pa = parse_address(a)
    pb = parse_address(b)
    prop = analyze_property_identity(pa, pb)
    sig = compute_similarity_signals(pa, pb)
    scores = calculate_component_scores(prop, sig)
    return classify_site_match(
        pa, pb, prop, sig, scores,
        sheet_name="Sheet1", row_number=1,
        mobile_matched=mobile_matched,
    )


def test_structured_parser_keeps_property_types_separate():
    p = parse_address("Plot No. 12, Flat 4B, 2nd Floor, Tower 5, Road No 4, Block A, Sector 40, Phase 1, Noida, UP, 201303")
    assert p.property_identifiers.plot_number == ["12"]
    assert p.property_identifiers.flat_number == ["4b"]
    assert p.property_identifiers.building_number == ["tower:5"]
    assert p.property_identifiers.house_number == []
    assert p.floors == ["2nd"]
    assert p.road == ["road:4"]
    assert p.block == ["a"]
    assert p.sector == ["sector:40"]
    assert p.phase == ["phase:1"]
    assert p.city == "noida"
    assert p.state == "uttar pradesh"
    assert p.pincode == "201303"
    assert p.extraction_confidence >= 0.85


def test_spelling_corrector_protects_ids_and_uses_confidence_tiers():
    toks, corrs, amb = correct_address_tokens(["e", "254", "faridabd", "nodia", "201301"])
    assert "254" in toks
    assert "201301" in toks
    assert "faridabad" in toks  # high confidence auto-normalized
    assert "nodia" in toks  # medium confidence preserved
    assert any(c.original == "faridabd" and c.confidence == "high" for c in corrs)
    assert any("nodia" in note for note in amb)
    assert is_phonetic_match("vasant", "basant") is True


def test_exact_strong_possible_and_different_property_classifications():
    # 1. Exact site match (punctuation/abbreviation/state variation)
    r1 = _compare("254, Sector 43, Noida", "254 Sec-43 Noida")
    assert r1.classification == "exact_site_match"
    assert r1.scores.property_identity == 100.0

    # 2. Same site with extra state/PIN detail
    r2 = _compare("254, Sector 43, Noida", "254, Sector-43, Noida, UP")
    assert r2.classification in {"exact_site_match", "strong_site_match"}

    # 3. Different property in same sector -> NOT duplicate site
    r3 = _compare("254, Sector 43, Noida", "259, Sector 43, Noida")
    assert r3.classification == "same_locality_different_property"
    assert r3.recommended_action == "allow_save"
    assert r3.scores.property_identity == 0.0

    # 4. Different cities with same property number
    r4 = _compare("254, Sector 40, Noida", "254, Sector 40, Ghaziabad")
    assert r4.classification == "no_match"
    assert r4.scores.overall_confidence <= 35.0


def test_ambiguous_property_identifiers_require_manual_review():
    # A-254 vs 254 must NOT auto-match as exact site!
    r_amb = _compare("A-254, Sector 43, Noida", "254, Sector 43, Noida")
    assert r_amb.classification == "possible_site_match"
    assert r_amb.recommended_action == "manual_review"
    assert r_amb.ambiguous_components

    # Cross-type house 254 vs plot 254 -> manual review
    r_cross = _compare("House No 254, Sector 43, Noida", "Plot No 254, Sector 43, Noida")
    assert r_cross.classification == "possible_site_match"
    assert r_cross.recommended_action == "manual_review"


def test_strict_symmetry():
    pairs = [
        ("254, Sector 43, Noida", "254 Sec-43 Noida"),
        ("A-254, Sector 43, Noida", "254, Sector 43, Noida"),
        ("F-88, Okhla Industrial Area, Phase-1, New Delhi", "F-88, Okhla-1, New Delhi"),
        ("Plot 45, Patia, Bhubaneswar", "Plot 45, Patia, BBSR"),
        ("254, Sector 43, Noida", "259, Sector 43, Noida"),
        ("A-53, Basant Kunj, Delhi", "A-53, Vasant Kunj, Delhi"),
    ]
    for a, b in pairs:
        ab = _compare(a, b)
        ba = _compare(b, a)
        assert ab.classification == ba.classification, (a, b, ab.classification, ba.classification)
        assert ab.scores.overall_confidence == ba.scores.overall_confidence, (a, b)
        assert ab.scores.text_similarity == ba.scores.text_similarity, (a, b)
        assert ab.scores.property_identity == ba.scores.property_identity, (a, b)
        assert ab.scores.geographic_similarity == ba.scores.geographic_similarity, (a, b)


def test_mobile_only_match_does_not_hard_block():
    records = [_rec(10, "254, Sector 43, Noida", mobile="9876543210", customer="Alice")]
    res = run_duplicate_detection(
        address="19, Indiranagar, Bengaluru",
        mobile="9876543210",
        records=records,
        use_new_engine=True,
    )
    assert res.status == "mobile_only_match"
    assert res.blocked is False
    assert res.prioritized_matches[0]["site_classification"] == "mobile_only_match"
    assert res.prioritized_matches[0]["recommended_action"] == "informational_warning"


def test_same_site_different_mobile_is_still_detected():
    records = [_rec(11, "254, Sector 43, Noida", mobile="9876543210", customer="Customer A")]
    res = run_duplicate_detection(
        address="254, Sec-43, Noida",
        mobile="9876543211",
        records=records,
        use_new_engine=True,
    )
    assert res.status == "address_duplicate"
    assert res.blocked is True
    assert res.prioritized_matches[0]["site_classification"] == "exact_site_match"


def test_different_property_same_sector_allows_save():
    records = [_rec(12, "254, Sector 43, Noida", mobile="9876543210")]
    res = run_duplicate_detection(
        address="259, Sector 43, Noida",
        mobile="9876543211",
        records=records,
        use_new_engine=True,
    )
    assert res.status == "clear"
    assert res.blocked is False
    assert res.prioritized_matches[0]["site_classification"] == "same_locality_different_property"


def test_incremental_index_manager_updates_without_full_rebuild():
    mgr = IndexManager()
    r1 = _rec(1, "E-57, Sector 40, Noida", mobile="9811111111")
    ret = mgr.get_or_build([r1], source_signature=("sig1",))
    v1 = mgr.status()["index_version"]
    build_ms = mgr.status()["build_ms"]

    # Incremental add (no full rebuild)
    r2 = _rec(2, "F-88, Okhla-1, New Delhi", mobile="9822222222")
    assert mgr.add_record_incrementally(r2) is True
    assert mgr.add_record_incrementally(r2) is False  # deduplicated!
    assert mgr.status()["record_count"] == 2
    assert mgr.status()["index_version"] == v1 + 1
    assert mgr.status()["build_ms"] == build_ms  # untouched (no rebuild!)

    # Newly added record is immediately retrievable
    res = run_duplicate_detection(
        address="F-88, Okhla Industrial Area, Phase-1, New Delhi",
        mobile="9999999999",
        records=ret.records,
        site_retriever=ret,
        use_new_engine=True,
    )
    assert res.status == "address_duplicate"
    assert res.prioritized_matches[0]["row_number"] == 2


def test_locality_only_and_missing_city_fallback():
    records = [
        _rec(1, "F-88, Okhla-1, New Delhi"),
        _rec(2, "242, Okhla Industrial Area, Delhi"),
        _rec(3, "C-235, Mayfield Garden, Sector-51, Gurgaon"),
        _rec(4, "E-57, Sector-40, Noida"),
        _rec(5, "A-2/88, Rohini, Delhi"),
    ]

    # Locality-only query (no city, no property ID)
    r_loc = run_duplicate_detection(address="Okhla", mobile="", records=records, use_new_engine=True)
    assert len(r_loc.prioritized_matches) == 2
    assert {m["row_number"] for m in r_loc.prioritized_matches} == {1, 2}

    # Locality without city
    r_mg = run_duplicate_detection(address="Mayfield Garden", mobile="", records=records, use_new_engine=True)
    assert len(r_mg.prioritized_matches) == 1
    assert r_mg.prioritized_matches[0]["row_number"] == 3

    # Sector-only without city
    r_sec = run_duplicate_detection(address="Sector 40", mobile="", records=records, use_new_engine=True)
    assert len(r_sec.prioritized_matches) == 1
    assert r_sec.prioritized_matches[0]["row_number"] == 4


def test_results_strictly_descending_by_similarity_score():
    records = [
        _rec(1, "F-88, Okhla-1, New Delhi"),
        _rec(2, "A-190, Okhla Industries Area, Phase-1, South Delhi"),
        _rec(3, "242, Okhla Industrial Area, Delhi"),
        _rec(4, "D-52, FF-Okhla Industrial Area, RR-1, Delhi"),
        _rec(5, "Z-57, Okhla Industrial Estate, New Delhi"),
        _rec(6, "D6/6, Okhla Phase-2, Delhi"),
    ]
    res = run_duplicate_detection(
        address="F-88, Okhla Industrial Area, Phase-1, New Delhi",
        mobile="",
        records=records,
        use_new_engine=True,
    )
    scores = [m["similarity_score"] for m in res.prioritized_matches]
    assert scores == sorted(scores, reverse=True)


def test_feature_flag_false_uses_legacy_engine():
    records = [_rec(1, "254, Sector 43, Noida", mobile="9876543210")]
    res = run_duplicate_detection(
        address="19, Indiranagar, Bengaluru",
        mobile="9876543210",
        records=records,
        use_new_engine=False,
    )
    # Legacy policy still hard-blocks mobile matches when flag is false
    assert res.status == "mobile_duplicate"
    assert res.blocked is True
