"""
production_engine/workers/supervisor.py
=========================================
Worker supervisor and stuck worker detection.

Monitors active workers and cancels/restarts them if they are stuck on
a single record for too long.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Dict, List, Optional
from ..config.settings import settings
from ..monitoring.metrics import metrics

logger = logging.getLogger(__name__)


class WorkerSupervisor:
    """
    Supervises the WorkerPool to detect stuck workers.
    """

    def __init__(self, worker_tasks: List[asyncio.Task], max_runtime: float = 300.0) -> None:
        self._tasks = worker_tasks
        self._max_runtime = max_runtime
        self._worker_start_times: Dict[int, float] = {}
        self._worker_current_rows: Dict[int, int] = {}
        self._supervisor_task: Optional[asyncio.Task] = None
        self._running = False

    async def start(self) -> None:
        self._running = True
        self._supervisor_task = asyncio.create_task(self._supervise_loop(), name="worker_supervisor_loop")
        logger.info("Worker supervisor started.")

    async def stop(self) -> None:
        self._running = False
        if self._supervisor_task:
            self._supervisor_task.cancel()

    async def _supervise_loop(self) -> None:
        try:
            while self._running:
                await asyncio.sleep(10.0)
                await self._check_worker_health()
        except asyncio.CancelledError:
            pass

    async def _check_worker_health(self) -> None:
        now = time.time()
        # Retrieve worker states from MetricsSnapshot
        snap = await metrics.snapshot()
        
        for worker_id, state in snap.worker_states.items():
            if "Processing row" in state:
                try:
                    # Extract row_id from string e.g. "Processing row 105"
                    parts = state.split()
                    row_id = int(parts[-1])
                except Exception:
                    continue

                # If this is a new row, record the start time
                if self._worker_current_rows.get(worker_id) != row_id:
                    self._worker_current_rows[worker_id] = row_id
                    self._worker_start_times[worker_id] = now
                else:
                    # Row has not changed; check runtime
                    runtime = now - self._worker_start_times[worker_id]
                    if runtime > self._max_runtime:
                        logger.error(
                            f"Worker {worker_id + 1} has been stuck on Row {row_id} "
                            f"for {runtime:.1f}s (Threshold: {self._max_runtime}s). "
                            "Initiating task cancellation."
                        )
                        # Find corresponding task in task list and cancel it
                        if worker_id < len(self._tasks):
                            task = self._tasks[worker_id]
                            if not task.done():
                                task.cancel()
                                logger.warning(f"Cancelled stuck task for Worker {worker_id + 1}.")
                                # Reset timers
                                self._worker_start_times.pop(worker_id, None)
                                self._worker_current_rows.pop(worker_id, None)
            else:
                # Worker is Idle or Done, clear track timers
                self._worker_start_times.pop(worker_id, None)
                self._worker_current_rows.pop(worker_id, None)
