"""Stage 7: Export — write ContactRecord to storage and cache."""
from __future__ import annotations
import hashlib
import json
import logging
from ..pipeline.base import PipelineStage
from ..extractors.schema import JobContext
from ..storage.base import StorageAdapter
from ..cache.base import CacheBackend
from ..extractors.dedup import DuplicateDetector
from ..config.settings import settings

logger = logging.getLogger(__name__)


class ExportStage(PipelineStage):
    name = "export"

    def __init__(self, storage: StorageAdapter, cache: CacheBackend, detector: DuplicateDetector) -> None:
        self._storage = storage
        self._cache = cache
        self._detector = detector

    async def process(self, context: JobContext) -> JobContext:
        # Skip export in dry-run mode
        if context.dry_run:
            context.mark_stage_complete(self.name)
            return context

        contact = context.contact
        if contact and contact.has_any_contact:
            # Write to storage (buffered — flushes every BATCH_SIZE rows)
            await self._storage.write_contact(context.row_id, contact)
            await self._storage.mark_processed(context.row_id, "Processed")

            # Cache the result for future deduplication
            ttl = settings.CACHE_AI_TTL_HOURS * 3600
            key = "contact:" + hashlib.sha256(
                contact.entity_name.lower().encode()
            ).hexdigest()
            await self._cache.set(key, contact.to_dict(), ttl_seconds=ttl)

            # Register in duplicate detector
            try:
                self._detector.register_company(contact.entity_name, context.row_id, contact.to_dict())
            except Exception as e:
                logger.error(f"Failed to register company duplicate: {e}")

            if context.outcome == "pending":
                context.set_outcome("success")
        else:
            if context.outcome == "dead_letter":
                await self._storage.mark_processed(context.row_id, "DeadLetter")
            elif context.outcome == "failed":
                await self._storage.mark_processed(context.row_id, "Failed")
            else:
                await self._storage.mark_processed(context.row_id, "Processed")
                if context.outcome == "pending":
                    context.set_outcome("skipped")

        context.mark_stage_complete(self.name)
        return context
