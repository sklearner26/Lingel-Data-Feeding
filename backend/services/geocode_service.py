
from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections import OrderedDict
from typing import Any

import httpx
from rapidfuzz import fuzz, process

logger = logging.getLogger("smart_quotation.geocode")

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

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

HEADERS = {
    "User-Agent": "SmartQuotationDataFeeding/1.2 (https://github.com/sklearner26/Lingel-Data-Feeding)",
    "Accept": "application/json",
}

# India geographic center for Photon location bias
INDIA_BIAS_LAT = 22.9734
INDIA_BIAS_LON = 78.6569

NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"
OVERPASS_API_URL = "https://overpass-api.de/api/interpreter"
POSTAL_PINCODE_URL = "https://api.postalpincode.in/pincode/{pin}"

# Photon is capped lower than the global timeout so we fail fast into Nominatim.
PHOTON_SEARCH_TIMEOUT = min(GEOCODE_TIMEOUT_SECONDS, 4.5)
NOMINATIM_TIMEOUT = min(GEOCODE_TIMEOUT_SECONDS, 5.5)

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

# --------------------------------------------------------------------------- #
# Cache — bounded LRU + TTL, thread-safe
# --------------------------------------------------------------------------- #

_GEOCODE_CACHE: "OrderedDict[str, tuple[float, dict[str, Any]]]" = OrderedDict()
_MAX_CACHE_ENTRIES = 400
_CACHE_LOCK = threading.Lock()

# Short-lived negative cache for provider-wide failures — stops hammering a
# downed Photon / Nominatim.
_NEGATIVE_CACHE: dict[str, float] = {}
_NEGATIVE_TTL_SECONDS = 10.0


def clear_geocode_cache() -> None:
    with _CACHE_LOCK:
        _GEOCODE_CACHE.clear()
        _NEGATIVE_CACHE.clear()


def _cache_get(key: str) -> dict[str, Any] | None:
    with _CACHE_LOCK:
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
    with _CACHE_LOCK:
        _GEOCODE_CACHE[key] = (time.monotonic(), value)
        _GEOCODE_CACHE.move_to_end(key)
        while len(_GEOCODE_CACHE) > _MAX_CACHE_ENTRIES:
            _GEOCODE_CACHE.popitem(last=False)


def _negative_get(key: str) -> bool:
    with _CACHE_LOCK:
        until = _NEGATIVE_CACHE.get(key, 0.0)
        if time.monotonic() < until:
            return True
        _NEGATIVE_CACHE.pop(key, None)
        return False


def _negative_set(key: str) -> None:
    with _CACHE_LOCK:
        _NEGATIVE_CACHE[key] = time.monotonic() + _NEGATIVE_TTL_SECONDS


# --------------------------------------------------------------------------- #
# Non-place words — never fuzzy-corrected
# --------------------------------------------------------------------------- #

_NON_PLACE_WORDS: set[str] = {
    # Generic address / built-environment terms
    "sector", "phase", "block", "house", "floor", "tower", "road", "street",
    "lane", "nagar", "vihar", "colony", "enclave", "extension", "apartment",
    "apartments", "villa", "garden", "gardens", "heights", "residency",
    "marg", "chowk", "market", "industrial", "area", "estate", "pocket",
    "opposite", "near", "behind", "front", "south", "north", "east", "west",
    "central", "greater", "civil", "lines", "model", "town", "green", "park",
    "silver", "city", "india", "plot", "flat", "khasra", "village", "tehsil",
    # Expanded Indian address / suffix words (prevents 'gali' -> 'Kali' style mistakes)
    "gali", "galli", "mohalla", "basti", "pur", "ganj", "abad", "garh",
    "khurd", "kalan", "puram", "halli", "wadi", "naka", "layout", "stage",
    "kunj", "kutir", "bhawan", "niwas", "sadan", "plaza", "arcade",
    "institute", "hospital", "school", "college", "temple", "mandir", "masjid",
    "church", "gurudwara", "station", "airport", "metro", "bus", "stand",
}

# --------------------------------------------------------------------------- #
# Fuzzy helpers — skeleton, multi-scorer, pre-computed lookup tables
# --------------------------------------------------------------------------- #

def _skeleton(word: str) -> str:
    """Strip vowels + collapse doubles to catch 'kolkata' <-> 'kolkta' style typos."""
    return re.sub(r"([a-z])\1+", r"\1", re.sub(r"[aeiouyh]", "", word.lower()))


def _fuzzy_score(a: str, b: str) -> float:
    """Best of several scorers — resilient to missing/extra chars and vowel swaps."""
    al, bl = a.lower(), b.lower()
    if not al or not bl:
        return 0.0
    scores = [fuzz.ratio(al, bl), fuzz.partial_ratio(al, bl), fuzz.WRatio(al, bl)]
    sa, sb = _skeleton(al), _skeleton(bl)
    if sa and sb:
        scores.append(fuzz.ratio(sa, sb) * 0.95)
    return max(scores)


# Computed once at import — avoids rebuilding per-call.
_SINGLE_TOKEN_KNOWN: list[str] = sorted({
    p for p in KNOWN_INDIAN_PLACE_NAMES
    if p and " " not in p.strip() and 2 <= len(p.strip()) <= 24
})
_SINGLE_TOKEN_KNOWN_LOWER: set[str] = {p.lower() for p in _SINGLE_TOKEN_KNOWN}

_SINGLE_TOKEN_SKELETONS: dict[str, list[str]] = {}
for _p in _SINGLE_TOKEN_KNOWN:
    _sk = _skeleton(_p)
    if _sk:
        _SINGLE_TOKEN_SKELETONS.setdefault(_sk, []).append(_p)


def _fuzzy_correct_token(tok: str) -> str | None:
    """Return best single-token match above a length-adaptive threshold, else None.

    Fast path  : rapidfuzz.process.extractOne with WRatio (C-level SIMD).
    Slow path  : vowel-stripped skeleton lookup for tokens WRatio misses
                 (e.g. 'vishakhapatnam' -> 'visakhapatnam').
    """
    tl = tok.lower()
    if len(tl) < 3 or re.search(r"\d", tl):
        return None
    if tl in _SINGLE_TOKEN_KNOWN_LOWER or tl in _NON_PLACE_WORDS:
        return None

    # Stricter for short tokens; more lenient for longer ones.
    if len(tl) <= 3:
        thr = 92.0
    elif len(tl) <= 5:
        thr = 85.0
    elif len(tl) <= 7:
        thr = 80.0
    else:
        thr = 76.0

    # Fast path
    match = process.extractOne(
        tl, _SINGLE_TOKEN_KNOWN, scorer=fuzz.WRatio, score_cutoff=thr,
    )
    if match:
        return match[0]

    # Skeleton fallback — only when WRatio missed AND we have a candidate bucket
    skel = _skeleton(tl)
    if skel and skel in _SINGLE_TOKEN_SKELETONS:
        cands = _SINGLE_TOKEN_SKELETONS[skel]
        best = process.extractOne(tl, cands, scorer=fuzz.WRatio)
        if best and best[1] >= thr * 0.9:
            return best[0]
    return None


def preprocess_address_for_search(raw_query: str) -> tuple[str, list[dict[str, str]]]:
    """Correct common Indian address misspellings + fuzzy-fix typos, without inventing details."""
    text = " ".join((raw_query or "").strip().split())
    if not text:
        return "", []

    corrections: list[dict[str, str]] = []
    updated = text

    # 1. Exact known-misspelling swaps (fast path)
    for wrong, right in COMMON_ADDRESS_MISSPELLINGS.items():
        pat = re.compile(rf"\b{re.escape(wrong)}\b", re.IGNORECASE)
        if pat.search(updated) and wrong.lower() != right.lower():
            corrections.append({"original": wrong, "suggested": right})
            updated = pat.sub(right, updated)

    # 2. Per-token fuzzy correction
    seen: set[str] = {c["original"].lower() for c in corrections}

    def _replace(m: re.Match[str]) -> str:
        tok = m.group(0)
        if tok.lower() in seen:
            return tok
        cand = _fuzzy_correct_token(tok)
        if cand and cand.lower() != tok.lower():
            corrections.append({"original": tok, "suggested": cand})
            seen.add(tok.lower())
            return cand
        return tok

    updated = re.sub(r"[A-Za-z]+", _replace, updated)

    # 3. Shorthand → full forms
    for pat, rep in SEARCH_SHORTHAND_REPLACEMENTS:
        updated = pat.sub(rep, updated)

    updated = re.sub(r"\s*,\s*", ", ", updated)
    updated = re.sub(r"(?:,\s*){2,}", ", ", updated)
    updated = re.sub(r"\s+", " ", updated).strip(" ,")
    return updated, corrections


def _retry_variants(query: str, max_variants: int = 4) -> list[str]:
    """Typo variants of a query for a last-resort Photon retry (before Nominatim)."""
    toks = query.split()
    if not toks:
        return []
    variants: list[str] = []
    seen: set[str] = {query.lower()}

    for i, tok in enumerate(toks):
        tl = tok.lower()
        if (len(tl) < 4 or re.search(r"\d", tl)
                or tl in _SINGLE_TOKEN_KNOWN_LOWER or tl in _NON_PLACE_WORDS):
            continue
        candidates = process.extract(
            tl, _SINGLE_TOKEN_KNOWN,
            scorer=fuzz.WRatio, limit=3, score_cutoff=70,
        )
        for cand, _score, _idx in candidates:
            if cand.lower() == tl:
                continue
            v_toks = toks.copy()
            v_toks[i] = cand
            variant = " ".join(v_toks)
            if variant.lower() not in seen:
                seen.add(variant.lower())
                variants.append(variant)
                if len(variants) >= max_variants:
                    return variants
    return variants


# --------------------------------------------------------------------------- #
# Fallback query builders
# --------------------------------------------------------------------------- #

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
    """At most 2 progressively broader fallback queries — never invents details."""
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


# --------------------------------------------------------------------------- #
# Photon feature parsing
# --------------------------------------------------------------------------- #

def _classify_photon_accuracy(props: dict[str, Any]) -> tuple[str, int]:
    """Return (accuracy_label, recommended_leaflet_zoom)."""
    # NOTE: parens are important — original code relied on lucky operator precedence.
    if props.get("housenumber") or props.get("osm_value") in {
        "house", "building", "apartments", "residential",
    }:
        return "Exact Building / Street", 17
    if props.get("street") or (
        props.get("name")
        and props.get("osm_key") in {"highway", "amenity", "shop", "building"}
    ):
        return "Street / Place Level", 16
    if props.get("district") or props.get("locality") or props.get("suburb") or props.get("osm_value") in {
        "suburb", "neighbourhood", "quarter",
    }:
        return "Locality / Sector Level", 14
    if props.get("city") or props.get("town") or props.get("village") or props.get("county"):
        return "City / District Level", 12
    return "State / Region Level", 8


def _format_photon_address(props: dict[str, Any]) -> str:
    """Build a standardized address from Photon fields without inventing anything."""
    parts: list[str] = []
    seen_lower: set[str] = set()

    house_name_bits: list[str] = []
    if props.get("housenumber"):
        house_name_bits.append(str(props["housenumber"]).strip())
    name_val = str(props.get("name") or "").strip()
    if name_val and name_val not in {
        str(props.get("city") or "").strip(),
        str(props.get("state") or "").strip(),
        str(props.get("street") or "").strip(),
    }:
        house_name_bits.append(name_val)
    if house_name_bits:
        joined = ", ".join(house_name_bits)
        parts.append(joined)
        seen_lower.add(joined.lower())

    for key in ("street", "locality", "district", "city", "county", "state", "postcode"):
        val = props.get(key)
        if val:
            s = str(val).strip()
            if s and s.lower() not in seen_lower:
                parts.append(s)
                seen_lower.add(s.lower())

    return ", ".join(parts)


def _is_indian_feature(props: dict[str, Any]) -> bool:
    cc = str(props.get("countrycode") or "").upper()
    country = str(props.get("country") or "").lower()
    if cc:
        return cc == "IN"
    if country:
        return "india" in country or "bharat" in country
    return True  # Photon sometimes omits both — lean permissive


def _parse_photon_feature(feature: dict[str, Any], india_only: bool = True) -> dict[str, Any] | None:
    geom = feature.get("geometry") or {}
    coords = geom.get("coordinates") or []
    if len(coords) < 2:
        return None
    lon, lat = float(coords[0]), float(coords[1])
    props = feature.get("properties") or {}
    if india_only and not _is_indian_feature(props):
        return None

    accuracy, zoom = _classify_photon_accuracy(props)
    formatted = _format_photon_address(props)
    if not formatted:
        return None

    city = str(props.get("city") or props.get("town") or props.get("village") or "").strip()
    district = str(props.get("county") or props.get("district") or "").strip()
    state = str(props.get("state") or "").strip()
    postcode = str(props.get("postcode") or "").strip()
    locality = str(
        props.get("locality")
        or props.get("district")
        or (props.get("name") if props.get("osm_value") in {"suburb", "neighbourhood"} else "")
        or ""
    ).strip()
    street = str(
        props.get("street")
        or (props.get("name") if props.get("osm_key") == "highway" else "")
        or ""
    ).strip()
    name = str(props.get("name") or "").strip()
    housenumber = str(props.get("housenumber") or "").strip()

    display_bits = [formatted]
    if props.get("country") and str(props["country"]).lower() not in formatted.lower():
        display_bits.append(str(props["country"]))

    return {
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "zoom": zoom,
        "name": name,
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
            "country": str(props.get("country") or ("India" if india_only else "")),
            "osm_key": str(props.get("osm_key") or ""),
            "osm_value": str(props.get("osm_value") or ""),
        },
    }


# --------------------------------------------------------------------------- #
# Photon query
# --------------------------------------------------------------------------- #

def _query_photon(
    client: httpx.Client,
    q: str,
    limit: int = 8,
    india_only: bool = True,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "q": q,
        "limit": limit,
        "lang": "en",
    }
    if india_only:
        # Lightweight India center bias — no heavy bbox
        params["lat"] = INDIA_BIAS_LAT
        params["lon"] = INDIA_BIAS_LON
        params["location_bias_scale"] = 0.5
    resp = client.get(PHOTON_SEARCH_URL, params=params, timeout=PHOTON_SEARCH_TIMEOUT)
    resp.raise_for_status()
    payload = resp.json()
    features = payload.get("features") or []
    parsed: list[dict[str, Any]] = []
    seen_labels: set[str] = set()
    for feat in features:
        item = _parse_photon_feature(feat, india_only=india_only)
        if item and item["formatted_address"].lower() not in seen_labels:
            seen_labels.add(item["formatted_address"].lower())
            parsed.append(item)
    return parsed


# --------------------------------------------------------------------------- #
# Nominatim fallback
# --------------------------------------------------------------------------- #

def _parse_nominatim_item(item: dict[str, Any], india_only: bool = True) -> dict[str, Any] | None:
    addr = item.get("address") or {}
    cc = str(addr.get("country_code") or "").upper()
    if india_only and cc and cc != "IN":
        return None
    lat_raw = item.get("lat")
    lon_raw = item.get("lon")
    if lat_raw is None or lon_raw is None:
        return None
    lat, lon = float(lat_raw), float(lon_raw)

    housenumber = str(addr.get("house_number") or "").strip()
    street = str(addr.get("road") or "").strip()
    locality = str(
        addr.get("suburb")
        or addr.get("neighbourhood")
        or addr.get("city_district")
        or addr.get("quarter")
        or addr.get("village")
        or ""
    ).strip()
    city = str(addr.get("city") or addr.get("town") or addr.get("state_district") or addr.get("county") or "").strip()
    district = str(addr.get("county") or addr.get("state_district") or "").strip()
    state = str(addr.get("state") or "").strip()
    postcode = str(addr.get("postcode") or "").strip()
    name = str(item.get("name") or "").strip()

    parts: list[str] = []
    seen_lower: set[str] = set()
    for p in (name, housenumber, street, locality, city, state, postcode):
        if p and p.lower() not in seen_lower:
            parts.append(p)
            seen_lower.add(p.lower())
    formatted = ", ".join(parts)
    if not formatted:
        return None

    if housenumber:
        accuracy, zoom = "Exact Building / Street", 17
    elif street:
        accuracy, zoom = "Street / Place Level", 16
    elif locality:
        accuracy, zoom = "Locality / Sector Level", 14
    else:
        accuracy, zoom = "City / District Level", 12

    return {
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "zoom": zoom,
        "name": name,
        "display_name": str(item.get("display_name") or formatted),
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
            "country": str(addr.get("country") or ("India" if india_only else "")),
            "osm_key": str(item.get("category") or ""),
            "osm_value": str(item.get("type") or ""),
        },
    }


def _query_nominatim(
    client: httpx.Client,
    q: str,
    limit: int = 8,
    india_only: bool = True,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "q": q,
        "format": "jsonv2",
        "addressdetails": 1,
        "limit": limit,
        "accept-language": "en",
    }
    if india_only:
        params["countrycodes"] = "in"
    resp = client.get(NOMINATIM_SEARCH_URL, params=params, timeout=NOMINATIM_TIMEOUT)
    resp.raise_for_status()
    items = resp.json() or []
    parsed: list[dict[str, Any]] = []
    seen_labels: set[str] = set()
    for entry in items:
        item = _parse_nominatim_item(entry, india_only=india_only)
        if item and item["formatted_address"].lower() not in seen_labels:
            seen_labels.add(item["formatted_address"].lower())
            parsed.append(item)
    return parsed


# --------------------------------------------------------------------------- #
# Public search entry point
# --------------------------------------------------------------------------- #

def search_address_location(
    query: str,
    limit: int = 8,
    india_only: bool = True,
    alt_query: str = "",
) -> dict[str, Any]:
    """Search Photon (OpenStreetMap) server-side with automatic Nominatim fallback & caching.

    Query strategy (all skipped if an earlier step produced results):
        1. Photon   with corrected query
        2. Photon   with raw (uncorrected) query, if different — catches over-correction
        3. Photon   with alt_query from frontend, if provided
        4. Photon   with broader fallback queries
        5. Photon   with per-token typo variants (new)
        6. Nominatim with corrected
        7. Nominatim with raw / alt / fallback as needed
    """
    t0 = time.monotonic()
    raw = " ".join((query or "").strip().split())
    alt_clean = " ".join((alt_query or "").strip().split())
    if not raw or len(raw) < 2:
        return {
            "online": True,
            "cached": False,
            "original_query": raw,
            "corrected_query": raw,
            "corrections": [],
            "partial_fallback": False,
            "results": [],
            "message": "Enter at least 2 characters to search addresses.",
        }

    safe_limit = max(1, min(limit, 8))
    corrected_query, corrections = preprocess_address_for_search(raw)
    search_text = corrected_query or raw
    india_tag = "IN" if india_only else "ALL"
    cache_key = f"search:{safe_limit}:{india_tag}:{search_text.lower()}:{alt_clean.lower()}"
    neg_key = f"neg:search:{india_tag}"

    # Cache hit
    cached = _cache_get(cache_key)
    if cached is not None:
        logger.info("geocode search cache=hit len=%d results=%d", len(raw), len(cached.get("results", [])))
        return {
            **cached,
            "cached": True,
            "original_query": raw,
            "corrections": corrections,
            "corrected_query": search_text,
        }

    # Negative cache (provider-wide outage window)
    if _negative_get(neg_key):
        logger.warning("geocode search negative-cache len=%d", len(raw))
        return {
            "online": False,
            "cached": False,
            "original_query": raw,
            "corrected_query": search_text,
            "corrections": corrections,
            "partial_fallback": False,
            "results": [],
            "message": "OpenStreetMap address search is temporarily unavailable. Core offline checking still works.",
        }

    partial_fallback = False
    provider = "photon"
    results: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    photon_err_type: str | None = None

    def _merge(items: list[dict[str, Any]]) -> None:
        for item in items:
            key = f"{item['lat']:.4f},{item['lon']:.4f}|{item['formatted_address'].lower()}"
            if key not in seen_keys:
                seen_keys.add(key)
                results.append(item)

    with httpx.Client(timeout=PHOTON_SEARCH_TIMEOUT, headers=HEADERS) as client:
        # ---- Photon stage ----
        try:
            _merge(_query_photon(client, search_text, limit=8, india_only=india_only))

            # Retry raw — only if it differs and we still need more
            if not results and raw.lower() != search_text.lower():
                try:
                    _merge(_query_photon(client, raw, limit=8, india_only=india_only))
                except (httpx.TimeoutException, Exception):
                    pass

            # Retry alt from frontend
            if not results and alt_clean and alt_clean.lower() != search_text.lower():
                alt_norm, _ = preprocess_address_for_search(alt_clean)
                try:
                    _merge(_query_photon(client, alt_norm or alt_clean, limit=8, india_only=india_only))
                except (httpx.TimeoutException, Exception):
                    pass

            # Broader fallback queries
            if not results:
                for fq in _fallback_queries(search_text):
                    try:
                        found = _query_photon(client, fq, limit=8, india_only=india_only)
                    except (httpx.TimeoutException, Exception):
                        continue
                    if found:
                        _merge(found)
                        partial_fallback = True
                        break

            # Fuzzy per-token retry (new) — use RAW, not corrected, to catch over-correction
            if not results:
                for vq in _retry_variants(raw):
                    try:
                        found = _query_photon(client, vq, limit=6, india_only=india_only)
                    except (httpx.TimeoutException, Exception):
                        continue
                    if found:
                        _merge(found)
                        if len(results) >= safe_limit:
                            break

        except httpx.TimeoutException:
            photon_err_type = "timeout"
            logger.warning("geocode search photon=timeout len=%d", len(raw))
        except Exception:
            photon_err_type = "unavailable"
            logger.warning("geocode search photon=unavailable len=%d", len(raw))

        # ---- Nominatim fallback ----
        if not results:
            try:
                nom_items = _query_nominatim(client, search_text, limit=8, india_only=india_only)
                if not nom_items and raw.lower() != search_text.lower():
                    try:
                        nom_items = _query_nominatim(client, raw, limit=8, india_only=india_only)
                    except (httpx.TimeoutException, Exception):
                        pass
                if not nom_items and alt_clean and alt_clean.lower() != search_text.lower():
                    alt_norm, _ = preprocess_address_for_search(alt_clean)
                    try:
                        nom_items = _query_nominatim(client, alt_norm or alt_clean, limit=8, india_only=india_only)
                    except (httpx.TimeoutException, Exception):
                        pass
                if nom_items:
                    _merge(nom_items)
                    provider = "nominatim"
                    photon_err_type = None
            except httpx.TimeoutException:
                if photon_err_type is None:
                    photon_err_type = "timeout"
                logger.warning("geocode search nominatim=timeout len=%d", len(raw))
            except Exception:
                if photon_err_type is None:
                    photon_err_type = "unavailable"
                logger.warning("geocode search nominatim=unavailable len=%d", len(raw))

    # Total provider failure
    if not results and photon_err_type is not None:
        _negative_set(neg_key)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        logger.warning("geocode search status=%s ms=%d len=%d", photon_err_type, elapsed_ms, len(raw))
        err_msg = (
            "Address search timed out while contacting OpenStreetMap services. Core offline checking still works."
            if photon_err_type == "timeout"
            else "OpenStreetMap address search is temporarily unavailable. Core offline checking still works."
        )
        return {
            "online": False,
            "cached": False,
            "original_query": raw,
            "corrected_query": search_text,
            "corrections": corrections,
            "partial_fallback": False,
            "results": [],
            "message": err_msg,
        }

    top_results = results[:safe_limit]
    if top_results:
        source_label = "OpenStreetMap Nominatim (fallback)" if provider == "nominatim" else "OpenStreetMap Photon"
        msg = (
            f"Matched locality level ({len(top_results)} candidate(s)) — house/plot number is not invented."
            if partial_fallback
            else f"Found {len(top_results)} matching location(s) via {source_label}."
        )
    else:
        msg = (
            "No matching location found in India. Try including locality, city, or PIN code."
            if india_only
            else "No matching location found. Try including locality, city, or postal code."
        )

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    logger.info(
        "geocode search status=ok provider=%s cache=miss ms=%d results=%d",
        provider, elapsed_ms, len(top_results),
    )

    response_payload = {
        "online": True,
        "cached": False,
        "original_query": raw,
        "corrected_query": search_text,
        "corrections": corrections,
        "partial_fallback": partial_fallback,
        "results": top_results,
        "message": msg,
    }
    _cache_set(cache_key, response_payload)
    return response_payload


# --------------------------------------------------------------------------- #
# Reverse geocoding
# --------------------------------------------------------------------------- #

def reverse_geocode_location(lat: float, lon: float, india_only: bool = False) -> dict[str, Any]:
    """Reverse-geocode a pin coordinate → structured address via Photon + Nominatim fallback."""
    t0 = time.monotonic()
    rlat = round(float(lat), 5)
    rlon = round(float(lon), 5)
    cache_key = f"rev:{'IN' if india_only else 'ALL'}:{rlat}:{rlon}"
    neg_key = f"neg:rev:{'IN' if india_only else 'ALL'}"

    cached = _cache_get(cache_key)
    if cached is not None:
        logger.info("geocode reverse cache=hit")
        return {**cached, "cached": True}

    if _negative_get(neg_key):
        return {
            "online": False,
            "cached": False,
            "result": None,
            "message": "Reverse geocoding is temporarily unavailable or timed out.",
        }

    result = None
    err_type: str | None = None

    with httpx.Client(timeout=PHOTON_SEARCH_TIMEOUT, headers=HEADERS) as client:
        # Photon reverse
        try:
            resp = client.get(
                PHOTON_REVERSE_URL,
                params={"lat": rlat, "lon": rlon, "lang": "en"},
                timeout=PHOTON_SEARCH_TIMEOUT,
            )
            resp.raise_for_status()
            payload = resp.json()
            for feat in payload.get("features") or []:
                parsed = _parse_photon_feature(feat, india_only=india_only)
                if parsed:
                    parsed["lat"] = round(float(lat), 6)
                    parsed["lon"] = round(float(lon), 6)
                    result = parsed
                    break
        except httpx.TimeoutException:
            err_type = "timeout"
        except Exception:
            err_type = "unavailable"

        # Nominatim reverse fallback
        if result is None:
            try:
                resp = client.get(
                    NOMINATIM_REVERSE_URL,
                    params={
                        "format": "jsonv2",
                        "addressdetails": 1,
                        "lat": rlat,
                        "lon": rlon,
                        "accept-language": "en",
                    },
                    timeout=NOMINATIM_TIMEOUT,
                )
                resp.raise_for_status()
                nom_data = resp.json()
                parsed_nom = (
                    _parse_nominatim_item(nom_data, india_only=india_only)
                    if isinstance(nom_data, dict) else None
                )
                if parsed_nom:
                    parsed_nom["lat"] = round(float(lat), 6)
                    parsed_nom["lon"] = round(float(lon), 6)
                    result = parsed_nom
                    err_type = None
            except httpx.TimeoutException:
                if err_type is None:
                    err_type = "timeout"
            except Exception:
                if err_type is None:
                    err_type = "unavailable"

    if result is None and err_type is not None:
        _negative_set(neg_key)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        logger.warning("geocode reverse status=%s ms=%d", err_type, elapsed_ms)
        return {
            "online": False,
            "cached": False,
            "result": None,
            "message": "Reverse geocoding is temporarily unavailable or timed out.",
        }

    if result is None:
        return {
            "online": True,
            "cached": False,
            "result": None,
            "message": "No address details found at this pin coordinate; coordinates preserved.",
        }

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    logger.info("geocode reverse status=ok cache=miss ms=%d", elapsed_ms)
    out = {
        "online": True,
        "cached": False,
        "result": result,
        "message": "Location resolved from adjusted map pin.",
    }
    _cache_set(cache_key, out)
    return out


# --------------------------------------------------------------------------- #
# Nearby localities + PIN-code offices
# --------------------------------------------------------------------------- #

def lookup_area_details(lat: float, lon: float, pin: str = "") -> dict[str, Any]:
    """Best-effort lookup for India Post PIN offices & nearby localities."""
    clean_pin = re.sub(r"\D", "", str(pin or ""))[:6]
    rlat = round(float(lat), 4)
    rlon = round(float(lon), 4)
    cache_key = f"areas:{clean_pin}:{rlat}:{rlon}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    pin_areas: list[dict[str, str]] = []
    nearby_areas: list[dict[str, Any]] = []
    pin_status = "unavailable"
    nearby_status = "unavailable"

    with httpx.Client(timeout=min(GEOCODE_TIMEOUT_SECONDS, 5.0), headers=HEADERS) as client:
        # PIN → post offices
        if len(clean_pin) == 6:
            try:
                r = client.get(POSTAL_PINCODE_URL.format(pin=clean_pin))
                r.raise_for_status()
                j = r.json()
                po = (j[0].get("PostOffice") if isinstance(j, list) and j else None) or []
                pin_areas = [
                    {
                        "name": str(p.get("Name") or ""),
                        "query": ", ".join(
                            x for x in (p.get("Name"), p.get("District"), p.get("State")) if x
                        ),
                    }
                    for p in po
                    if p.get("Name")
                ]
                pin_status = "ok"
            except Exception:
                pin_status = "unavailable"
        else:
            pin_status = "none"

        # Overpass → nearby named localities within 3 km
        try:
            ql = (
                f'[out:json][timeout:8];node["place"~"suburb|neighbourhood|quarter|village|locality|town|hamlet"]'
                f'["name"](around:3000,{rlat},{rlon});out 30;'
            )
            r = client.post(OVERPASS_API_URL, data={"data": ql}, timeout=min(GEOCODE_TIMEOUT_SECONDS, 6.0))
            r.raise_for_status()
            j = r.json()
            els = []
            cos_lat = math.cos(math.radians(rlat))
            for e in j.get("elements") or []:
                name = (e.get("tags") or {}).get("name")
                elat = e.get("lat")
                elon = e.get("lon")
                if name and elat is not None and elon is not None:
                    d = math.hypot(float(elat) - rlat, (float(elon) - rlon) * cos_lat)
                    els.append({"name": str(name), "lat": float(elat), "lon": float(elon), "_d": d})
            els.sort(key=lambda x: x["_d"])
            nearby_areas = [{"name": e["name"], "lat": e["lat"], "lon": e["lon"]} for e in els[:25]]
            nearby_status = "ok"
        except Exception:
            nearby_status = "unavailable"

    out = {
        "cached": False,
        "pin_status": pin_status,
        "nearby_status": nearby_status,
        "pin_areas": pin_areas,
        "nearby_areas": nearby_areas,
    }
    if pin_status == "ok" or nearby_status == "ok":
        _cache_set(cache_key, out)
    return out