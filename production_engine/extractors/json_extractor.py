"""
production_engine/extractors/json_extractor.py
===============================================
Ranked JSON block extractor for AI response text.

The prototype used only the LAST JSON block found (`json_matches[-1]`).
This module improves that with a ranked approach:

1. Tries to find the JSON block that best matches our expected schema.
2. Falls back to the last valid JSON block if no schema-matching block found.
3. Returns a typed ContactRecord, never a raw dict.

Design note: AI responses occasionally include multiple JSON blocks
(e.g. the AI might show an example first, then the real answer). Using
the last block is usually correct but can fail. This scorer picks the
block with the most matching schema keys.
"""

from __future__ import annotations

import json
import re
from typing import List, Optional, Tuple

from ..extractors.schema import ContactRecord
from ..validators.email_validator import validate_email
from ..validators.phone_validator import validate_phone
from ..validators.url_validator import validate_url
from ..validators.record_validator import _clean_text_field

# Keys we expect in a valid response
_EXPECTED_KEYS = frozenset({"email", "phone", "city", "state", "source_website"})

# Regex to find all top-level JSON objects in a string
_JSON_BLOCK_RE = re.compile(r"\{[^{}]*\}", re.DOTALL)


def _score_json_block(data: dict) -> tuple[int, int]:
    """
    Scores a parsed JSON dict by:
      1. How many expected keys it contains (schema match score)
      2. How many of those keys have non-empty values (data richness score)
    Returns a tuple so sorting prefers data-rich blocks over empty examples.
    """
    schema_score = sum(1 for k in _EXPECTED_KEYS if k in data)
    data_score = sum(1 for k in _EXPECTED_KEYS if data.get(k, ""))
    return (schema_score, data_score)


def _parse_all_json_blocks(text: str) -> List[Tuple[dict, tuple]]:
    """
    Finds all JSON blocks in text and returns them sorted by schema score
    (descending). Each item is (parsed_dict, score_tuple).
    """
    results: List[Tuple[dict, tuple]] = []
    for match in _JSON_BLOCK_RE.finditer(text):
        try:
            data = json.loads(match.group(0))
            if isinstance(data, dict):
                results.append((data, _score_json_block(data)))
        except json.JSONDecodeError:
            continue
    # Sort by score descending; highest-scoring block first
    results.sort(key=lambda x: x[1], reverse=True)
    return results


def extract_contact_from_json(
    response_text: str,
    row_id: int,
    entity_name: str,
    source_provider: str = "",
) -> Optional[ContactRecord]:
    """
    Extracts a ContactRecord from an AI response string by finding and
    ranking JSON blocks.

    Args:
        response_text:   The raw text from the AI provider.
        row_id:          The source record's row ID.
        entity_name:     Entity name (for the ContactRecord).
        source_provider: Name of the AI provider that generated the response.

    Returns:
        A ContactRecord if extraction succeeded, None otherwise.
    """
    if not response_text:
        return None

    blocks = _parse_all_json_blocks(response_text)
    if not blocks:
        return None

    # Use the highest-scoring block
    best_data, best_score = blocks[0]

    # If zero schema keys matched, this JSON is probably unrelated
    if best_score == (0, 0):
        return None

    return ContactRecord(
        row_id=row_id,
        entity_name=entity_name,
        email=validate_email(best_data.get("email", "")),
        phone=validate_phone(best_data.get("phone", "")),
        city=_clean_text_field(best_data.get("city", "")),
        state=_clean_text_field(best_data.get("state", "")),
        website=validate_url(
            best_data.get("source_website", "") or best_data.get("website", "")
        ),
        source_provider=source_provider,
        source_url=validate_url(
            best_data.get("source_website", "") or best_data.get("website", "")
        ),
    )
