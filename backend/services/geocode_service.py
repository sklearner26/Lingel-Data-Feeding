"""Free Photon (OpenStreetMap) geocoding with typo correction, caching, and offline fallback.

Does not require any paid API or AI API. Respects OpenStreetMap / Photon usage
policies with lightweight requests, in-memory TTL caching, and graceful offline handling.
"""

from __future__ import annotations

import re
import time
from collections import OrderedDict
from typing import Any

import httpx
from rapidfuzz import fuzz, process

from backend.config import (
    GEOCODE_CACHE_TTL_SECONDS,
    GEOCODE_TIMEOUT_SECONDS,
    PHOTON_REVERSE_URL,
    PHOTON_SEARCH_URL,
)
from backend.validators.address_validator import (
    COMMON_ADDRESS_MISSPELLINGS,
    KNOWN_INDIAN_PLACE_NAMES,
)

HEADERS = {
    "User-Agent": "SmartQuotationDataFeeding/1.2 (https://github.com/sklearner26/Lingel-Data-Feeding)",
    "Accept": "application/json",
}

# India geographic center for Photon location bias
INDIA_BIAS_LAT = 22.9734
INDIA_BIAS_LON = 78.6569

SEARCH_SHORTHAND_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:h\.?\s*n\.?|h\.?\s*no\.?)\s*[-:.]?\s*", re.IGNORECASE), ""),
    (re.compile(r"\b(?:sec|sector)\s*[-.]?\s*(\d+[a-z]?)\b", re.IGNORECASE), r"Sector \1"),
    (re.compile(r"\b(?:ph|phase)\s*[-.]?\s*(\d+)\b", re.IGNORECASE), r"Phase \1"),
    (re.compile(r"\b(?:blk|block)\s*[-.]?\s*([a-z0-9]+)\b", re.IGNORECASE), r"Block \1"),
    (re.compile(r"\bnr\.?\b", re.IGNORECASE), "Near"),
    (re.compile(r"\bopp\.?\b", re.IGNORECASE), "Opposite"),
    (re.compile(r"\brd\.?\b", re.IGNORECASE), "Road"),
    (re.compile(r"\bdistt?\.?\b", re.IGNORECASE), ""),
]

# Bounded LRU + TTL cache (max 400 entries)
_GEOCODE_CACHE: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
_MAX_CACHE_ENTRIES = 400

_NON_PLACE_WORDS: set[str] = {
    "sector", "phase", "block", "house", "floor", "tower", "road", "street",
    "lane", "nagar", "vihar", "colony", "enclave", "extension", "apartment",
    "apartments", "villa", "garden", "gardens", "heights", "residency",
    "marg", "chowk", "market", "industrial", "area", "estate", "pocket",
    "opposite", "near", "behind", "front", "south", "north", "east", "west",
    "central", "greater", "civil", "lines", "model", "town", "green", "park",
    "silver", "city", "india", "plot", "flat", "khasra", "village", "tehsil",
}


def clear_geocode_cache() -> None:
    _GEOCODE_CACHE.clear()


def _cache_get(key: str) -> dict[str, Any] | None:
    entry = _GEOCODE_CACHE.get(key)
    if not entry:
        return None
    ts, value = entry
    if (time.monotonic() - ts) > GEOCODE_CACHE_TTL_SECONDS:
        _GEOCODE_CACHE.pop(key, None)
        return None
    _GEOCODE_CACHE.move_to_end(key)
    return value


def _cache_set(key: str, value: dict[str, Any]) -> None:
    _GEOCODE_CACHE[key] = (time.monotonic(), value)
    _GEOCODE_CACHE.move_to_end(key)
    while len(_GEOCODE_CACHE) > _MAX_CACHE_ENTRIES:
        _GEOCODE_CACHE.popitem(last=False)


def preprocess_address_for_search(raw_query: str) -> tuple[str, list[dict[str, str]]]:
    """Correct common Indian address misspellings and expand shorthand for Photon search.

    Returns (cleaned_query, corrections_applied) without inventing missing address details.
    """
    text = " ".join((raw_query or "").strip().split())
    if not text:
        return "", []

    corrections: list[dict[str, str]] = []
    updated = text

    # 1. Direct known Indian city/state/locality misspelling fixes
    for wrong, right in COMMON_ADDRESS_MISSPELLINGS.items():
        pat = re.compile(rf"\b{re.escape(wrong)}\b", re.IGNORECASE)
        if pat.search(updated):
            # Avoid duplicating if already right case
            if wrong.lower() != right.lower():
                corrections.append({"original": wrong, "suggested": right})
            updated = pat.sub(right, updated)

    # 2. RapidFuzz correction for misspelled Indian city/state words (>= 5 alpha chars)
    known_low = {p.lower() for p in KNOWN_INDIAN_PLACE_NAMES} | _NON_PLACE_WORDS
    seen_corrected = {c["original"].lower() for c in corrections}
    for tok in re.findall(r"[A-Za-z]{5,}", updated):
        low = tok.lower()
        if low in known_low or low in seen_corrected:
            continue
        match = process.extractOne(
            tok.title(),
            KNOWN_INDIAN_PLACE_NAMES,
            scorer=fuzz.ratio,
            score_cutoff=84.0,
        )
        if match:
            cand, _, _ = match
            if cand.lower() != low:
                corrections.append({"original": tok, "suggested": cand})
                seen_corrected.add(low)
                updated = re.sub(rf"\b{re.escape(tok)}\b", cand, updated, flags=re.IGNORECASE)

    # 3. Expand shorthand like Sec-93 -> Sector 93, H.N.- -> ''
    for pat, rep in SEARCH_SHORTHAND_REPLACEMENTS:
        updated = pat.sub(rep, updated)

    updated = re.sub(r"\s*,\s*", ", ", updated)
    updated = re.sub(r"(?:,\s*){2,}", ", ", updated)
    updated = re.sub(r"\s+", " ", updated).strip(" ,")
    return updated, corrections


def _strip_leading_unit_prefix(query: str) -> str:
    """Drop leading plot/flat/tower numbers for fallback locality lookup without inventing details."""
    parts = [p.strip() for p in query.split(",") if p.strip()]
    if len(parts) >= 3:
        kept = []
        for idx, part in enumerate(parts):
            if idx < len(parts) - 2 and re.match(
                r"^(?:flat|plot|house|tower|floor|shop|office|unit|a\d|[a-z]-?\d|\d+[-/])",
                part,
                re.IGNORECASE,
            ):
                continue
            kept.append(part)
        if kept and len(kept) < len(parts):
            return ", ".join(kept)
    return ""


def _fallback_queries(query: str) -> list[str]:
    """Generate at most 2 progressively broader fallback queries without inventing details."""
    candidates: list[str] = []
    stripped = _strip_leading_unit_prefix(query)
    if stripped and stripped.lower() != query.lower():
        candidates.append(stripped)

    parts = [p.strip() for p in query.split(",") if p.strip()]
    if len(parts) >= 3:
        tail2 = ", ".join(parts[-2:])
        if tail2.lower() not in {query.lower(), *(c.lower() for c in candidates)}:
            candidates.append(tail2)
    return candidates[:2]


def _classify_photon_accuracy(props: dict[str, Any]) -> tuple[str, int]:
    """Return (accuracy_label, recommended_leaflet_zoom)."""
    if props.get("housenumber") or props.get("osm_value") in {"house", "building", "apartments", "residential"}:
        return "Exact Building / Street", 17
    if props.get("street") or props.get("name") and props.get("osm_key") in {"highway", "amenity", "shop", "building"}:
        return "Street / Place Level", 16
    if props.get("district") or props.get("locality") or props.get("suburb") or props.get("osm_value") in {"suburb", "neighbourhood", "quarter"}:
        return "Locality / Sector Level", 14
    if props.get("city") or props.get("town") or props.get("village") or props.get("county"):
        return "City / District Level", 12
    return "State / Region Level", 8


def _format_photon_address(props: dict[str, Any]) -> str:
    """Build standardized address strictly from Photon fields without inventing missing details."""
    parts: list[str] = []

    house_name_bits: list[str] = []
    if props.get("housenumber"):
        house_name_bits.append(str(props["housenumber"]).strip())
    if props.get("name") and str(props["name"]).strip() not in {
        str(props.get("city") or "").strip(),
        str(props.get("state") or "").strip(),
        str(props.get("street") or "").strip(),
    }:
        house_name_bits.append(str(props["name"]).strip())
    if house_name_bits:
        parts.append(", ".join(house_name_bits))

    for key in ("street", "locality", "district", "city", "county", "state", "postcode"):
        val = props.get(key)
        if val:
            s = str(val).strip()
            if s and s.lower() not in {p.lower() for p in parts}:
                parts.append(s)

    return ", ".join(parts)


def _is_indian_feature(props: dict[str, Any]) -> bool:
    cc = str(props.get("countrycode") or "").upper()
    country = str(props.get("country") or "").lower()
    if cc:
        return cc == "IN"
    if country:
        return "india" in country
    return True


def _parse_photon_feature(feature: dict[str, Any]) -> dict[str, Any] | None:
    geom = feature.get("geometry") or {}
    coords = geom.get("coordinates") or []
    if len(coords) < 2:
        return None
    lon, lat = float(coords[0]), float(coords[1])
    props = feature.get("properties") or {}
    if not _is_indian_feature(props):
        return None

    accuracy, zoom = _classify_photon_accuracy(props)
    formatted = _format_photon_address(props)
    if not formatted:
        return None

    city = str(props.get("city") or props.get("town") or props.get("village") or "").strip()
    district = str(props.get("county") or props.get("district") or "").strip()
    state = str(props.get("state") or "").strip()
    postcode = str(props.get("postcode") or "").strip()
    locality = str(props.get("locality") or props.get("district") or "").strip()
    street = str(props.get("street") or "").strip()
    name = str(props.get("name") or "").strip()
    housenumber = str(props.get("housenumber") or "").strip()

    display_bits = [formatted]
    if props.get("country") and str(props["country"]).lower() not in formatted.lower():
        display_bits.append(str(props["country"]))

    return {
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "zoom": zoom,
        "display_name": ", ".join(display_bits),
        "formatted_address": formatted,
        "accuracy": accuracy,
        "city": city,
        "district": district,
        "state": state,
        "postcode": postcode,
        "location_details": {
            "name": name,
            "housenumber": housenumber,
            "street": street,
            "locality": locality,
            "city": city,
            "district": district,
            "state": state,
            "postcode": postcode,
            "country": str(props.get("country") or "India"),
            "osm_key": str(props.get("osm_key") or ""),
            "osm_value": str(props.get("osm_value") or ""),
        },
    }


def _query_photon(client: httpx.Client, q: str, limit: int = 8) -> list[dict[str, Any]]:
    params = {
        "q": q,
        "limit": limit,
        "lang": "en",
        "lat": INDIA_BIAS_LAT,
        "lon": INDIA_BIAS_LON,
        "location_bias_scale": 0.5,
    }
    resp = client.get(PHOTON_SEARCH_URL, params=params)
    resp.raise_for_status()
    payload = resp.json()
    features = payload.get("features") or []
    parsed: list[dict[str, Any]] = []
    seen_labels: set[str] = set()
    for feat in features:
        item = _parse_photon_feature(feat)
        if item and item["formatted_address"].lower() not in seen_labels:
            seen_labels.add(item["formatted_address"].lower())
            parsed.append(item)
    return parsed


def search_address_location(query: str, limit: int = 5) -> dict[str, Any]:
    """Search Photon (OpenStreetMap) for up to 5 Indian address candidates with typo tolerance & caching."""
    raw = " ".join((query or "").strip().split())
    if not raw or len(raw) < 2:
        return {
            "online": True,
            "cached": False,
            "corrected_query": raw,
            "corrections": [],
            "partial_fallback": False,
            "results": [],
            "message": "Enter at least 2 characters to search addresses.",
        }

    safe_limit = max(1, min(limit, 5))
    corrected_query, corrections = preprocess_address_for_search(raw)
    search_text = corrected_query or raw
    cache_key = f"search:{safe_limit}:{search_text.lower()}"

    cached = _cache_get(cache_key)
    if cached is not None:
        return {
            **cached,
            "cached": True,
            "corrections": corrections,
            "corrected_query": search_text,
        }

    partial_fallback = False
    try:
        with httpx.Client(timeout=GEOCODE_TIMEOUT_SECONDS, headers=HEADERS) as client:
            results = _query_photon(client, search_text, limit=8)
            if not results:
                for fq in _fallback_queries(search_text):
                    results = _query_photon(client, fq, limit=8)
                    if results:
                        partial_fallback = True
                        break
    except Exception as exc:
        return {
            "online": False,
            "cached": False,
            "corrected_query": search_text,
            "corrections": corrections,
            "partial_fallback": False,
            "results": [],
            "message": (
                f"Photon map search unavailable offline or timed out ({type(exc).__name__}). "
                f"Core offline validation still works."
            ),
        }

    top_results = results[:safe_limit]
    if top_results:
        msg = (
            f"Matched locality level ({len(top_results)} candidate(s)) — house/plot number is not invented."
            if partial_fallback
            else f"Found {len(top_results)} matching location(s) via OpenStreetMap Photon."
        )
    else:
        msg = "No matching location found in India. Try including locality, city, or PIN code."

    response_payload = {
        "online": True,
        "cached": False,
        "corrected_query": search_text,
        "corrections": corrections,
        "partial_fallback": partial_fallback,
        "results": top_results,
        "message": msg,
    }
    _cache_set(cache_key, response_payload)
    return response_payload


def reverse_geocode_location(lat: float, lon: float) -> dict[str, Any]:
    """Reverse-geocode a map pin coordinate into a structured Indian address via Photon."""
    rlat = round(float(lat), 5)
    rlon = round(float(lon), 5)
    cache_key = f"rev:{rlat}:{rlon}"

    cached = _cache_get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    params = {"lat": rlat, "lon": rlon, "lang": "en"}
    try:
        with httpx.Client(timeout=GEOCODE_TIMEOUT_SECONDS, headers=HEADERS) as client:
            resp = client.get(PHOTON_REVERSE_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:
        return {
            "online": False,
            "cached": False,
            "result": None,
            "message": f"Photon reverse geocoding unavailable ({type(exc).__name__}).",
        }

    features = payload.get("features") or []
    result = None
    for feat in features:
        parsed = _parse_photon_feature(feat)
        if parsed:
            # Preserve exact pin coordinates chosen by the user
            parsed["lat"] = round(float(lat), 6)
            parsed["lon"] = round(float(lon), 6)
            result = parsed
            break

    if result is None:
        return {
            "online": True,
            "cached": False,
            "result": None,
            "message": "No address details found at this pin coordinate; coordinates preserved.",
        }

    out = {
        "online": True,
        "cached": False,
        "result": result,
        "message": "Location resolved from adjusted map pin.",
    }
    _cache_set(cache_key, out)
    return out
