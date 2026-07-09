"""
production_engine/extractors/schema.py
=======================================
Core data contracts for the Contact Enrichment Engine.

These dataclasses flow through the entire pipeline. All modules speak the
same language — no dicts, no magic strings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional


# ---------------------------------------------------------------------------
# Raw Record — what comes OUT of storage before enrichment
# ---------------------------------------------------------------------------

@dataclass
class RawRecord:
    """
    A single record as read from the storage adapter (Excel row, DB row, etc.).
    Contains only the input fields — nothing enriched yet.
    """
    row_id: int                         # 1-based row index in the source file
    entity_name: str                    # Full name / company name to research
    first_name: str = ""
    last_name: str = ""
    npi: str = ""                       # National Provider Identifier (if healthcare)
    specialty: str = ""                 # Entity specialty / type
    existing_city: str = ""            # Pre-existing value (may be partial)
    existing_state: str = ""
    existing_email: str = ""
    existing_phone: str = ""
    existing_website: str = ""


# ---------------------------------------------------------------------------
# Contact Record — what comes OUT of the pipeline after enrichment
# ---------------------------------------------------------------------------

@dataclass
class ContactRecord:
    """
    Enriched contact data for a single entity.
    This is what gets written back to storage.
    """
    row_id: int
    entity_name: str

    # Enriched fields
    email: str = ""
    phone: str = ""
    city: str = ""
    state: str = ""
    website: str = ""

    # Provenance
    source_provider: str = ""          # Which AI provider produced this result
    source_url: str = ""               # The web source the AI cited
    confidence_score: float = 0.0      # 0.0–1.0; based on fields found & validation

    # Metadata
    extracted_at: datetime = field(default_factory=datetime.utcnow)
    from_cache: bool = False
    cached_at: Optional[datetime] = None

    @property
    def has_any_contact(self) -> bool:
        """True if at least one contact field was found."""
        return any([self.email, self.phone, self.city, self.state, self.website])

    @property
    def field_count(self) -> int:
        """Number of non-empty contact fields found."""
        return sum(1 for f in [self.email, self.phone, self.city, self.state, self.website] if f)

    def to_dict(self) -> dict:
        return {
            "row_id": self.row_id,
            "entity_name": self.entity_name,
            "email": self.email,
            "phone": self.phone,
            "city": self.city,
            "state": self.state,
            "website": self.website,
            "source_provider": self.source_provider,
            "source_url": self.source_url,
            "confidence_score": self.confidence_score,
            "extracted_at": self.extracted_at.isoformat(),
            "from_cache": self.from_cache,
        }


# ---------------------------------------------------------------------------
# Job Context — the envelope that flows through pipeline stages
# ---------------------------------------------------------------------------

@dataclass
class JobContext:
    """
    The mutable context object passed through each pipeline stage.

    Stages read from it, enrich it, and pass it on. The final outcome
    and error_chain tell the worker how to handle the result.

    Outcome values:
        pending      → not yet processed
        success      → at least one contact field found and written
        skipped      → no data found (not an error — expected for some records)
        failed       → all retries exhausted; non-permanent error
        dead_letter  → permanent failure; do not retry automatically
        cached       → result served entirely from cache
    """
    row_id: int

    # Populated by each stage
    raw_record: Optional[RawRecord] = None
    website_url: Optional[str] = None          # Discovered or pre-existing website
    scraped_html: Optional[str] = None         # Raw HTML from scraper
    ai_prompt: Optional[str] = None            # Prompt sent to AI
    ai_response: Optional[str] = None          # Raw AI response text
    contact: Optional[ContactRecord] = None    # Validated contact data

    # Stage tracking
    current_stage: str = "init"
    stages_completed: List[str] = field(default_factory=list)

    # Error chain — each stage appends its error here; never overwrites
    error_chain: List[str] = field(default_factory=list)

    # Final outcome
    outcome: str = "pending"

    # Flags
    from_cache: bool = False
    dry_run: bool = False

    def mark_stage_complete(self, stage_name: str) -> None:
        self.stages_completed.append(stage_name)
        self.current_stage = stage_name

    def add_error(self, stage_name: str, error: str) -> None:
        self.error_chain.append(f"[{stage_name}] {error}")

    def set_outcome(self, outcome: str) -> None:
        assert outcome in ("pending", "success", "skipped", "failed", "dead_letter", "cached"), \
            f"Unknown outcome: {outcome}"
        self.outcome = outcome

    @property
    def is_terminal(self) -> bool:
        """True if this context should not proceed to further stages."""
        return self.outcome in ("dead_letter",)
