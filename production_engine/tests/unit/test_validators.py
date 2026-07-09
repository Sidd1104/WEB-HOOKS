"""
tests/unit/test_validators.py
==============================
Unit tests for all validators.
"""

import pytest
from production_engine.validators.email_validator import validate_email
from production_engine.validators.phone_validator import validate_phone
from production_engine.validators.url_validator import validate_url


# --- Email tests ---

class TestEmailValidator:
    def test_valid_email(self):
        assert validate_email("john@sequoiacap.com") == "john@sequoiacap.com"

    def test_normalises_to_lowercase(self):
        assert validate_email("John.Doe@EXAMPLE.ORG") == "john.doe@example.org"

    def test_strips_whitespace(self):
        assert validate_email("  test@test.com  ") == "test@test.com"

    def test_rejects_no_at(self):
        assert validate_email("notanemail") == ""

    def test_rejects_placeholder_phrases(self):
        for phrase in ["not available", "N/A", "unknown", "None"]:
            assert validate_email(phrase) == ""

    def test_rejects_example_domain(self):
        assert validate_email("test@example.com") == ""

    def test_rejects_empty(self):
        assert validate_email("") == ""
        assert validate_email(None) == ""

    def test_valid_subdomain_email(self):
        assert validate_email("partner@vc.sequoiacap.com") == "partner@vc.sequoiacap.com"


# --- Phone tests ---

class TestPhoneValidator:
    def test_us_10_digit(self):
        result = validate_phone("4155550100")
        assert "+14155550100" == result or result.startswith("+1")

    def test_formatted_us_number(self):
        result = validate_phone("(415) 555-0100")
        assert result != ""

    def test_rejects_too_short(self):
        assert validate_phone("12345") == ""

    def test_rejects_placeholder(self):
        assert validate_phone("not available") == ""
        assert validate_phone("000-000-0000") == ""

    def test_rejects_empty(self):
        assert validate_phone("") == ""
        assert validate_phone(None) == ""

    def test_international_number(self):
        result = validate_phone("+44 20 7946 0958")
        assert result != ""


# --- URL tests ---

class TestUrlValidator:
    def test_valid_https_url(self):
        assert validate_url("https://www.sequoiacap.com") == "https://www.sequoiacap.com"

    def test_adds_https_prefix(self):
        assert validate_url("sequoiacap.com").startswith("https://")

    def test_rejects_example_com(self):
        assert validate_url("https://example.com") == ""
        assert validate_url("example.com") == ""

    def test_rejects_placeholder_phrases(self):
        assert validate_url("not available") == ""
        assert validate_url("N/A") == ""

    def test_rejects_empty(self):
        assert validate_url("") == ""
        assert validate_url(None) == ""

    def test_accepts_path(self):
        url = validate_url("https://www.tigerglobal.com/about")
        assert url == "https://www.tigerglobal.com/about"
