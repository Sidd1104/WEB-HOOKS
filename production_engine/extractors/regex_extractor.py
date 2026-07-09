"""
production_engine/extractors/regex_extractor.py
================================================
Regex-based fallback extractor for when JSON parsing fails.

This is the last resort: if the AI returned prose instead of JSON,
these patterns attempt to extract structured data from free text.

Patterns are ordered from most-specific to least-specific.
"""

from __future__ import annotations

import re
from typing import Optional

from ..extractors.schema import ContactRecord
from ..validators.email_validator import validate_email
from ..validators.phone_validator import validate_phone
from ..validators.url_validator import validate_url
from ..validators.record_validator import _clean_text_field


# --- Pattern definitions ---

_EMAIL_PATTERN = re.compile(
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}",
)

_PHONE_PATTERNS = [
    re.compile(r"Phone\s*[:\-]?\s*([+]?[\d\s\-\(\)\.]{10,20})", re.IGNORECASE),
    re.compile(r"Tel\s*[:\-]?\s*([+]?[\d\s\-\(\)\.]{10,20})", re.IGNORECASE),
    re.compile(r"Contact\s*[:\-]?\s*([+]?[\d\s\-\(\)\.]{10,20})", re.IGNORECASE),
    re.compile(r"([+]?1?\s*\(?\d{3}\)?[\s\-\.]\d{3}[\s\-\.]\d{4})"),  # US format
]

_WEBSITE_PATTERNS = [
    re.compile(r"Website\s*[:\-]?\s*(https?://[^\s<>\"]+)", re.IGNORECASE),
    re.compile(r"Source\s*[:\-]?\s*(https?://[^\s<>\"]+)", re.IGNORECASE),
    re.compile(r"URL\s*[:\-]?\s*(https?://[^\s<>\"]+)", re.IGNORECASE),
    re.compile(r"(https?://(?:www\.)?[a-zA-Z0-9\-]+\.[a-zA-Z]{2,}[^\s]*)"),
    re.compile(r"(www\.[a-zA-Z0-9\-]+\.[a-zA-Z]{2,}[^\s]*)"),
]

_CITY_PATTERNS = [
    re.compile(r"City\s*[:\-]?\s*([A-Za-z\s]+?)(?:\n|,|$)", re.IGNORECASE),
    re.compile(r"Location\s*[:\-]?\s*([A-Za-z\s]+?)(?:\n|,|$)", re.IGNORECASE),
]

_STATE_PATTERNS = [
    re.compile(r"State\s*[:\-]?\s*([A-Za-z\s]+?)(?:\n|,|\.|\||$)", re.IGNORECASE),
    # Match US state abbreviation after a comma: "San Francisco, CA"
    re.compile(r",\s*([A-Z]{2})\b"),
]


def _first_match(patterns: list, text: str) -> str:
    for pattern in patterns:
        m = pattern.search(text)
        if m:
            return m.group(1).strip()
    return ""


def extract_contact_from_text(
    response_text: str,
    row_id: int,
    entity_name: str,
    source_provider: str = "",
) -> Optional[ContactRecord]:
    """
    Attempts to extract contact data from unstructured text using regex.

    Args:
        response_text:   Raw AI response text (non-JSON).
        row_id:          Source record row ID.
        entity_name:     Entity name for the ContactRecord.
        source_provider: Provider name for provenance.

    Returns:
        ContactRecord if at least one field was extracted, else None.
    """
    if not response_text:
        return None

    # Email
    email_match = _EMAIL_PATTERN.search(response_text)
    email = validate_email(email_match.group(0)) if email_match else ""

    # Phone
    raw_phone = _first_match(_PHONE_PATTERNS, response_text)
    phone = validate_phone(raw_phone)

    # Website
    raw_website = _first_match(_WEBSITE_PATTERNS, response_text)
    website = validate_url(raw_website)

    # City
    raw_city = _first_match(_CITY_PATTERNS, response_text)
    city = _clean_text_field(raw_city)

    # State
    raw_state = _first_match(_STATE_PATTERNS, response_text)
    state = _clean_text_field(raw_state)

    # Only return a record if at least one field was found
    if not any([email, phone, website, city, state]):
        return None

    return ContactRecord(
        row_id=row_id,
        entity_name=entity_name,
        email=email,
        phone=phone,
        city=city,
        state=state,
        website=website,
        source_provider=source_provider,
        source_url=website,
    )
