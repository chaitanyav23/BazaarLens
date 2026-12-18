# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Deterministic Decimal monetary unit conversion for Indian disclosures (BL-02).

Preserves verbatim raw text and raw unit while converting deterministically to
canonical INR and INR Crores display values using Python decimal.Decimal.
IEEE-754 float inputs are explicitly rejected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum


class RawMonetaryUnit(StrEnum):
    CRORES = "CRORES"
    LAKHS = "LAKHS"
    MILLIONS = "MILLIONS"
    BILLIONS = "BILLIONS"
    THOUSANDS = "THOUSANDS"
    ABSOLUTE = "ABSOLUTE"


UNIT_SCALE_MULTIPLIERS: dict[RawMonetaryUnit, Decimal] = {
    RawMonetaryUnit.ABSOLUTE: Decimal("1"),
    RawMonetaryUnit.THOUSANDS: Decimal("1000"),
    RawMonetaryUnit.LAKHS: Decimal("100000"),
    RawMonetaryUnit.MILLIONS: Decimal("1000000"),
    RawMonetaryUnit.CRORES: Decimal("10000000"),
    RawMonetaryUnit.BILLIONS: Decimal("1000000000"),
}

CRORE_DIVISOR = Decimal("10000000")

_NUMBER_CLEAN_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")


class UnitConversionError(ValueError):
    """Raised when a raw financial value or unit cannot be deterministically parsed."""


@dataclass(frozen=True)
class NormalisedMonetaryValue:
    raw_value_text: str
    raw_unit: RawMonetaryUnit
    currency: str
    scale_multiplier: str
    canonical_value_inr: str
    display_value_crores: str


def _format_exact_decimal(value: Decimal) -> str:
    """Format a Decimal as an exact fixed-point string without scientific notation."""
    if not value.is_finite():
        raise UnitConversionError(f"Non-finite Decimal value rejected: {value!r}")
    normalised = Decimal(0) if value == 0 else value.normalize()
    text = format(normalised, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def parse_raw_decimal(raw_value_text: str) -> Decimal:
    """Parse an Indian/standard formatted numeric string (including '(142.50)' negatives)."""
    if isinstance(raw_value_text, float) or not isinstance(raw_value_text, str):
        raise UnitConversionError("raw_value_text must be a string (float inputs are prohibited).")

    stripped = raw_value_text.strip()
    if not stripped:
        raise UnitConversionError("raw_value_text cannot be empty.")

    is_negative_paren = stripped.startswith("(") and stripped.endswith(")")
    token = stripped[1:-1].strip() if is_negative_paren else stripped
    if is_negative_paren and (token.startswith("-") or token.startswith("+")):
        raise UnitConversionError(f"Ambiguous signed parenthetical number: {raw_value_text!r}")

    # Remove Indian/Western grouping commas only after validating comma characters
    token_no_commas = token.replace(",", "")
    if not _NUMBER_CLEAN_RE.match(token_no_commas):
        raise UnitConversionError(f"Invalid numeric token: {raw_value_text!r}")

    try:
        parsed = Decimal(token_no_commas)
    except InvalidOperation as exc:
        raise UnitConversionError(f"Decimal parse failure for {raw_value_text!r}") from exc

    return -parsed if is_negative_paren else parsed


def parse_unit_header(header_text: str) -> RawMonetaryUnit:
    """Resolve raw monetary unit from Indian PDF table/slide unit banners.

    Handles real-world rupee font-glyph variations observed in BL-01
    ('₹ Crore', '` Crore', 'I Crore', 'in ₹ bn', '₹ in Lakhs', 'INR Millions').
    """
    if not isinstance(header_text, str) or not header_text.strip():
        raise UnitConversionError("Unit header text cannot be empty.")

    lowered = header_text.lower()
    matched: list[RawMonetaryUnit] = []
    if re.search(r"\b(?:crores?|crs?\.?)\b", lowered):
        matched.append(RawMonetaryUnit.CRORES)
    if re.search(r"\b(?:lakhs?|lacs?)\b", lowered):
        matched.append(RawMonetaryUnit.LAKHS)
    if re.search(r"\bthousands?\b", lowered):
        matched.append(RawMonetaryUnit.THOUSANDS)
    if re.search(r"\b(?:billions?|bn\.?)\b", lowered):
        matched.append(RawMonetaryUnit.BILLIONS)
    if re.search(r"\b(?:millions?|mn\.?)\b", lowered):
        matched.append(RawMonetaryUnit.MILLIONS)

    if len(matched) > 1:
        raise UnitConversionError(f"Ambiguous multiple monetary units in header: {header_text!r}")
    if len(matched) == 1:
        return matched[0]
    raise UnitConversionError(f"Unrecognised monetary unit header: {header_text!r}")


def normalise_monetary_value(
    raw_value_text: str,
    raw_unit: RawMonetaryUnit | str,
    currency: str = "INR",
) -> NormalisedMonetaryValue:
    """Convert raw financial string + unit deterministically to canonical INR and INR Crores.

    Preserves the unmodified `raw_value_text` and `raw_unit`.
    """
    if not isinstance(currency, str) or len(currency.strip()) != 3:
        raise UnitConversionError(f"Currency must be a 3-letter ISO code, got {currency!r}")
    norm_currency = currency.strip().upper()
    if norm_currency != "INR":
        raise UnitConversionError(
            f"canonical_value_inr conversion requires INR currency; received {norm_currency!r}"
        )

    try:
        unit_enum = RawMonetaryUnit(raw_unit)
    except ValueError as exc:
        raise UnitConversionError(f"Unsupported raw monetary unit: {raw_unit!r}") from exc

    parsed_number = parse_raw_decimal(raw_value_text)
    multiplier = UNIT_SCALE_MULTIPLIERS[unit_enum]
    canonical_inr = parsed_number * multiplier
    display_crores = canonical_inr / CRORE_DIVISOR

    return NormalisedMonetaryValue(
        raw_value_text=raw_value_text,
        raw_unit=unit_enum,
        currency=norm_currency,
        scale_multiplier=_format_exact_decimal(multiplier),
        canonical_value_inr=_format_exact_decimal(canonical_inr),
        display_value_crores=_format_exact_decimal(display_crores),
    )
