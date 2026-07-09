"""
production_engine/queue/base.py
=================================
Abstract base class for all job queue implementations.

Jobs are identified by integer row_ids. The queue is responsible for:
  - Delivering jobs to workers
  - Tracking in-progress jobs (for crash recovery)
  - Providing a dead letter mechanism for permanently failed jobs
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List, Optional


class JobQueue(ABC):
    """
    Abstract job queue interface.

    Implementations must handle:
    - Concurrent access from multiple coroutines
    - Crash recovery (in-progress jobs re-queued on startup)
    - Dead letter queue for permanently failed jobs
    """

    @abstractmethod
    async def enqueue_many(self, row_ids: List[int]) -> int:
        """
        Add multiple row IDs to the queue.
        Idempotent: if a row_id is already queued or completed, skip it.

        Returns:
            Number of new items actually added to the queue.
        """
        ...

    @abstractmethod
    async def dequeue(self) -> Optional[int]:
        """
        Pop the next job from the queue.

        Returns:
            A row_id, or None if the queue is empty.
        """
        ...

    @abstractmethod
    async def ack(self, row_id: int) -> None:
        """
        Acknowledge successful completion of a job.
        Removes it from the in-progress tracking.
        """
        ...

    @abstractmethod
    async def nack(self, row_id: int, reason: str = "") -> None:
        """
        Negative acknowledge — job failed.
        The queue decides whether to re-queue (based on retry count)
        or move to dead letter queue.
        """
        ...

    @abstractmethod
    async def dead_letter(self, row_id: int, reason: str = "") -> None:
        """Permanently move a job to the dead letter queue."""
        ...

    @abstractmethod
    async def size(self) -> int:
        """Number of jobs currently pending (not in-progress, not completed)."""
        ...

    @abstractmethod
    async def in_progress_count(self) -> int:
        """Number of jobs currently being processed by workers."""
        ...

    @abstractmethod
    async def dead_letter_count(self) -> int:
        """Number of jobs in the dead letter queue."""
        ...

    @abstractmethod
    async def is_empty(self) -> bool:
        """True if no more jobs are available."""
        ...

    @abstractmethod
    async def requeue_dead_letters(self, max_count: int = 0) -> int:
        """
        Move dead letter jobs back to the main queue for retry.

        Args:
            max_count: Maximum number to re-queue. 0 = all.

        Returns:
            Number of jobs re-queued.
        """
        ...
