"""Free OpenStreetMap Nominatim geocoding with graceful offline fallback.

Does not require any paid API key. If internet is unavailable, returns an
offline status cleanly without affecting core validation or Excel workflows.
"""

from __future__ import annotations

from typing import Any

import httpx

from backend.config import GEOCODE_TIMEOUT_SECONDS, NOMINATIM_REVERSE_URL, NOMINATIM_URL

HEADERS = {
    "User-Agent": "SmartQuotationDataFeeding/1.0 (local-admin-tool)",
    "Accept-Language": "en",
}


def _classify_accuracy(item: dict[str, Any]) -> str:
    addr = item.get("address") or {}
    if addr.get("house_number") or addr.get("road") or addr.get("building"):
        return "Exact Building / Street"
    if addr.get("suburb") or addr.get("neighbourhood") or addr.get("residential") or addr.get("quarter"):
        return "Locality / Sector Level"
    if addr.get("city") or addr.get("town") or addr.get("village") or addr.get("state_district"):
        return "City / District Level"
    return "State / Region Level"


def _format_indian_address(item: dict[str, Any]) -> str:
    addr = item.get("address") or {}
    parts: list[str] = []
    for key in (
        "house_number",
        "building",
        "road",
        "neighbourhood",
        "suburb",
        "city_district",
        "city",
        "town",
        "village",
        "state_district",
        "state",
        "postcode",
    ):
        val = addr.get(key)
        if val and val not in parts:
            parts.append(str(val))
    return ", ".join(parts) if parts else str(item.get("display_name", ""))


def search_address_location(query: str, limit: int = 5) -> dict[str, Any]:
    """Search OpenStreetMap Nominatim for an Indian address."""
    q = " ".join((query or "").strip().split())
    if not q:
        return {"online": True, "results": [], "message": "Enter an address to search on the map."}

    params = {
        "q": q,
        "format": "jsonv2",
        "addressdetails": 1,
        "countrycodes": "in",
        "limit": limit,
    }
    try:
        with httpx.Client(timeout=GEOCODE_TIMEOUT_SECONDS, headers=HEADERS) as client:
            resp = client.get(NOMINATIM_URL, params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        return {
            "online": False,
            "results": [],
            "message": f"Map geocoding unavailable offline or timed out ({type(exc).__name__}). Core offline validation still works.",
        }

    results = []
    for item in data:
        addr = item.get("address") or {}
        results.append({
            "lat": float(item["lat"]),
            "lon": float(item["lon"]),
            "display_name": item.get("display_name", ""),
            "formatted_address": _format_indian_address(item),
            "accuracy": _classify_accuracy(item),
            "city": addr.get("city") or addr.get("town") or addr.get("village") or "",
            "district": addr.get("state_district") or "",
            "state": addr.get("state") or "",
            "postcode": addr.get("postcode") or "",
        })

    return {
        "online": True,
        "results": results,
        "message": f"Found {len(results)} location candidate(s)." if results else "No matching location found in India; try adding city/state.",
    }


def reverse_geocode_location(lat: float, lon: float) -> dict[str, Any]:
    """Reverse-geocode a map pin coordinate into a structured Indian address."""
    params = {
        "lat": lat,
        "lon": lon,
        "format": "jsonv2",
        "addressdetails": 1,
    }
    try:
        with httpx.Client(timeout=GEOCODE_TIMEOUT_SECONDS, headers=HEADERS) as client:
            resp = client.get(NOMINATIM_REVERSE_URL, params=params)
            resp.raise_for_status()
            item = resp.json()
    except Exception as exc:
        return {
            "online": False,
            "result": None,
            "message": f"Reverse geocoding unavailable ({type(exc).__name__}).",
        }

    if "error" in item:
        return {"online": True, "result": None, "message": item.get("error", "Location not found.")}

    addr = item.get("address") or {}
    return {
        "online": True,
        "result": {
            "lat": float(item.get("lat", lat)),
            "lon": float(item.get("lon", lon)),
            "display_name": item.get("display_name", ""),
            "formatted_address": _format_indian_address(item),
            "accuracy": _classify_accuracy(item),
            "city": addr.get("city") or addr.get("town") or addr.get("village") or "",
            "district": addr.get("state_district") or "",
            "state": addr.get("state") or "",
            "postcode": addr.get("postcode") or "",
        },
        "message": "Location resolved from map pin.",
    }
