"""Indian mobile number validator."""

from __future__ import annotations

from dataclasses import dataclass

from backend.matching.normalizer import is_blank, normalize_single_mobile


@dataclass
class MobileValidationResult:
    valid: bool
    normalized: str
    error: str | None = None


def validate_indian_mobile(value: str | None) -> MobileValidationResult:
    """Validate that a mobile number normalizes to a 10-digit Indian mobile (6-9 start)."""
    if is_blank(value):
        return MobileValidationResult(valid=False, normalized="", error="Mobile number is required.")

    normalized = normalize_single_mobile(value)
    if len(normalized) != 10 or not normalized.isdigit():
        return MobileValidationResult(
            valid=False,
            normalized=normalized,
            error=f"Mobile number must contain exactly 10 digits (got {len(normalized)} digits).",
        )

    if normalized[0] not in {"6", "7", "8", "9"}:
        return MobileValidationResult(
            valid=False,
            normalized=normalized,
            error="Invalid Indian mobile number: must start with 6, 7, 8, or 9.",
        )

    if len(set(normalized)) == 1:
        return MobileValidationResult(
            valid=False,
            normalized=normalized,
            error="Invalid mobile number: repeated single digit.",
        )

    return MobileValidationResult(valid=True, normalized=normalized, error=None)
