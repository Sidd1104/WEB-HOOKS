"""Stage 8: Checkpoint — atomically persist completed row_id."""
from __future__ import annotations
import logging
from ..pipeline.base import PipelineStage
from ..extractors.schema import JobContext
from ..checkpoints.manager import AtomicCheckpointManager

logger = logging.getLogger(__name__)

class CheckpointStage(PipelineStage):
    name = "checkpoint"

    def __init__(self, checkpoint: AtomicCheckpointManager) -> None:
        self._checkpoint = checkpoint

    async def process(self, context: JobContext) -> JobContext:
        """Always runs — except on transient failed rows, to prevent skipping them on restart."""
        if context.outcome == "failed":
            context.mark_stage_complete(self.name)
            return context
        try:
            await self._checkpoint.add(context.row_id)
            context.mark_stage_complete(self.name)
        except Exception as e:
            # Log but do not change outcome — the row's result is already saved
            context.add_error(self.name, f"Checkpoint add failed: {e}")
            logger.error(f"Failed to checkpoint row {context.row_id}: {e}")
        return context
