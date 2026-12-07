"""Offline Indian address structure & spelling validator.

Works completely offline using a built-in dataset of Indian cities, states,
common localities, and RapidFuzz spelling suggestions. Never claims geographic
verification solely from structural completeness.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from rapidfuzz import fuzz, process

from backend.matching.normalizer import is_blank

# Built-in Indian states & UTs (canonical -> common aliases/misspellings)
INDIAN_STATES: dict[str, str] = {
    "andhra pradesh": "Andhra Pradesh",
    "arunachal pradesh": "Arunachal Pradesh",
    "assam": "Assam",
    "bihar": "Bihar",
    "chandigarh": "Chandigarh",
    "chhattisgarh": "Chhattisgarh",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "goa": "Goa",
    "gujarat": "Gujarat",
    "haryana": "Haryana",
    "himachal pradesh": "Himachal Pradesh",
    "jammu and kashmir": "Jammu and Kashmir",
    "jammu & kashmir": "Jammu and Kashmir",
    "jharkhand": "Jharkhand",
    "karnataka": "Karnataka",
    "kerala": "Kerala",
    "madhya pradesh": "Madhya Pradesh",
    "maharashtra": "Maharashtra",
    "manipur": "Manipur",
    "meghalaya": "Meghalaya",
    "mizoram": "Mizoram",
    "nagaland": "Nagaland",
    "odisha": "Odisha",
    "orissa": "Odisha",
    "puducherry": "Puducherry",
    "punjab": "Punjab",
    "panjab": "Punjab",
    "rajasthan": "Rajasthan",
    "sikkim": "Sikkim",
    "tamil nadu": "Tamil Nadu",
    "telangana": "Telangana",
    "tripura": "Tripura",
    "uttar pradesh": "Uttar Pradesh",
    "uttarakhand": "Uttarakhand",
    "west bengal": "West Bengal",
}

# Built-in major Indian cities/districts -> state mapping
INDIAN_CITIES: dict[str, str] = {
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "gurgaon": "Haryana",
    "gurugram": "Haryana",
    "faridabad": "Haryana",
    "panchkula": "Haryana",
    "rewari": "Haryana",
    "sirsa": "Haryana",
    "hisar": "Haryana",
    "rohtak": "Haryana",
    "karnal": "Haryana",
    "panipat": "Haryana",
    "ambala": "Haryana",
    "sonipat": "Haryana",
    "bahadurgarh": "Haryana",
    "yamunanagar": "Haryana",
    "kurukshetra": "Haryana",
    "bhiwani": "Haryana",
    "noida": "Uttar Pradesh",
    "greater noida": "Uttar Pradesh",
    "ghaziabad": "Uttar Pradesh",
    "lucknow": "Uttar Pradesh",
    "kanpur": "Uttar Pradesh",
    "prayagraj": "Uttar Pradesh",
    "allahabad": "Uttar Pradesh",
    "varanasi": "Uttar Pradesh",
    "agra": "Uttar Pradesh",
    "meerut": "Uttar Pradesh",
    "bareilly": "Uttar Pradesh",
    "moradabad": "Uttar Pradesh",
    "aligarh": "Uttar Pradesh",
    "gorakhpur": "Uttar Pradesh",
    "mathura": "Uttar Pradesh",
    "jhansi": "Uttar Pradesh",
    "saharanpur": "Uttar Pradesh",
    "chandigarh": "Chandigarh",
    "mohali": "Punjab",
    "zirakpur": "Punjab",
    "ludhiana": "Punjab",
    "amritsar": "Punjab",
    "jalandhar": "Punjab",
    "patiala": "Punjab",
    "bathinda": "Punjab",
    "dhuri": "Punjab",
    "sangrur": "Punjab",
    "pathankot": "Punjab",
    "hoshiarpur": "Punjab",
    "moga": "Punjab",
    "jaipur": "Rajasthan",
    "jodhpur": "Rajasthan",
    "udaipur": "Rajasthan",
    "kota": "Rajasthan",
    "bikaner": "Rajasthan",
    "ajmer": "Rajasthan",
    "alwar": "Rajasthan",
    "bhilwara": "Rajasthan",
    "bhiwadi": "Rajasthan",
    "haldwani": "Uttarakhand",
    "dehradun": "Uttarakhand",
    "haridwar": "Uttarakhand",
    "roorkee": "Uttarakhand",
    "rudrapur": "Uttarakhand",
    "nainital": "Uttarakhand",
    "mumbai": "Maharashtra",
    "pune": "Maharashtra",
    "nagpur": "Maharashtra",
    "thane": "Maharashtra",
    "nashik": "Maharashtra",
    "aurangabad": "Maharashtra",
    "navi mumbai": "Maharashtra",
    "kolhapur": "Maharashtra",
    "ahmedabad": "Gujarat",
    "surat": "Gujarat",
    "vadodara": "Gujarat",
    "rajkot": "Gujarat",
    "gandhinagar": "Gujarat",
    "bhavnagar": "Gujarat",
    "jamnagar": "Gujarat",
    "indore": "Madhya Pradesh",
    "bhopal": "Madhya Pradesh",
    "gwalior": "Madhya Pradesh",
    "jabalpur": "Madhya Pradesh",
    "ujjain": "Madhya Pradesh",
    "bengaluru": "Karnataka",
    "bangalore": "Karnataka",
    "mysuru": "Karnataka",
    "mangaluru": "Karnataka",
    "hubballi": "Karnataka",
    "hospet": "Karnataka",
    "belagavi": "Karnataka",
    "chennai": "Tamil Nadu",
    "coimbatore": "Tamil Nadu",
    "madurai": "Tamil Nadu",
    "salem": "Tamil Nadu",
    "tiruchirappalli": "Tamil Nadu",
    "hyderabad": "Telangana",
    "secunderabad": "Telangana",
    "warangal": "Telangana",
    "visakhapatnam": "Andhra Pradesh",
    "vijayawada": "Andhra Pradesh",
    "tirupati": "Andhra Pradesh",
    "guntur": "Andhra Pradesh",
    "kolkata": "West Bengal",
    "siliguri": "West Bengal",
    "howrah": "West Bengal",
    "durgapur": "West Bengal",
    "bhubaneswar": "Odisha",
    "cuttack": "Odisha",
    "rourkela": "Odisha",
    "puri": "Odisha",
    "patna": "Bihar",
    "gaya": "Bihar",
    "muzaffarpur": "Bihar",
    "ranchi": "Jharkhand",
    "jamshedpur": "Jharkhand",
    "dhanbad": "Jharkhand",
    "raipur": "Chhattisgarh",
    "bilaspur": "Chhattisgarh",
    "guwahati": "Assam",
    "dibrugarh": "Assam",
    "jorhat": "Assam",
    "silchar": "Assam",
    "vasco": "Goa",
    "panaji": "Goa",
    "margao": "Goa",
    "sangolda": "Goa",
    "mapusa": "Goa",
    "jammu": "Jammu and Kashmir",
    "srinagar": "Jammu and Kashmir",
    "shimla": "Himachal Pradesh",
    "solan": "Himachal Pradesh",
    "dharamshala": "Himachal Pradesh",
    "kochi": "Kerala",
    "thiruvananthapuram": "Kerala",
    "kozhikode": "Kerala",
    "thrissur": "Kerala",
}

COMMON_ADDRESS_MISSPELLINGS: dict[str, str] = {
    "panjab": "Punjab",
    "gurgoan": "Gurugram",
    "gurgaun": "Gurugram",
    "banglore": "Bengaluru",
    "hydrabad": "Hyderabad",
    "hyderbad": "Hyderabad",
    "ludiana": "Ludhiana",
    "jodpur": "Jodhpur",
    "merrut": "Meerut",
    "bhubneshwar": "Bhubaneswar",
    "bhubaneshwar": "Bhubaneswar",
    "ghaziabd": "Ghaziabad",
    "panchkulla": "Panchkula",
    "mohalli": "Mohali",
    "chandigrah": "Chandigarh",
    "sliver city": "Silver City",
    "vhr": "Vihar",
    "ngr": "Nagar",
    "encl": "Enclave",
    "extn": "Extension",
    "clny": "Colony",
    "sec": "Sector",
}

KNOWN_INDIAN_PLACE_NAMES: list[str] = sorted(
    {k.title() for k in INDIAN_CITIES} | {v for v in INDIAN_STATES.values()}
)

SPECIFIC_REF_RE = re.compile(
    r"\b(?:house\s*no|h\.?\s*no?\.?|plot|flat|tower|floor|flr|block|blk|sector|sec|phase|ph|"
    r"pocket|pkt|road|rd|marg|street|st|lane|ln|gali|colony|vihar|nagar|enclave|extension|"
    r"extn|park|villa|residency|apartments?|society|city|town|market|chowk|bazar|dlf|gk)\b|"
    r"\b[a-z]{1,3}[-/ ]?\d{1,4}\b|\b\d{1,4}[-/][a-z0-9]{1,4}\b",
    re.IGNORECASE,
)

PIN_RE = re.compile(r"\b(\d{6})\b")


@dataclass
class SpellingSuggestion:
    original: str
    suggested: str
    confidence: float


@dataclass
class AddressValidationResult:
    valid: bool
    is_structurally_complete: bool
    detected_city: str | None = None
    detected_state: str | None = None
    detected_pin: str | None = None
    pin_valid: bool | None = None
    has_specific_locality: bool = False
    missing_components: list[str] = field(default_factory=list)
    spelling_suggestions: list[SpellingSuggestion] = field(default_factory=list)
    suggested_address: str | None = None
    warnings: list[str] = field(default_factory=list)
    notice: str = (
        "Structural check uses an offline Indian city/PIN reference only; "
        "it does not guarantee physical/geographic existence."
    )


def validate_address(address: str | None) -> AddressValidationResult:
    """Inspect address structure, PIN code, city/state, and potential typos offline."""
    if is_blank(address):
        return AddressValidationResult(
            valid=False,
            is_structurally_complete=False,
            missing_components=["Address"],
            warnings=["Address is required and cannot be empty."],
        )

    raw = " ".join(str(address).strip().split())
    low = raw.lower()
    clean_tokens = re.findall(r"[a-zA-Z]+", low)

    # 1. PIN code check
    pin_match = PIN_RE.search(raw)
    detected_pin: str | None = None
    pin_valid: bool | None = None
    warnings: list[str] = []
    if pin_match:
        detected_pin = pin_match.group(1)
        # Valid Indian PIN codes start with digits 1..8 (9 is Army Postal Service)
        pin_valid = detected_pin[0] in {"1", "2", "3", "4", "5", "6", "7", "8", "9"}
        if not pin_valid:
            warnings.append(f"PIN code '{detected_pin}' does not match Indian PIN format.")
    else:
        # Check for malformed 5 or 7 digit numbers that look like broken PINs
        bad_pin = re.search(r"\b\d{5}\b|\b\d{7}\b", raw)
        if bad_pin:
            warnings.append(f"Possible malformed PIN code '{bad_pin.group(0)}' (Indian PINs have 6 digits).")

    # 2. City & State detection (check longest names first)
    detected_city: str | None = None
    detected_state: str | None = None

    for city in sorted(INDIAN_CITIES.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(city)}\b", low):
            detected_city = "New Delhi" if city == "new delhi" else ("Gurugram" if city in {"gurgaon", "gurugram"} else ("Bengaluru" if city in {"bangalore", "bengaluru"} else ("Prayagraj" if city in {"allahabad", "prayagraj"} else city.title())))
            detected_state = INDIAN_CITIES[city]
            break

    if not detected_state:
        for state_key, state_val in sorted(INDIAN_STATES.items(), key=lambda x: len(x[0]), reverse=True):
            if re.search(rf"\b{re.escape(state_key)}\b", low):
                detected_state = state_val
                break

    # 3. Specific locality / house / block / sector / road check
    has_specific_locality = bool(SPECIFIC_REF_RE.search(raw)) or (
        len([t for t in raw.replace(",", " ").split() if len(t) > 2]) >= 3
    )

    missing_components: list[str] = []
    if not has_specific_locality:
        missing_components.append("House/Plot/Block/Sector/Street/Locality reference")
    if not detected_city and not detected_state:
        missing_components.append("City or District")
    if not detected_pin:
        missing_components.append("6-digit PIN code (recommended)")

    # 4. Spelling suggestions (direct known misspellings + RapidFuzz city/state fuzzy check)
    suggestions: list[SpellingSuggestion] = []
    seen_orig: set[str] = set()
    suggested_text = raw

    for wrong, right in COMMON_ADDRESS_MISSPELLINGS.items():
        pattern = re.compile(rf"\b{re.escape(wrong)}\b", re.IGNORECASE)
        if pattern.search(raw):
            suggestions.append(SpellingSuggestion(original=wrong, suggested=right, confidence=96.0))
            seen_orig.add(wrong.lower())
            suggested_text = pattern.sub(right, suggested_text)

    # Fuzzy check capitalized/trailing tokens or all alpha tokens >= 5 chars not already matched
    known_low = {c.lower() for c in KNOWN_INDIAN_PLACE_NAMES} | {
        "sector", "phase", "block", "house", "floor", "tower", "road", "street",
        "lane", "nagar", "vihar", "colony", "enclave", "extension", "apartment",
        "apartments", "villa", "garden", "gardens", "heights", "residency",
        "marg", "chowk", "market", "industrial", "area", "estate", "phase",
        "pocket", "opposite", "near", "behind", "front", "south", "north",
        "east", "west", "central", "greater", "civil", "lines", "model", "town",
        "green", "park", "silver", "city", "india", "kunj", "puram", "bagh",
        "sarai", "bazar", "mandi", "khasra", "village", "tehsil", "district",
    }

    for tok in clean_tokens:
        if len(tok) < 5 or tok in known_low or tok in seen_orig:
            continue
        match = process.extractOne(
            tok.title(),
            KNOWN_INDIAN_PLACE_NAMES,
            scorer=fuzz.ratio,
            score_cutoff=83.0,
        )
        if match:
            cand, score, _ = match
            if cand.lower() != tok:
                suggestions.append(
                    SpellingSuggestion(original=tok, suggested=cand, confidence=round(float(score), 1))
                )
                seen_orig.add(tok)
                suggested_text = re.sub(rf"\b{re.escape(tok)}\b", cand, suggested_text, flags=re.IGNORECASE)

    if not has_specific_locality:
        warnings.append("Address appears too brief (missing house, block, sector, road, or locality details).")
    if not detected_city and not detected_state:
        warnings.append("Could not identify a known Indian city/district/state in the address.")

    is_complete = has_specific_locality and (detected_city is not None or detected_state is not None) and (pin_valid is not False)
    final_suggestion = suggested_text if suggested_text != raw and suggestions else None

    return AddressValidationResult(
        valid=True,  # non-empty address; completeness warnings guide user
        is_structurally_complete=is_complete,
        detected_city=detected_city,
        detected_state=detected_state,
        detected_pin=detected_pin,
        pin_valid=pin_valid,
        has_specific_locality=has_specific_locality,
        missing_components=missing_components,
        spelling_suggestions=suggestions,
        suggested_address=final_suggestion,
        warnings=warnings,
    )
