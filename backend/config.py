"""Application configuration for local and Render deployments."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _resolve_data_dir() -> Path:
    env_dir = os.getenv("DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    render_dir = Path("/data")
    if render_dir.exists() and os.access(render_dir, os.W_OK):
        return render_dir
    return BASE_DIR / "data"


def _resolve_excel_path(data_dir: Path) -> Path:
    raw = os.getenv("EXCEL_FILE_PATH", "").strip()
    if not raw:
        # Check persistent data_dir first, then default local filename
        candidate_in_data = data_dir / "Quotation Details-latest.xlsx"
        if candidate_in_data.exists():
            return candidate_in_data
        local_default = BASE_DIR / "Quotation Details-latest.xlsx"
        if local_default.exists():
            return local_default
        return candidate_in_data

    p = Path(raw)
    if p.is_absolute():
        return p
    direct = BASE_DIR / p
    if direct.exists():
        return direct
    # Handle "Data Feeding/Quotation Details-latest.xlsx" when CWD is already Data Feeding
    parts = p.parts
    if len(parts) > 1 and parts[0].lower() == BASE_DIR.name.lower():
        stripped = BASE_DIR.joinpath(*parts[1:])
        if stripped.exists():
            return stripped
        return stripped
    return direct


DATA_DIR: Path = _resolve_data_dir()
BACKUP_DIR: Path = DATA_DIR / "backups"
EXCEL_FILE_PATH: Path = _resolve_excel_path(DATA_DIR)
CUSTOM_ENTITIES_PATH: Path = DATA_DIR / "custom_entities.json"

MAX_UPLOAD_SIZE_BYTES: int = int(os.getenv("MAX_UPLOAD_MB", "25")) * 1024 * 1024
ALLOWED_EXTENSIONS: tuple[str, ...] = (".xlsx",)

# Duplicate detection thresholds
ADDRESS_STRONG_THRESHOLD: float = float(os.getenv("ADDRESS_STRONG_THRESHOLD", "95.0"))
ADDRESS_POSSIBLE_THRESHOLD: float = float(os.getenv("ADDRESS_POSSIBLE_THRESHOLD", "85.0"))
CUSTOMER_SUSPICIOUS_THRESHOLD: float = float(os.getenv("CUSTOMER_SUSPICIOUS_THRESHOLD", "88.0"))

# Optional online OpenStreetMap Nominatim geocoding
NOMINATIM_URL: str = os.getenv("NOMINATIM_URL", "https://nominatim.openstreetmap.org/search")
NOMINATIM_REVERSE_URL: str = os.getenv("NOMINATIM_REVERSE_URL", "https://nominatim.openstreetmap.org/reverse")
GEOCODE_TIMEOUT_SECONDS: float = float(os.getenv("GEOCODE_TIMEOUT_SECONDS", "6.0"))

# Optional read-only Google Sheets duplicate-detection source
DEFAULT_GOOGLE_CREDENTIAL_FILE: Path = BASE_DIR / "quotation-checker-credential.json"
DEFAULT_GOOGLE_SHEET_URL: str = (
    "https://docs.google.com/spreadsheets/d/1e2WZS5aYr4DdkyXcURg2P3uNGPoBdIGs_qh8RHIRwMk/edit?usp=sharing"
)


def _resolve_google_credentials_path() -> Path | None:
    raw = os.getenv("GOOGLE_CREDENTIALS_PATH", "").strip()
    if raw:
        p = Path(raw)
        return p if p.is_absolute() else (BASE_DIR / p)
    if DEFAULT_GOOGLE_CREDENTIAL_FILE.exists():
        return DEFAULT_GOOGLE_CREDENTIAL_FILE
    return None


GOOGLE_CREDENTIALS_PATH: Path | None = _resolve_google_credentials_path()
GOOGLE_CREDENTIALS_JSON: str = os.getenv("GOOGLE_CREDENTIALS_JSON", "").strip()
GOOGLE_SHEET_URL: str = os.getenv(
    "GOOGLE_SHEET_URL",
    DEFAULT_GOOGLE_SHEET_URL if (GOOGLE_CREDENTIALS_PATH or GOOGLE_CREDENTIALS_JSON) else "",
).strip()
GOOGLE_SHEET_CACHE_TTL_SECONDS: int = int(os.getenv("GOOGLE_SHEET_CACHE_TTL_SECONDS", "60"))

# Expected column order / logical keys
EXPECTED_COLUMNS: list[str] = [
    "Salutation",
    "Customer",
    "Address",
    "Mob. No.",
    "E-mail",
    "Sales Person",
    "Offer No.",
    "Dealer",
    "Remarks",
    "Date",
]

SALUTATION_OPTIONS: list[str] = [
    "Mr.",
    "Ms.",
    "Mrs.",
    "M/s.",
    "Dr.",
    "Arch.",
    "Ar.",
    "Col.",
    "Brig.",
    "Lt.",
    "CA.",
    "Sh.",
    "Smt.",
]
