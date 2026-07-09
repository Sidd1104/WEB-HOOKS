"""
production_engine/pipeline/stage_04_scrape.py
=============================================
Stage 4: Scrape — Crawls website pages, extracts email/phone via regex,
and short-circuits AI router if both email and phone are found.
"""

from __future__ import annotations

import logging
from bs4 import BeautifulSoup
from ..pipeline.base import PipelineStage
from ..extractors.schema import ContactRecord, JobContext
from ..scrapers.http_scraper import HTTPScraper
from ..scrapers.discovery import ContactPageDiscovery
from ..extractors.regex_extractor import extract_contact_from_text
from ..validators.record_validator import validate_and_score
from ..monitoring.metrics import metrics

logger = logging.getLogger(__name__)


def _clean_html_text(html: str) -> str:
    """Removes script, style, and head tags to get clean visible text."""
    try:
        soup = BeautifulSoup(html, "lxml")
        for s in soup(["script", "style", "head", "title", "meta", "[document]"]):
            s.decompose()
        return soup.get_text(separator=" ")
    except Exception:
        return ""


class ScrapeStage(PipelineStage):
    name = "scrape"

    def __init__(self, scraper: HTTPScraper) -> None:
        self._scraper = scraper

    async def process(self, context: JobContext) -> JobContext:
        if not context.website_url or not context.raw_record:
            context.mark_stage_complete(self.name)
            return context

        rec = context.raw_record
        homepage_html = await self._scraper.fetch_html(context.website_url)
        if not homepage_html:
            context.mark_stage_complete(self.name)
            return context

        # Discover contact subpages
        subpages = ContactPageDiscovery.discover_pages(context.website_url, homepage_html)
        logger.info(f"Discovered {len(subpages)} page candidates to scan for '{rec.entity_name}'")

        combined_text_parts = []
        for url in subpages:
            html = homepage_html if url == context.website_url else await self._scraper.fetch_html(url)
            if html:
                cleaned_text = _clean_html_text(html)
                combined_text_parts.append(cleaned_text)

        combined_text = "\n".join(combined_text_parts)
        context.scraped_html = combined_text  # store clean text for extraction

        # Try to extract via local regex patterns
        contact = extract_contact_from_text(combined_text, context.row_id, rec.entity_name, "regex_scraper")
        if contact:
            # Validate and score the local contact details
            validated_contact = validate_and_score(contact)
            
            # Strict short-circuit condition: both email AND phone must be successfully found
            if validated_contact.email and validated_contact.phone:
                validated_contact.website = context.website_url
                context.contact = validated_contact
                context.set_outcome("success")
                logger.info(f"✓ Short-circuit: Email & Phone found via regex scraping for '{rec.entity_name}'")
                await metrics.increment("cache_hits")  # track as direct scraping win

        context.mark_stage_complete(self.name)
        return context
