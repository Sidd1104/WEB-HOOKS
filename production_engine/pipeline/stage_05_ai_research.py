"""Stage 5: AI Research — query AI provider and get raw response."""
from __future__ import annotations
import asyncio
import logging
import time
from ..pipeline.base import PipelineStage
from ..extractors.schema import JobContext
from ..ai.router import ProviderRouter, NoProvidersAvailableError
from ..ai.prompt_builder import build_investor_prompt
from ..ai.base import RateLimitError, ProviderError
from ..config.settings import settings

logger = logging.getLogger(__name__)

class AIResearchStage(PipelineStage):
    name = "ai_research"

    def __init__(self, router: ProviderRouter) -> None:
        self._router = router

    async def process(self, context: JobContext) -> JobContext:
        # Skip if already resolved from cache or search short-circuit
        if context.outcome in ("cached", "success"):
            context.mark_stage_complete(self.name)
            return context

        if not context.raw_record:
            context.add_error(self.name, "No raw_record available")
            return context

        rec = context.raw_record
        prompt = build_investor_prompt(
            entity_name=rec.entity_name,
            existing_website=context.website_url or rec.existing_website,
            specialty=rec.specialty,
            npi=rec.npi,
        )
        context.ai_prompt = prompt

        # Retry loop with exponential backoff
        last_error = ""
        for attempt in range(1, settings.MAX_RETRIES + 1):
            try:
                response, provider_name = await self._router.query(
                    prompt, timeout=settings.REQUEST_TIMEOUT_SECONDS
                )
                context.ai_response = response
                if rec.entity_name and context.contact:
                    context.contact.source_provider = provider_name
                context.mark_stage_complete(self.name)
                return context

            except NoProvidersAvailableError as e:
                last_error = str(e)
                context.add_error(self.name, f"No providers available — {e}")
                break

            except asyncio.TimeoutError:
                last_error = "Timeout"
                context.add_error(self.name, f"Attempt {attempt}: Timeout")
                delay = settings.RETRY_DELAY_SECONDS * attempt
                await asyncio.sleep(delay)

            except (RateLimitError, ProviderError) as e:
                last_error = str(e)
                context.add_error(self.name, f"Attempt {attempt}: {e}")
                delay = settings.RETRY_DELAY_SECONDS * attempt
                await asyncio.sleep(delay)

            except Exception as e:
                last_error = str(e)
                context.add_error(self.name, f"Attempt {attempt}: Unexpected — {e}")
                logger.exception(f"Unexpected AI error on row {context.row_id}")
                await asyncio.sleep(settings.RETRY_DELAY_SECONDS)

        context.add_error(self.name, f"All {settings.MAX_RETRIES} attempts failed. Last: {last_error}")
        context.set_outcome("failed")
        return context
