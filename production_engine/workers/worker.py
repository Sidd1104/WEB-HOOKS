"""
production_engine/workers/worker.py
=====================================
Individual worker coroutine.

A worker pulls row IDs from the queue, runs them through the pipeline,
reports outcomes to metrics, and handles per-row ACK/NACK.

Workers do not know about Excel, AI providers, or checkpoints directly —
they only know about the pipeline stages and the queue. Loose coupling.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import List, Optional

from ..extractors.schema import JobContext
from ..pipeline.base import PipelineStage
from ..queue.base import JobQueue
from ..monitoring.metrics import MetricsCollector, WorkerState
from ..config.settings import settings

logger = logging.getLogger(__name__)


class Worker:
    """
    A single async worker that processes jobs from a shared queue.

    Lifecycle:
        1. start() called by WorkerPool
        2. Loop: dequeue → run pipeline → ack/nack → repeat
        3. Stops when queue is empty or stop() is called
    """

    def __init__(
        self,
        worker_id: int,
        queue: JobQueue,
        stages: List[PipelineStage],
        metrics: MetricsCollector,
        batch_size: int = 25,
        on_batch_complete=None,  # Optional async callback after each batch
    ) -> None:
        self.worker_id = worker_id
        self._queue = queue
        self._stages = stages
        self._metrics = metrics
        self._batch_size = batch_size
        self._on_batch_complete = on_batch_complete
        self._stop_event = asyncio.Event()
        self._rows_since_batch = 0

    async def start(self, startup_delay: float = 0.0) -> None:
        """
        Run the worker loop.

        Args:
            startup_delay: Seconds to wait before starting (staggers workers
                           to avoid concurrent browser page creation).
        """
        if startup_delay > 0:
            await self._metrics.set_worker_state(
                self.worker_id, WorkerState(status=f"Starting in {startup_delay:.0f}s...")
            )
            await asyncio.sleep(startup_delay)

        await self._metrics.set_worker_state(self.worker_id, WorkerState(status="Idle"))
        logger.info(f"Worker {self.worker_id} started.")

        while not self._stop_event.is_set():
            row_id = await self._queue.dequeue()
            if row_id is None:
                # Queue empty — check if we should wait or exit
                if await self._queue.is_empty():
                    break
                await asyncio.sleep(0.5)
                continue

            await self._process_row(row_id)

        await self._metrics.set_worker_state(self.worker_id, WorkerState(status="Done"))
        logger.info(f"Worker {self.worker_id} finished.")

    async def stop(self) -> None:
        """Signal this worker to stop after the current row completes."""
        self._stop_event.set()

    async def _process_row(self, row_id: int) -> None:
        """Run a single row through all pipeline stages."""
        start_time = time.monotonic()
        await self._metrics.set_worker_state(
            self.worker_id, WorkerState(status="Processing", row_id=row_id)
        )

        context = JobContext(
            row_id=row_id,
            dry_run=settings.DRY_RUN,
        )

        try:
            for stage in self._stages:
                # Short-circuit if context is terminal
                if context.is_terminal:
                    break
                # Short-circuit on cache hit or search success — skip AI, go straight to export
                if context.outcome in ("cached", "success") and stage.name in ("ai_research", "validate"):
                    continue
                try:
                    stage_start = time.monotonic()
                    context = await stage.process(context)
                    stage_elapsed = time.monotonic() - stage_start
                    await self._metrics.add_time(stage.name, stage_elapsed)
                    
                    # Update state with entity name once import stage resolves it
                    if stage.name == "import" and context.raw_record:
                        await self._metrics.set_worker_state(
                            self.worker_id,
                            WorkerState(
                                status="Processing",
                                row_id=row_id,
                                entity=context.raw_record.entity_name,
                            ),
                        )
                except Exception as e:
                    context.add_error(stage.name, f"Stage raised unhandled exception: {e}")
                    logger.exception(f"Worker {self.worker_id} stage {stage.name} error on row {row_id}")
                    context.set_outcome("failed")
                    break

        except Exception as e:
            logger.exception(f"Worker {self.worker_id} pipeline loop error on row {row_id}: {e}")
            context.set_outcome("failed")

        row_time = time.monotonic() - start_time
        outcome = context.outcome if context.outcome != "pending" else "skipped"

        # Log errors to structured logger
        if context.error_chain:
            logger.warning(
                f"Row {row_id} completed with errors: {' | '.join(context.error_chain)}"
            )

        # ACK or NACK the queue
        if outcome in ("success", "skipped", "cached"):
            await self._queue.ack(row_id)
        elif outcome == "dead_letter":
            reason = " | ".join(context.error_chain[-3:])  # Last 3 errors
            await self._queue.dead_letter(row_id, reason=reason)
        else:  # failed
            reason = context.error_chain[-1] if context.error_chain else "Unknown"
            await self._queue.nack(row_id, reason=reason)

        # Update metrics
        contact = context.contact
        await self._metrics.record_row_complete(
            outcome=outcome,
            row_time=row_time,
            email_found=bool(contact and contact.email),
            phone_found=bool(contact and contact.phone),
            row_id=row_id,
        )

        # Batch flush callback
        self._rows_since_batch += 1
        if self._rows_since_batch >= self._batch_size:
            self._rows_since_batch = 0
            if self._on_batch_complete:
                try:
                    await self._on_batch_complete()
                except Exception as e:
                    logger.error(f"Batch complete callback failed: {e}")

        # Check if we should back off worker due to provider exhaustion
        if any("No providers available" in err for err in context.error_chain):
            logger.warning(
                f"Worker {self.worker_id}: No providers available. Cooling down for 30 seconds..."
            )
            await self._metrics.set_worker_state(
                self.worker_id,
                WorkerState(
                    status="Cooldown",
                    row_id=row_id,
                    entity=context.raw_record.entity_name if context.raw_record else "",
                ),
            )
            await asyncio.sleep(30.0)

        await self._metrics.set_worker_state(self.worker_id, WorkerState(status="Idle"))
