"""
production_engine/validators/phone_validator.py
================================================
Phone number validation and normalisation.

Uses the `phonenumbers` library (Google's libphonenumber port) for correct
international parsing. Falls back to a digit-count heuristic if the library
is unavailable.

Output format: E.164 international (+12125551234) for storage consistency.
Display format (e.g. (212) 555-1234) is handled at the Excel export layer.
"""

from __future__ import annotations

import re
from typing import Optional

# Known placeholder phrases
_INVALID_PHRASES = frozenset({
    "not available", "not found", "unknown", "none", "n/a",
    "null", "undefined", "na", "no phone", "nophone",
    "000-000-0000", "1234567890",
})


def _strip_to_digits(raw: str) -> str:
    """Remove all non-digit characters."""
    return re.sub(r"\D", "", raw)


def validate_phone(raw: Optional[str], *, default_region: str = "US") -> str:
    """
    Validates and normalises a phone number.

    Args:
        raw:            Raw phone string from AI or existing data.
        default_region: ISO 3166-1 alpha-2 country code for ambiguous numbers.

    Returns:
        E.164 formatted phone number (e.g. '+12125551234') if valid, else ''.
    """
    if not raw:
        return ""

    cleaned = raw.strip()

    # Reject known placeholders
    if cleaned.lower() in _INVALID_PHRASES:
        return ""

    # Try phonenumbers library first (most accurate)
    try:
        import phonenumbers
        # phonenumbers can parse a wide variety of formats
        parsed = phonenumbers.parse(cleaned, default_region)
        if phonenumbers.is_valid_number(parsed):
            return phonenumbers.format_number(
                parsed, phonenumbers.PhoneNumberFormat.E164
            )
        return ""
    except ImportError:
        pass  # Fall through to digit heuristic
    except Exception:
        pass  # Invalid number — fall through

    # Fallback: digit-count heuristic
    digits = _strip_to_digits(cleaned)

    # Valid lengths: 10 (US local), 11 (US with country code), up to 15 (intl)
    if 10 <= len(digits) <= 15:
        if len(digits) == 10:
            return f"+1{digits}"
        if len(digits) == 11 and digits.startswith("1"):
            return f"+{digits}"
        return f"+{digits}"

    return ""


def format_phone_display(e164: str) -> str:
    """
    Converts E.164 to a human-readable display format.
    '+12125551234' → '(212) 555-1234'  (US)
    Other international numbers returned as-is.
    """
    if not e164:
        return ""
    try:
        import phonenumbers
        parsed = phonenumbers.parse(e164, None)
        return phonenumbers.format_number(
            parsed, phonenumbers.PhoneNumberFormat.NATIONAL
        )
    except Exception:
        return e164


def is_valid_phone(raw: Optional[str]) -> bool:
    """Convenience boolean wrapper."""
    return bool(validate_phone(raw))
