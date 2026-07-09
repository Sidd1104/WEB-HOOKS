"""
tests/unit/test_dedup.py
=========================
Unit tests for duplicate detection and normalization logic.
"""

from pathlib import Path
import pytest
from production_engine.extractors.dedup import DuplicateDetector


class TestDuplicateDetector:
    def test_normalization(self):
        assert DuplicateDetector.normalise("Coinbase Inc") == "coinbase"
        assert DuplicateDetector.normalise("Coinbase Ventures") == "coinbase"
        assert DuplicateDetector.normalise("Sequoia Capital Partners") == "sequoia"
        assert DuplicateDetector.normalise("Tiger Global Mgmt LLC") == "tiger global"
        assert DuplicateDetector.normalise("Andreesen Horowitz Group") == "andreesen horowitz"

    def test_dedup_checking(self, tmp_path):
        db_file = tmp_path / "test_dedup.db"
        detector = DuplicateDetector(db_path=db_file)

        # Check empty
        assert detector.check_duplicate("Coinbase Inc") is None

        # Register
        details = {
            "email": "contact@coinbase.com",
            "phone": "1234567890",
            "city": "San Francisco",
            "state": "CA",
            "website": "coinbase.com"
        }
        detector.register_company("Coinbase Inc", 15, details)

        # Check duplicate trigger
        dup = detector.check_duplicate("Coinbase Ventures")
        assert dup is not None
        source_row_id, mapped_details = dup
        assert source_row_id == 15
        assert mapped_details["email"] == "contact@coinbase.com"
        assert mapped_details["city"] == "San Francisco"
