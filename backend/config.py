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


DATA_DIR: Path = _resolve_data_dir()
BACKUP_DIR: Path = DATA_DIR / "backups"
ACTIVE_WORKBOOK_PATH: Path = DATA_DIR / "Quotation Details-latest.xlsx"
GSHEET_CACHE_PATH: Path = DATA_DIR / "gsheet_cache.json"
SAVED_GOOGLE_CREDENTIALS_PATH: Path = DATA_DIR / "google_credentials.json"
SAVED_GOOGLE_SHEET_CONFIG_PATH: Path = DATA_DIR / "google_sheet_config.json"
CUSTOM_ENTITIES_PATH: Path = DATA_DIR / "custom_entities.json"
VERIFIED_LOCATIONS_PATH: Path = DATA_DIR / "verified_locations.json"

MAX_UPLOAD_SIZE_BYTES: int = int(os.getenv("MAX_UPLOAD_MB", "25")) * 1024 * 1024
ALLOWED_EXTENSIONS: tuple[str, ...] = (".xlsx",)

# Duplicate detection thresholds
ADDRESS_STRONG_THRESHOLD: float = float(os.getenv("ADDRESS_STRONG_THRESHOLD", "95.0"))
ADDRESS_POSSIBLE_THRESHOLD: float = float(os.getenv("ADDRESS_POSSIBLE_THRESHOLD", "85.0"))
ADDRESS_WEAK_THRESHOLD: float = float(os.getenv("ADDRESS_WEAK_THRESHOLD", "50.0"))
USE_NEW_ADDRESS_ENGINE: bool = os.getenv("USE_NEW_ADDRESS_ENGINE", "true").strip().lower() in {
    "1", "true", "yes", "on",
}

# Optional online Photon (OpenStreetMap) geocoding
PHOTON_SEARCH_URL: str = os.getenv("PHOTON_SEARCH_URL", "https://photon.komoot.io/api")
PHOTON_REVERSE_URL: str = os.getenv("PHOTON_REVERSE_URL", "https://photon.komoot.io/reverse")
GEOCODE_TIMEOUT_SECONDS: float = float(os.getenv("GEOCODE_TIMEOUT_SECONDS", "6.0"))
GEOCODE_CACHE_TTL_SECONDS: int = int(os.getenv("GEOCODE_CACHE_TTL_SECONDS", "600"))

# Read-only Google Sheets duplicate-detection source (configured directly via environment variables)
DEFAULT_GOOGLE_SHEET_URL: str = (
    "https://docs.google.com/spreadsheets/d/1e2WZS5aYr4DdkyXcURg2P3uNGPoBdIGs_qh8RHIRwMk/edit?usp=sharing"
)

GOOGLE_SHEET_URL: str = os.getenv("GOOGLE_SHEET_URL", DEFAULT_GOOGLE_SHEET_URL).strip()
GOOGLE_SHEET_WORKSHEET_NAME: str = os.getenv(
    "GOOGLE_SHEET_WORKSHEET_NAME",
    "Start From-67378- Offer No.",
).strip()
GOOGLE_SHEET_CACHE_TTL_SECONDS: int = int(os.getenv("GOOGLE_SHEET_CACHE_TTL_SECONDS", "300"))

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
