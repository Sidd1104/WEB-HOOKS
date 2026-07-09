"""
production_engine/pipeline/stage_01b_dedup.py
==============================================
Stage 1b: Deduplication — normalises entity name and resolves duplicates.
"""

from __future__ import annotations

import logging
from ..pipeline.base import PipelineStage
from ..extractors.schema import ContactRecord, JobContext
from ..extractors.dedup import DuplicateDetector
from ..monitoring.metrics import metrics

logger = logging.getLogger(__name__)


class DedupStage(PipelineStage):
    name = "dedup"

    def __init__(self, detector: DuplicateDetector) -> None:
        self._detector = detector

    async def process(self, context: JobContext) -> JobContext:
        if not context.raw_record:
            return context

        rec = context.raw_record
        duplicate = self._detector.check_duplicate(rec.entity_name)
        if duplicate:
            source_row_id, details = duplicate
            context.contact = ContactRecord(
                row_id=context.row_id,
                entity_name=rec.entity_name,
                email=details.get("email", ""),
                phone=details.get("phone", ""),
                city=details.get("city", ""),
                state=details.get("state", ""),
                website=details.get("website", ""),
                source_provider="duplicate_detector",
                from_cache=True,
            )
            context.set_outcome("cached")  # Short-circuits directly to export
            context.from_cache = True
            await metrics.increment("duplicates_removed")
            await metrics.increment("company_cache_hits")
            logger.info(f"✓ Duplicate resolved: '{rec.entity_name}' matched Row {source_row_id}")
        else:
            context.mark_stage_complete(self.name)

        return context
