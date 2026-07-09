"""Stage 2: Cache Check — short-circuit if result is already cached."""
from __future__ import annotations
import hashlib
import json
import logging
from ..pipeline.base import PipelineStage
from ..extractors.schema import ContactRecord, JobContext
from ..cache.base import CacheBackend
from ..config.settings import settings

logger = logging.getLogger(__name__)

def _cache_key(entity_name: str) -> str:
    return "contact:" + hashlib.sha256(entity_name.lower().encode()).hexdigest()

class CacheCheckStage(PipelineStage):
    name = "cache_check"

    def __init__(self, cache: CacheBackend) -> None:
        self._cache = cache

    async def process(self, context: JobContext) -> JobContext:
        if not context.raw_record:
            return context

        key = _cache_key(context.raw_record.entity_name)
        cached = await self._cache.get(key)
        if cached:
            try:
                data = cached if isinstance(cached, dict) else json.loads(cached)
                context.contact = ContactRecord(
                    row_id=context.row_id,
                    entity_name=context.raw_record.entity_name,
                    email=data.get("email", ""),
                    phone=data.get("phone", ""),
                    city=data.get("city", ""),
                    state=data.get("state", ""),
                    website=data.get("website", ""),
                    source_provider=data.get("source_provider", "cache"),
                    from_cache=True,
                )
                context.from_cache = True
                context.set_outcome("cached")
                context.mark_stage_complete(self.name)
                logger.debug(f"Cache hit for row {context.row_id}")
            except Exception as e:
                logger.warning(f"Cache parse error for row {context.row_id}: {e}")
        else:
            context.mark_stage_complete(self.name)
        return context
