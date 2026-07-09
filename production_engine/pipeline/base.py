"""
production_engine/pipeline/base.py
=====================================
Abstract PipelineStage base class.

Each of the 8 processing stages is a class with a single async process()
method. This design enforces:
  - Single responsibility per stage
  - Independent testability (pass a mock JobContext)
  - Easy insertion of new stages without touching workers
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..extractors.schema import JobContext


class PipelineStage(ABC):
    """
    A single, independently testable stage in the processing pipeline.

    Receives a JobContext, mutates it, and returns it.
    If the stage sets context.outcome = 'dead_letter', subsequent stages
    will skip (controlled by the worker loop).
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique name for this stage (used in logging and error_chain)."""
        ...

    @abstractmethod
    async def process(self, context: JobContext) -> JobContext:
        """
        Execute this stage.

        Args:
            context: The current job context (mutable).

        Returns:
            The same context instance, potentially modified.

        Should NOT raise exceptions — catch internally and add to error_chain.
        Terminal failures should set context.outcome = 'dead_letter'.
        """
        ...
