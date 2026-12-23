"""Reusable global normalization utilities for text, mobiles, addresses, and names.

Never mutates original Excel records; produces normalized comparison representations.
"""

from __future__ import annotations

import math
import re
from typing import Any

from backend.catalog import canonicalize_dealer, canonicalize_sales_person

# Common address abbreviations -> expanded canonical tokens
ADDRESS_ABBREVIATIONS: dict[str, str] = {
    "hn": "house no",
    "h no": "house no",
    "h n": "house no",
    "hno": "house no",
    "house number": "house no",
    "p no": "plot no",
    "pno": "plot no",
    "f no": "flat no",
    "fno": "flat no",
    "blk": "block",
    "sec": "sector",
    "sect": "sector",
    "sectr": "sector",
    "sctor": "sector",
    "secter": "sector",
    "ph": "phase",
    "rd": "road",
    "marg": "road",
    "st": "street",
    "ln": "lane",
    "gali": "lane",
    "ave": "avenue",
    "apt": "apartment",
    "apts": "apartments",
    "app": "apartment",
    "apprt": "apartment",
    "appartment": "apartment",
    "appartments": "apartments",
    "soc": "society",
    "coop": "cooperative",
    "opp": "opposite",
    "nr": "near",
    "bldg": "building",
    "flr": "floor",
    "fl": "floor",
    "flt": "flat",
    "plt": "plot",
    "twr": "tower",
    "pkt": "pocket",
    "extn": "extension",
    "ext": "extension",
    "extention": "extension",
    "encl": "enclave",
    "enclove": "enclave",
    "enceve": "enclave",
    "ngr": "nagar",
    "vhr": "vihar",
    "clny": "colony",
    "indl": "industrial",
    "industral": "industrial",
    "industries": "industrial",
    "inst": "institutional",
    "dist": "district",
    "distt": "district",
    "po": "post office",
    "ps": "police station",
    "add": "",
    "addr": "",
    "address": "",
}

# Verified Indian location / spelling aliases (lowercase)
LOCATION_ALIASES: dict[str, str] = {
    "gurgaon": "gurugram",
    "gurgoan": "gurugram",
    "gurgaun": "gurugram",
    "gurgam": "gurugram",
    "gurugra": "gurugram",
    "ggn": "gurugram",
    "hr": "haryana",
    "hry": "haryana",
    "dl": "delhi",
    "n d": "delhi",
    "new delhi": "delhi",
    "g noida": "greater noida",
    "gr noida": "greater noida",
    "ncr": "delhi ncr",
    "up": "uttar pradesh",
    "u p": "uttar pradesh",
    "uk": "uttarakhand",
    "ua": "uttarakhand",
    "panjab": "punjab",
    "pb": "punjab",
    "rj": "rajasthan",
    "raj": "rajasthan",
    "mp": "madhya pradesh",
    "mh": "maharashtra",
    "gj": "gujarat",
    "hp": "himachal pradesh",
    "jk": "jammu kashmir",
    "j k": "jammu kashmir",
    "ap": "andhra pradesh",
    "ts": "telangana",
    "tn": "tamil nadu",
    "ka": "karnataka",
    "kl": "kerala",
    "wb": "west bengal",
    "od": "odisha",
    "orissa": "odisha",
    "br": "bihar",
    "jh": "jharkhand",
    "cg": "chhattisgarh",
    "chd": "chandigarh",
    "chandigrah": "chandigarh",
    "banglore": "bengaluru",
    "bangalore": "bengaluru",
    "blr": "bengaluru",
    "blg": "bengaluru",
    "bombay": "mumbai",
    "calcutta": "kolkata",
    "madras": "chennai",
    "allahabad": "prayagraj",
    "hyd": "hyderabad",
    "hydrabad": "hyderabad",
    "hyderbad": "hyderabad",
    "ludiana": "ludhiana",
    "jodpur": "jodhpur",
    "merrut": "meerut",
    "bareli": "bareilly",
    "bhubneshwar": "bhubaneswar",
    "bhubaneshwar": "bhubaneswar",
    "bbsr": "bhubaneswar",
    "ghaziabd": "ghaziabad",
    "gzb": "ghaziabad",
    "nodia": "noida",
    "nida": "noida",
    "alhabad": "prayagraj",
    "fzd": "faridabad",
    "fbd": "faridabad",
    "fdb": "faridabad",
    "panchkulla": "panchkula",
    "pkl": "panchkula",
    "mohalli": "mohali",
    "gk": "greater kailash",
    "dlf ph": "dlf phase",
    "sec": "sector",
    "sliver city": "silver city",
    "panjabi": "punjabi",
    "eldco": "eldeco",
    "saphire": "sapphire",
    "dimond": "diamond",
    "mayfeild": "mayfield",
}


def is_blank(value: Any) -> bool:
    """Return True if value represents None, NaN, or empty/whitespace text."""
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return str(value).strip() == ""


def clean_display_value(value: Any) -> str:
    """Convert any cell value cleanly to display string without losing data."""
    if is_blank(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return " ".join(str(value).strip().split())


def normalize_text(value: Any) -> str:
    """Lowercase, strip, collapse spaces, and normalize punctuation."""
    if is_blank(value):
        return ""
    s = str(value).lower().strip()
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize_mobile_candidates(value: Any) -> list[str]:
    """Extract normalized 10-digit Indian mobile strings from a cell value.

    Handles:
    - Float values like 9876141557.0
    - Multiple numbers in one cell ('9818291893 - 9953530027', '9915002020 & 9815910063')
    - Leading +91 / 91 / 0 prefixes on 11-12 digit Indian numbers
    Never uses fuzzy matching.
    """
    if is_blank(value):
        return []
    if isinstance(value, float):
        if math.isnan(value):
            return []
        raw = str(int(value)) if value.is_integer() else str(value)
    elif isinstance(value, int):
        raw = str(value)
    else:
        raw = str(value).strip()

    # Split on common multi-number delimiters first (&, /, comma, newline, ' - ')
    chunks = re.split(r"[,/&\n;|]+|\s+-\s+|\s{2,}", raw)
    results: list[str] = []
    seen: set[str] = set()

    for chunk in chunks:
        digits = re.sub(r"\D", "", chunk)
        if not digits:
            continue
        candidate = _strip_indian_prefix(digits)
        if len(candidate) == 10 and candidate not in seen:
            seen.add(candidate)
            results.append(candidate)

    # Also handle concatenated digits separated only by single hyphens/spaces if single chunk failed
    if not results:
        digits = re.sub(r"\D", "", raw)
        if len(digits) == 20:
            for part in (digits[:10], digits[10:]):
                if part not in seen:
                    seen.add(part)
                    results.append(part)
        else:
            candidate = _strip_indian_prefix(digits)
            if len(candidate) == 10:
                results.append(candidate)

    return results


def _strip_indian_prefix(digits: str) -> str:
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    if len(digits) == 11 and digits.startswith("91"):
        # Sometimes 91 + 9 digits? Only strip if 12 digits or 11 starting with 0,
        # OR wait: inspect earlier weird mobile 91826605886 -> 91 + 9 digits! Don't blindly fabricate.
        return digits
    return digits


def normalize_single_mobile(value: Any) -> str:
    """Normalize a single input mobile number strictly to 10 digits or digits string."""
    if is_blank(value):
        return ""
    if isinstance(value, float):
        raw = str(int(value)) if value.is_integer() else str(value)
    else:
        raw = str(value).strip()
    digits = re.sub(r"\D", "", raw)
    return _strip_indian_prefix(digits)


def normalize_address(value: Any) -> str:
    """Normalize an address into canonical lowercase space-separated tokens."""
    if is_blank(value):
        return ""
    s = str(value).lower().strip()
    # Replace punctuation like '.', ',', '-', '/', '(', ')' with spaces,
    # keeping alphanumeric tokens cleanly separated (e.g., "H.No.-A-26" -> "h no a 26")
    s = re.sub(r"[,./\\()\[\]:;|#'\"&+]+", " ", s)
    # Separate letter+digit boundaries cleanly when joined with hyphens (e.g. "sec-93" -> "sec 93")
    s = re.sub(r"-+", " ", s)
    # Split attached letters/digits in prefixes like "sec93" or "ph1" or "h19" carefully:
    # Keep short house/plot codes like "a3" or "d52" intact, but expand "sec93" -> "sec 93", "ph1" -> "ph 1"
    s = re.sub(r"\b(sec|sect|sector|ph|phase|blk|block|flr|floor|pkt|pocket)(\d+)\b", r"\1 \2", s)
    s = re.sub(r"\s+", " ", s).strip()

    # Apply multi-word and single-word abbreviation & location aliases
    # First check 2-word phrases
    tokens = s.split()
    expanded: list[str] = []
    i = 0
    while i < len(tokens):
        if i + 1 < len(tokens):
            pair = f"{tokens[i]} {tokens[i + 1]}"
            if pair in ADDRESS_ABBREVIATIONS:
                rep = ADDRESS_ABBREVIATIONS[pair]
                if rep:
                    expanded.extend(rep.split())
                i += 2
                continue
            if pair in LOCATION_ALIASES:
                expanded.extend(LOCATION_ALIASES[pair].split())
                i += 2
                continue
        tok = tokens[i]
        if tok in ADDRESS_ABBREVIATIONS:
            rep = ADDRESS_ABBREVIATIONS[tok]
            if rep:
                expanded.extend(rep.split())
        elif tok in LOCATION_ALIASES:
            expanded.extend(LOCATION_ALIASES[tok].split())
        else:
            expanded.append(tok)
        i += 1

    return " ".join(expanded)


def normalize_sales_person(value: Any) -> str:
    """Normalize Sales Person using canonical alias mapping + lowercase/whitespace."""
    if is_blank(value):
        return ""
    canonical = canonicalize_sales_person(str(value))
    return normalize_text(canonical)


def normalize_dealer(value: Any) -> str:
    """Normalize Dealer using canonical alias mapping + lowercase/whitespace."""
    if is_blank(value):
        return ""
    canonical = canonicalize_dealer(str(value))
    return normalize_text(canonical)


def normalize_email(value: Any) -> str:
    """Normalize email address to lowercase stripped string."""
    if is_blank(value):
        return ""
    return str(value).strip().lower()
