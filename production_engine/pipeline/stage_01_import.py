"""Stage 1: Import — load raw record from storage adapter."""
from __future__ import annotations
import logging
from ..pipeline.base import PipelineStage
from ..extractors.schema import JobContext
from ..storage.base import StorageAdapter

logger = logging.getLogger(__name__)

class ImportStage(PipelineStage):
    name = "import"

    def __init__(self, storage: StorageAdapter) -> None:
        self._storage = storage

    async def process(self, context: JobContext) -> JobContext:
        try:
            context.raw_record = await self._storage.get_record(context.row_id)
            context.mark_stage_complete(self.name)
        except KeyError:
            context.add_error(self.name, f"Row {context.row_id} not found in storage")
            context.set_outcome("dead_letter")
        except Exception as e:
            context.add_error(self.name, f"Unexpected error: {e}")
            context.set_outcome("failed")
        return context
