"""
production_engine/pipeline/stage_03_search.py
=============================================
Stage 3: Search — Resolves entity website domain.
"""

from __future__ import annotations

import logging
from ..pipeline.base import PipelineStage
from ..extractors.schema import JobContext
from ..search.tavily import TavilySearchService
from ..cache.base import CacheBackend
from ..config.settings import settings

logger = logging.getLogger(__name__)


class SearchStage(PipelineStage):
    name = "search"

    def __init__(self, search_service: TavilySearchService, cache: CacheBackend) -> None:
        self._search = search_service
        self._cache = cache

    async def process(self, context: JobContext) -> JobContext:
        if not context.raw_record:
            return context

        rec = context.raw_record
        # If website already exists in source record, use it
        if rec.existing_website:
            context.website_url = rec.existing_website
            context.mark_stage_complete(self.name)
            return context

        # Check DomainCache
        cache_key = f"domain:{rec.entity_name.lower().strip()}"
        cached_domain = await self._cache.get(cache_key)
        if cached_domain:
            context.website_url = cached_domain
            context.from_cache = True
            context.mark_stage_complete(self.name)
            return context

        # Fallback to Tavily search if enabled
        if settings.SEARCH_PROVIDER == "tavily":
            domain = await self._search.find_website(rec.entity_name)
            if domain:
                context.website_url = domain
                # Save to cache
                ttl = settings.CACHE_DOMAIN_TTL_DAYS * 24 * 3600
                await self._cache.set(cache_key, domain, ttl_seconds=ttl)

        context.mark_stage_complete(self.name)
        return context
