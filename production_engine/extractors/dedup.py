"""
production_engine/extractors/dedup.py
======================================
Deduplication and name normalisation service.

Normalises entity names to identify duplicates before search/AI execution.
Matches e.g. "Coinbase Inc", "Coinbase Ventures" and "Coinbase" using
configurable, conservative string normalization.
"""

from __future__ import annotations

import re
import sqlite3
import logging
from pathlib import Path
from typing import Dict, Optional, Tuple
from ..config.settings import settings

logger = logging.getLogger(__name__)

# Common corporate designators to strip from names
CORPORATE_SUFFIXES = re.compile(
    r"\b(inc|llc|corp|co|ltd|ventures|capital|partners|management|mgmt|holdings|advisors|funds|group|associates|lp|gmbh|sa|pty)\b",
    re.IGNORECASE
)


class DuplicateDetector:
    """
    Normalises company names and keeps track of processed entries to avoid
    redundant search/AI queries.
    """

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self._db_path = db_path or settings.cache_abs_dir / "dedup.db"
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS company_mappings (
                    normalized_name TEXT PRIMARY KEY,
                    original_name   TEXT NOT NULL,
                    row_id          INTEGER NOT NULL,
                    email           TEXT,
                    phone           TEXT,
                    city            TEXT,
                    state           TEXT,
                    website         TEXT
                )
            """)
            conn.commit()

    @staticmethod
    def normalise(name: str) -> str:
        """
        Normalise a company name conservatively.
        "Coinbase Inc" -> "coinbase"
        "Sequoia Capital Partners" -> "sequoia"
        """
        if not name:
            return ""

        # Convert to lowercase and strip non-alphanumeric chars (excluding spaces)
        cleaned = name.lower().strip()
        cleaned = re.sub(r"[^\w\s]", " ", cleaned)

        # Strip corporate suffixes
        cleaned = CORPORATE_SUFFIXES.sub("", cleaned)

        # Collapse multiple spaces
        cleaned = " ".join(cleaned.split())
        return cleaned

    def check_duplicate(self, original_name: str) -> Optional[Tuple[int, dict]]:
        """
        Check if the company name has already been processed under a normalized key.
        Returns:
            Tuple of (source_row_id, contact_dict) or None.
        """
        norm_name = self.normalise(original_name)
        if not norm_name:
            return None

        try:
            with sqlite3.connect(str(self._db_path)) as conn:
                row = conn.execute(
                    """SELECT row_id, email, phone, city, state, website
                       FROM company_mappings WHERE normalized_name = ?""",
                    (norm_name,)
                ).fetchone()
                if row:
                    row_id, email, phone, city, state, website = row
                    logger.info(f"Duplicate detected: '{original_name}' maps to '{norm_name}' (Row {row_id})")
                    return row_id, {
                        "email": email or "",
                        "phone": phone or "",
                        "city": city or "",
                        "state": state or "",
                        "website": website or ""
                    }
        except Exception as e:
            logger.error(f"Duplicate checking error: {e}")

        return None

    def register_company(self, original_name: str, row_id: int, details: dict) -> None:
        """Register a processed company details to avoid future duplicates."""
        norm_name = self.normalise(original_name)
        if not norm_name:
            return

        try:
            with sqlite3.connect(str(self._db_path)) as conn:
                conn.execute(
                    """INSERT OR REPLACE INTO company_mappings
                       (normalized_name, original_name, row_id, email, phone, city, state, website)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        norm_name,
                        original_name,
                        row_id,
                        details.get("email", ""),
                        details.get("phone", ""),
                        details.get("city", ""),
                        details.get("state", ""),
                        details.get("website", "")
                    )
                )
                conn.commit()
        except Exception as e:
            logger.error(f"Duplicate registration error: {e}")
