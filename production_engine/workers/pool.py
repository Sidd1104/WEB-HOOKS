"""
production_engine/workers/pool.py
====================================
Adaptive Worker Pool.

Dynamically scales active workers according to CPU, Memory, Queue backlog,
and API provider conditions.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from typing import Callable, List, Optional

# Attempt psutil for accurate CPU/Memory checking, fall back to dummy if missing
try:
    import psutil
except ImportError:
    psutil = None

from .worker import Worker
from ..pipeline.base import PipelineStage
from ..queue.base import JobQueue
from ..monitoring.metrics import metrics
from ..config.settings import settings

logger = logging.getLogger(__name__)


class WorkerPool:
    """
    Manages and dynamically resizes a pool of active workers.
    """

    ADAPT_INTERVAL = 10.0  # Seconds between scaling evaluations
    MIN_WORKERS = 1
    MAX_WORKERS = max(6, settings.WORKER_COUNT * 2)

    def __init__(
        self,
        queue: JobQueue,
        stages: List[PipelineStage],
        metrics_collector,
        on_batch_complete: Optional[Callable] = None,
    ) -> None:
        self._queue = queue
        self._stages = stages
        self._metrics = metrics_collector
        self._on_batch_complete = on_batch_complete
        
        self._workers: List[Worker] = []
        self._tasks: List[asyncio.Task] = []
        self._adapt_task: Optional[asyncio.Task] = None
        self._running = False
        self.MIN_WORKERS = max(1, settings.WORKER_COUNT)

    async def run(self) -> None:
        """Start the pool and scaling loop. Blocks until queue is empty."""
        self._running = True
        
        # Start initial workers
        initial_count = max(self.MIN_WORKERS, min(settings.WORKER_COUNT, self.MAX_WORKERS))
        for i in range(initial_count):
            await self._add_worker(i)

        # Start adaptation task
        self._adapt_task = asyncio.create_task(self._adapt_loop(), name="adaptive_pool_loop")

        logger.info(f"WorkerPool: initialised with {initial_count} workers.")
        
        # Wait until all workers finish
        while self._running:
            # Clean up finished/cancelled tasks and their workers
            i = 0
            while i < len(self._tasks):
                task = self._tasks[i]
                if task.done():
                    try:
                        exc = task.exception()
                        if exc:
                            logger.error(f"Worker task {i} crashed: {exc}")
                    except (asyncio.CancelledError, Exception):
                        pass
                    
                    # Prevent out of bounds if workers were resized
                    if i < len(self._workers):
                        self._workers.pop(i)
                    self._tasks.pop(i)
                    
                    backlog = await self._queue.size()
                    if backlog > 0 and self._running:
                        logger.info(f"Worker task {i} finished/cancelled but queue has work. Restarting replacement worker.")
                        await self._add_worker(i)
                else:
                    i += 1

            active_tasks = [t for t in self._tasks if not t.done()]
            if not active_tasks:
                if await self._queue.is_empty():
                    break
            await asyncio.sleep(1.0)

        # Cleanup
        self._running = False
        if self._adapt_task:
            self._adapt_task.cancel()
        logger.info("WorkerPool: Finished.")

    async def stop(self) -> None:
        """Gracefully stop all workers."""
        self._running = False
        if self._adapt_task:
            self._adapt_task.cancel()

        logger.info("Stopping all workers...")
        for worker in self._workers:
            await worker.stop()

        # Gather remaining tasks
        if self._tasks:
            active_tasks = [t for t in self._tasks if not t.done()]
            if active_tasks:
                await asyncio.gather(*active_tasks, return_exceptions=True)

        self._workers.clear()
        self._tasks.clear()

    async def _add_worker(self, index: int) -> None:
        """Create and start a new worker."""
        worker = Worker(
            worker_id=index,
            queue=self._queue,
            stages=self._stages,
            metrics=self._metrics,
            batch_size=settings.BATCH_SIZE,
            on_batch_complete=self._on_batch_complete,
        )
        self._workers.append(worker)
        # Stagger startup to avoid DB/browser initialization clashes
        task = asyncio.create_task(worker.start(startup_delay=min(10.0, index * 2.0)))
        self._tasks.append(task)
        logger.info(f"WorkerPool: scaled UP to {len(self._workers)} workers.")

    async def _remove_worker(self) -> None:
        """Signal the last worker in the list to stop after its current job."""
        if len(self._workers) <= self.MIN_WORKERS:
            return
        worker = self._workers.pop()
        await worker.stop()
        logger.info(f"WorkerPool: requested scale DOWN. Active target count: {len(self._workers)}")

    async def _adapt_loop(self) -> None:
        """Periodically evaluates system resources and queue backlog to scale pool."""
        try:
            while self._running:
                await asyncio.sleep(self.ADAPT_INTERVAL)
                await self._evaluate_scaling()
        except asyncio.CancelledError:
            pass

    async def _evaluate_scaling(self) -> None:
        cpu = self._get_cpu_usage()
        memory = self._get_memory_usage()
        backlog = await self._queue.size()
        active_count = len([w for w in self._workers if w._rows_since_batch > 0]) # rough heuristic for active

        logger.debug(f"Scale Eval - CPU: {cpu}%, MEM: {memory}%, Queue size: {backlog}, Workers: {len(self._workers)}")

        # Rule 1: High Resource Pressure (Scale Down)
        if cpu > 85.0 or memory > 85.0:
            if len(self._workers) > self.MIN_WORKERS:
                logger.warning(f"High system load detected (CPU: {cpu}%, MEM: {memory}%). Scaling down workers.")
                await self._remove_worker()
            return

        # Rule 2: Backlog is large and system load is low (Scale Up)
        if backlog > 50 and cpu < 70.0 and memory < 75.0:
            if len(self._workers) < self.MAX_WORKERS:
                next_index = len(self._workers)
                await self._add_worker(next_index)
            return

        # Rule 3: No backlog (Scale Down to MIN)
        if backlog == 0 and len(self._workers) > self.MIN_WORKERS:
            # Let them stop naturally if there's no work
            await self._remove_worker()

    def _get_cpu_usage(self) -> float:
        if psutil:
            return psutil.cpu_percent()
        return 50.0  # Safe fallback

    def _get_memory_usage(self) -> float:
        if psutil:
            return psutil.virtual_memory().percent
        return 50.0  # Safe fallback
