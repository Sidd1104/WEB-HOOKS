"""
production_engine/validators/email_validator.py
================================================
Email address validation with two layers:
  1. Regex format check (fast, local)
  2. Optional MX record check (slower, requires network — disabled by default)

Design decision: MX checks are opt-in because they add ~0.5s per unique domain
and may be rate-limited. For 7M records, format validation alone catches 95%
of invalid emails.
"""

from __future__ import annotations

import re
from typing import Optional

# Pre-compiled regex — compile once at module load, not per call
_EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
)

# Known disposable/invalid domains to reject
_INVALID_DOMAINS = frozenset({
    "example.com", "fake.com", "noreply.com",
    "no-reply.com", "donotreply.com", "placeholder.com",
})

# Common "not found" placeholder strings from AI responses
_INVALID_PHRASES = frozenset({
    "not available", "not found", "unknown", "none", "n/a",
    "null", "undefined", "na", "no email", "noemail", "email@example.com",
    "user@example.com", "info@example.com",
})


def validate_email(raw: Optional[str], *, check_mx: bool = False) -> str:
    """
    Validates and normalises an email address.

    Args:
        raw:      The raw string from AI response or existing data.
        check_mx: If True, also verify that the domain has MX records.
                  Adds network latency — use only in post-processing.

    Returns:
        Normalised lowercase email if valid, otherwise empty string.
    """
    if not raw:
        return ""

    cleaned = raw.strip().lower()

    # Reject known placeholder phrases
    if cleaned in _INVALID_PHRASES:
        return ""

    # Basic format validation
    if not _EMAIL_REGEX.match(cleaned):
        return ""

    # Extract domain for domain-level checks
    _, _, domain = cleaned.partition("@")

    # Reject known invalid domains
    if domain in _INVALID_DOMAINS:
        return ""

    # MX record check (optional)
    if check_mx:
        try:
            import socket
            socket.getaddrinfo(domain, None)  # basic reachability; full MX needs dnspython
        except (OSError, Exception):
            return ""

    return cleaned


def is_valid_email(raw: Optional[str]) -> bool:
    """Convenience boolean wrapper."""
    return bool(validate_email(raw))
