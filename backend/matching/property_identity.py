"""Symmetric physical property identity analyzer.

Keeps house, plot, flat, and building numbers strictly separate.
Treats ambiguous pairs (e.g. 'A-254' vs '254', 'B-621' vs '621-B', or house vs plot)
as manual-review cases instead of automatic matches or blind merges.
"""

from __future__ import annotations

import re

from backend.matching.schemas import PropertyIdentityResult, StructuredAddress

_PREFIX_RE = re.compile(r"^([a-z]+)(\d+)$")
_SUFFIX_RE = re.compile(r"^(\d+)([a-z]+)$")
_DIGITS_RE = re.compile(r"^(\d+)$")


def _split_alnum(ident: str) -> tuple[str, str]:
    """Return (alpha_part, digit_part) for simple property codes, else ('', '')."""
    m = _PREFIX_RE.match(ident)
    if m:
        return m.group(1), m.group(2)
    m = _SUFFIX_RE.match(ident)
    if m:
        return m.group(2), m.group(1)
    m = _DIGITS_RE.match(ident)
    if m:
        return "", m.group(1)
    return "", ""


def _are_ambiguous_pair(id_a: str, id_b: str) -> str | None:
    """Detect ambiguous property pairs that require manual review (never auto-merge)."""
    alpha_a, dig_a = _split_alnum(id_a)
    alpha_b, dig_b = _split_alnum(id_b)
    if not dig_a or dig_a != dig_b:
        return None
    # One has a letter prefix/suffix and the other is bare numeric: e.g. 'a254' vs '254'
    if bool(alpha_a) != bool(alpha_b):
        return f"Ambiguous property identifier: '{id_a}' vs '{id_b}' (manual review required)"
    # Same letter & digits in reversed order: e.g. 'b621' vs '621b'
    if alpha_a and alpha_a == alpha_b and id_a != id_b:
        return f"Reversed property notation: '{id_a}' vs '{id_b}' (manual review recommended)"
    return None


def _compare_bucket(vals_a: set[str], vals_b: set[str], label: str) -> tuple[str, list[str], list[str], list[str]]:
    """Compare one typed property identifier bucket symmetrically."""
    if not vals_a and not vals_b:
        return "empty", [], [], []
    if not vals_a or not vals_b:
        return "missing_one", [], [], []
    exact = sorted(vals_a & vals_b)
    if exact:
        return "exact_same", [f"{label}: {', '.join(exact)}"], [], []

    amb_notes: list[str] = []
    for a in sorted(vals_a):
        for b in sorted(vals_b):
            note = _are_ambiguous_pair(a, b)
            if note:
                amb_notes.append(note)
    if amb_notes:
        return "ambiguous", [], [], amb_notes

    return "different", [], [f"{label}: {', '.join(sorted(vals_a))} vs {', '.join(sorted(vals_b))}"], []


def analyze_property_identity(
    addr_a: StructuredAddress,
    addr_b: StructuredAddress,
) -> PropertyIdentityResult:
    """Symmetrically analyze whether two addresses refer to the same physical property."""
    pa = addr_a.property_identifiers
    pb = addr_b.property_identifiers

    if not pa.has_any() and not pb.has_any():
        return PropertyIdentityResult(status="missing_both", score=50.0)

    if not pa.has_any() or not pb.has_any():
        return PropertyIdentityResult(
            status="missing_one",
            score=40.0,
            ambiguous_notes=["Property identifier missing on one address"],
        )

    matched: list[str] = []
    conflicts: list[str] = []
    ambiguous: list[str] = []
    has_exact = False
    has_diff = False

    # Compare each typed bucket independently (house != plot != flat != building)
    for attr, label in (
        ("house_number", "house_number"),
        ("plot_number", "plot_number"),
        ("flat_number", "flat_number"),
        ("building_number", "building_number"),
    ):
        va = set(getattr(pa, attr))
        vb = set(getattr(pb, attr))
        st, m, c, amb = _compare_bucket(va, vb, label)
        if st == "exact_same":
            has_exact = True
            matched.extend(m)
        elif st == "ambiguous":
            ambiguous.extend(amb)
        elif st == "different":
            has_diff = True
            conflicts.extend(c)

    if has_exact and not has_diff and not ambiguous:
        return PropertyIdentityResult(
            status="exact_same",
            score=100.0,
            matched_identifiers=matched,
        )

    if ambiguous and not has_diff:
        return PropertyIdentityResult(
            status="ambiguous",
            score=65.0,
            matched_identifiers=matched,
            ambiguous_notes=sorted(set(ambiguous)),
        )

    # Check cross-type overlap (e.g. house_number '254' vs plot_number '254')
    # Never blindly treat different identifier types as exact matches — flag ambiguous for review!
    if not has_exact:
        all_a = pa.all_values()
        all_b = pb.all_values()
        if all_a & all_b:
            shared = ", ".join(sorted(all_a & all_b))
            return PropertyIdentityResult(
                status="ambiguous",
                score=72.0,
                matched_identifiers=[f"cross_type_identifier: {shared}"],
                ambiguous_notes=[f"Identifier '{shared}' appears under different types (e.g. house vs plot); verify manually"],
            )
        for a in sorted(all_a):
            for b in sorted(all_b):
                note = _are_ambiguous_pair(a, b)
                if note:
                    ambiguous.append(note)
        if ambiguous:
            return PropertyIdentityResult(
                status="ambiguous",
                score=60.0,
                ambiguous_notes=sorted(set(ambiguous)),
            )

    if has_exact and has_diff:
        # e.g. same building/tower but different flat number!
        return PropertyIdentityResult(
            status="different",
            score=15.0,
            matched_identifiers=matched,
            conflicting_identifiers=conflicts,
        )

    if has_diff:
        return PropertyIdentityResult(
            status="different",
            score=0.0,
            conflicting_identifiers=conflicts,
        )

    # Identifiers exist in non-overlapping types with no match (e.g. flat 302 vs house 12)
    return PropertyIdentityResult(
        status="different",
        score=0.0,
        conflicting_identifiers=[
            f"property_identifier: {', '.join(sorted(pa.all_values()))} vs {', '.join(sorted(pb.all_values()))}"
        ],
    )
