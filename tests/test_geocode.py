"""Tests for Photon (OpenStreetMap) address verification, caching, and location saving."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import openpyxl
from fastapi.testclient import TestClient

from backend.excel.workbook_manager import WorkbookManager
from backend.main import create_app
from backend.services import geocode_service


def test_preprocess_address_fixes_typos_without_inventing():
    cleaned, corrections = geocode_service.preprocess_address_for_search(
        "H.N.-A3/210, Sliver City, Sec-93, Gurgoan, Panjab"
    )
    assert "Silver City" in cleaned
    assert "Sector 93" in cleaned
    assert "Gurugram" in cleaned
    assert "Punjab" in cleaned
    assert len(corrections) >= 2


def test_photon_search_parses_max_5_indian_results_and_caches(monkeypatch):
    geocode_service.clear_geocode_cache()
    calls = {"count": 0}

    sample_geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "geometry": {"type": "Point", "coordinates": [77.328683, 28.411605]},
                "properties": {
                    "name": "Sector 17",
                    "district": "Old Faridabad",
                    "city": "Faridabad",
                    "state": "Haryana",
                    "postcode": "121001",
                    "country": "India",
                    "countrycode": "IN",
                    "osm_key": "place",
                    "osm_value": "suburb",
                },
            },
            {
                "geometry": {"type": "Point", "coordinates": [10.0, 50.0]},
                "properties": {
                    "name": "Foreign Place",
                    "country": "Germany",
                    "countrycode": "DE",
                },
            },
            *[
                {
                    "geometry": {"type": "Point", "coordinates": [77.30 + i * 0.01, 28.40 + i * 0.01]},
                    "properties": {
                        "name": f"Block {i}",
                        "city": "Faridabad",
                        "state": "Haryana",
                        "country": "India",
                        "countrycode": "IN",
                    },
                }
                for i in range(6)
            ],
        ],
    }

    class _MockResp:
        def raise_for_status(self):
            return None

        def json(self):
            return sample_geojson

    def _mock_get(self, url, params=None):
        calls["count"] += 1
        return _MockResp()

    monkeypatch.setattr(httpx.Client, "get", _mock_get)

    res1 = geocode_service.search_address_location("Sector 17, Faridabad", limit=5)
    assert res1["online"] is True
    assert res1["cached"] is False
    assert len(res1["results"]) == 5
    assert all(r["location_details"]["country"] == "India" for r in res1["results"])
    assert res1["results"][0]["lat"] == 28.411605
    assert res1["results"][0]["lon"] == 77.328683
    assert calls["count"] == 1

    # Second identical search hits cache cleanly
    res2 = geocode_service.search_address_location("Sector 17, Faridabad", limit=5)
    assert res2["cached"] is True
    assert calls["count"] == 1


def test_photon_reverse_and_offline_fallback(monkeypatch):
    geocode_service.clear_geocode_cache()

    def _fail_get(self, url, params=None):
        raise httpx.ConnectTimeout("offline")

    monkeypatch.setattr(httpx.Client, "get", _fail_get)
    res = geocode_service.reverse_geocode_location(28.4116, 77.3286)
    assert res["online"] is False
    assert res["result"] is None
    assert "unavailable" in res["message"].lower()


def test_submit_saves_original_standardized_lat_lon_and_details(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    excel_path = data_dir / "Quotation Details-latest.xlsx"

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Start From-67378- Offer No."
    ws.append([None, "Customer", "Address", "Mob. No.", "E-mail", "Sales Person", "Offer No.", "Dealer", "Remarks", "Date"])
    wb.save(excel_path)
    wb.close()

    manager = WorkbookManager(excel_path=excel_path, data_dir=data_dir)
    client = TestClient(create_app(manager=manager))

    resp = client.post(
        "/api/submit",
        json={
            "salutation": "Mr.",
            "customer": "Map Verified Customer",
            "address": "Sector 17, Old Faridabad, Faridabad, Haryana, 121001",
            "mobile": "9876501234",
            "sales_person": "Bir Singh",
            "offer_no": "70005/1",
            "date": "07-12-2026",
            "address_verification": {
                "original_address": "Sec 17, Faridabad",
                "standardized_address": "Sector 17, Old Faridabad, Faridabad, Haryana, 121001",
                "latitude": 28.411605,
                "longitude": 77.328683,
                "pin_adjusted": True,
                "location_details": {
                    "city": "Faridabad",
                    "state": "Haryana",
                    "postcode": "121001",
                },
            },
        },
    ).json()

    assert resp["ok"] is True
    assert resp["status"] == "inserted"
    assert resp["verified_location"]["original_address"] == "Sec 17, Faridabad"
    assert resp["verified_location"]["standardized_address"] == "Sector 17, Old Faridabad, Faridabad, Haryana, 121001"
    assert resp["verified_location"]["latitude"] == 28.411605
    assert resp["verified_location"]["longitude"] == 77.328683
    assert resp["verified_location"]["pin_adjusted"] is True

    saved_file = data_dir / "verified_locations.json"
    assert saved_file.exists()
    entries = json.loads(saved_file.read_text(encoding="utf-8"))
    assert len(entries) == 1
    assert entries[0]["location_details"]["postcode"] == "121001"


def test_geocode_proxy_endpoint_returns_up_to_8_without_bbox_and_handles_timeout(monkeypatch, tmp_path: Path):
    geocode_service.clear_geocode_cache()
    captured_params: list[dict] = []

    sample_geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "geometry": {"type": "Point", "coordinates": [77.30 + i * 0.01, 28.50 + i * 0.01]},
                "properties": {
                    "name": f"Sector {60 + i}",
                    "city": "Noida",
                    "state": "Uttar Pradesh",
                    "country": "India",
                    "countrycode": "IN",
                },
            }
            for i in range(10)
        ],
    }

    class _MockResp:
        def raise_for_status(self):
            return None

        def json(self):
            return sample_geojson

    orig_get = httpx.Client.get

    def _mock_get(self, url, params=None, **kwargs):
        url_str = str(url)
        if "photon" in url_str or "nominatim" in url_str:
            captured_params.append(dict(params or {}))
            return _MockResp()
        return orig_get(self, url, params=params, **kwargs)

    monkeypatch.setattr(httpx.Client, "get", _mock_get)

    manager = WorkbookManager(excel_path=tmp_path / "missing.xlsx", data_dir=tmp_path)
    client = TestClient(create_app(manager=manager))

    r = client.get("/api/geocode", params={"q": "Noida Sec 62", "india": "true", "limit": 8})
    assert r.status_code == 200
    body = r.json()
    assert body["online"] is True
    assert body["original_query"] == "Noida Sec 62"
    assert "Sector 62" in body["corrected_query"]
    assert len(body["results"]) == 8
    assert captured_params and "bbox" not in captured_params[0]

    # Timeout triggers clean generic response without leaking internal exceptions
    geocode_service.clear_geocode_cache()

    def _timeout_get(self, url, params=None, **kwargs):
        url_str = str(url)
        if "photon" in url_str or "nominatim" in url_str:
            raise httpx.ReadTimeout("simulated internal photon socket detail")
        return orig_get(self, url, params=params, **kwargs)

    monkeypatch.setattr(httpx.Client, "get", _timeout_get)
    r_err = client.get("/api/geocode", params={"q": "Sector 18 Noida"})
    assert r_err.status_code == 200
    err_body = r_err.json()
    assert err_body["online"] is False
    assert err_body["results"] == []
    assert "timed out" in err_body["message"].lower()
    assert "ReadTimeout" not in err_body["message"]
    assert "socket" not in err_body["message"]
