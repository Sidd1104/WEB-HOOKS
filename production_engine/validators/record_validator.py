"""
production_engine/validators/record_validator.py
================================================
Validates and scores a full ContactRecord after extraction.

Computes a confidence_score (0.0–1.0) based on how many fields were found
and their individual validity. This score is written to the output and can
be used to filter low-quality results in post-processing.
"""

from __future__ import annotations

from .email_validator import validate_email
from .phone_validator import validate_phone
from .url_validator import validate_url
from ..extractors.schema import ContactRecord


def validate_and_score(contact: ContactRecord) -> ContactRecord:
    """
    Re-validates all fields on a ContactRecord and computes confidence_score.

    Mutates the contact in-place (replaces invalid fields with empty string)
    and sets confidence_score.

    Returns:
        The same ContactRecord instance, now with validated fields and score.
    """
    # Re-validate each field
    contact.email = validate_email(contact.email)
    contact.phone = validate_phone(contact.phone)
    contact.website = validate_url(contact.website)
    contact.city = _clean_text_field(contact.city, max_len=100)
    contact.state = _clean_text_field(contact.state, max_len=50)

    # Score: each valid field contributes equally
    # Weights: email=30%, phone=25%, website=25%, city=10%, state=10%
    weights = {
        "email":   0.30,
        "phone":   0.25,
        "website": 0.25,
        "city":    0.10,
        "state":   0.10,
    }

    score = 0.0
    if contact.email:
        score += weights["email"]
    if contact.phone:
        score += weights["phone"]
    if contact.website:
        score += weights["website"]
    if contact.city:
        score += weights["city"]
    if contact.state:
        score += weights["state"]

    contact.confidence_score = round(score, 2)
    return contact


def _clean_text_field(value: str, max_len: int = 255) -> str:
    """
    Cleans a free-text field (city, state, etc.).
    - Strips whitespace
    - Rejects known placeholder phrases
    - Truncates to max_len
    """
    if not value:
        return ""

    cleaned = value.strip()

    _INVALID = {"not available", "not found", "unknown", "none", "n/a",
                "null", "undefined", "na", ""}
    if cleaned.lower() in _INVALID:
        return ""

    # Remove obvious garbage: strings that are just punctuation or numbers
    if all(not c.isalpha() for c in cleaned):
        return ""

    return cleaned[:max_len]
