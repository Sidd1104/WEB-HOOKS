"""
tests/unit/test_extractors.py
===============================
Unit tests for JSON and regex extractors.
"""

import pytest
from production_engine.extractors.json_extractor import extract_contact_from_json
from production_engine.extractors.regex_extractor import extract_contact_from_text


SAMPLE_JSON_RESPONSE = '''
Here is the contact information I found:

{"city": "San Francisco", "state": "CA", "email": "john@sequoiacap.com", "phone": "(415) 555-0100", "source_website": "https://www.sequoiacap.com"}
'''

MULTI_JSON_RESPONSE = '''
Example format: {"city": "", "state": "", "email": "", "phone": "", "source_website": ""}

Actual result: {"city": "New York", "state": "NY", "email": "info@tigerglobal.com", "phone": "(212) 555-0200", "source_website": "https://www.tigerglobal.com"}
'''

PROSE_RESPONSE = '''
I found the following information for John Smith:
City: San Francisco
State: CA
Email: john.smith@vcfirm.com
Phone: (415) 555-9876
Website: https://www.vcfirm.com/team
'''

EMPTY_RESPONSE = ""
NO_CONTACT_JSON = '{"name": "test", "description": "something"}'


class TestJsonExtractor:
    def test_extracts_from_simple_response(self):
        contact = extract_contact_from_json(SAMPLE_JSON_RESPONSE, 1, "John Doe")
        assert contact is not None
        assert contact.city == "San Francisco"
        assert contact.state == "CA"
        assert contact.email == "john@sequoiacap.com"

    def test_picks_best_json_from_multi_block(self):
        """Should pick the block with real data, not the empty example block."""
        contact = extract_contact_from_json(MULTI_JSON_RESPONSE, 2, "Tiger Global")
        assert contact is not None
        assert contact.city == "New York"
        assert contact.email == "info@tigerglobal.com"

    def test_returns_none_for_empty_response(self):
        assert extract_contact_from_json(EMPTY_RESPONSE, 3, "Test") is None

    def test_returns_none_for_unrelated_json(self):
        result = extract_contact_from_json(NO_CONTACT_JSON, 4, "Test")
        assert result is None  # 0 schema keys matched


class TestRegexExtractor:
    def test_extracts_from_prose(self):
        contact = extract_contact_from_text(PROSE_RESPONSE, 1, "John Smith")
        assert contact is not None
        assert contact.email == "john.smith@vcfirm.com"
        assert contact.city == "San Francisco"

    def test_returns_none_for_empty(self):
        assert extract_contact_from_text("", 1, "Test") is None

    def test_returns_none_when_no_fields_found(self):
        result = extract_contact_from_text("Nothing useful here.", 1, "Test")
        assert result is None
