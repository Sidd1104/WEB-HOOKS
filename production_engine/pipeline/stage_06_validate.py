"""Stage 6: Validate — extract and validate ContactRecord from AI response."""
from __future__ import annotations
import logging
from ..pipeline.base import PipelineStage
from ..extractors.schema import JobContext
from ..extractors.json_extractor import extract_contact_from_json
from ..extractors.regex_extractor import extract_contact_from_text
from ..validators.record_validator import validate_and_score

logger = logging.getLogger(__name__)

class ValidateStage(PipelineStage):
    name = "validate"

    async def process(self, context: JobContext) -> JobContext:
        # Already resolved from cache or search success — skip
        if context.outcome in ("cached", "success"):
            context.mark_stage_complete(self.name)
            return context

        if not context.ai_response or not context.raw_record:
            if context.outcome not in ("failed", "dead_letter"):
                context.set_outcome("skipped")
            context.mark_stage_complete(self.name)
            return context

        rec = context.raw_record
        provider_name = ""
        if context.contact:
            provider_name = context.contact.source_provider

        # Try JSON extraction first (ranked)
        contact = extract_contact_from_json(
            context.ai_response, rec.row_id, rec.entity_name, provider_name
        )

        # Fallback to regex extraction
        if not contact or not contact.has_any_contact:
            contact = extract_contact_from_text(
                context.ai_response, rec.row_id, rec.entity_name, provider_name
            )

        if not contact or not contact.has_any_contact:
            context.set_outcome("skipped")
            context.mark_stage_complete(self.name)
            return context

        # Validate and score
        context.contact = validate_and_score(contact)
        context.mark_stage_complete(self.name)
        return context
