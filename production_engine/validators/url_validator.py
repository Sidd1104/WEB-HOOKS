"""
production_engine/validators/url_validator.py
=============================================
URL validation and normalisation.

Lightweight: no network calls by default. Validates structure only.
Optional reachability check available for post-processing use.
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urlparse

_INVALID_PHRASES = frozenset({
    "not available", "not found", "unknown", "none", "n/a", "null",
    "undefined", "na", "no website", "example.com", "www.example.com",
    "https://example.com", "http://example.com",
})

# Regex for structural URL validation
_URL_REGEX = re.compile(
    r"^https?://"                           # protocol
    r"(?:[a-zA-Z0-9\-]+\.)+"               # subdomain(s) + domain
    r"[a-zA-Z]{2,}"                         # TLD
    r"(?::\d+)?"                            # optional port
    r"(?:/[^\s]*)?"                         # optional path
    r"$"
)


def validate_url(raw: Optional[str], *, check_reachable: bool = False) -> str:
    """
    Validates and normalises a URL.

    Args:
        raw:             Raw URL string from AI or existing data.
        check_reachable: If True, attempts an HTTP HEAD request to verify
                         the URL is live. Adds network latency.

    Returns:
        Normalised URL with https:// if valid, else empty string.
    """
    if not raw:
        return ""

    cleaned = raw.strip()

    if cleaned.lower() in _INVALID_PHRASES:
        return ""

    # Prepend protocol if missing
    if not cleaned.startswith(("http://", "https://")):
        cleaned = "https://" + cleaned

    # Structural validation
    if not _URL_REGEX.match(cleaned):
        return ""

    # Ensure the domain has at least one dot (catches 'https://localhost' etc.)
    parsed = urlparse(cleaned)
    if "." not in parsed.netloc:
        return ""

    # Reachability check (optional — only for post-processing)
    if check_reachable:
        try:
            import httpx
            with httpx.Client(timeout=5.0, follow_redirects=True) as client:
                resp = client.head(cleaned)
                if resp.status_code >= 400:
                    return ""
        except Exception:
            return ""

    return cleaned


def extract_domain(url: str) -> str:
    """
    Extracts the root domain from a URL.
    'https://www.sequoiacap.com/companies' → 'sequoiacap.com'
    """
    if not url:
        return ""
    try:
        parsed = urlparse(url if "://" in url else f"https://{url}")
        netloc = parsed.netloc.lower()
        # Strip 'www.'
        if netloc.startswith("www."):
            netloc = netloc[4:]
        return netloc
    except Exception:
        return ""


def is_valid_url(raw: Optional[str]) -> bool:
    """Convenience boolean wrapper."""
    return bool(validate_url(raw))
