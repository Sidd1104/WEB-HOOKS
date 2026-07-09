"""
production_engine/ai/base.py
==============================
Abstract AIProvider interface.

Every AI provider (Gemini API, OpenAI, Playwright browser, mock) implements
this interface. The ProviderRouter only knows this interface — it never
imports a concrete provider directly. This is the core of provider abstraction.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from collections import deque
from typing import Deque


@dataclass
class ProviderHealth:
    """
    Runtime health statistics for a single provider.
    Updated by the ProviderRouter after each call.
    """
    total_calls: int = 0
    total_failures: int = 0
    consecutive_failures: int = 0
    is_healthy: bool = True
    is_rate_limited: bool = False
    rate_limit_reset_at: float = 0.0       # unix timestamp
    latency_window: Deque[float] = field(
        default_factory=lambda: deque(maxlen=100)
    )

    @property
    def failure_rate(self) -> float:
        return (self.total_failures / self.total_calls) if self.total_calls else 0.0

    @property
    def avg_latency(self) -> float:
        return sum(self.latency_window) / len(self.latency_window) if self.latency_window else 999.0


class AIProvider(ABC):
    """
    Abstract AI provider.

    Implementations must be async, thread-safe (coroutine-safe), and must
    not hold state that would be corrupted by concurrent calls.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifier for this provider (e.g. 'gemini_api', 'openai')."""
        ...

    @abstractmethod
    async def query(self, prompt: str, timeout: float) -> str:
        """
        Send a prompt to the AI and return the raw text response.

        Args:
            prompt:  The full prompt string to send.
            timeout: Maximum seconds to wait for a response.

        Returns:
            Raw response text from the AI.

        Raises:
            asyncio.TimeoutError: If the response takes longer than timeout.
            RateLimitError:       If the provider signals rate limiting.
            ProviderError:        For all other provider-level errors.
        """
        ...

    @abstractmethod
    async def health_check(self) -> bool:
        """
        Verify that the provider is reachable and accepting requests.

        Returns:
            True if healthy, False if unavailable.
        """
        ...

    @abstractmethod
    async def close(self) -> None:
        """Release any resources held by this provider (sessions, browsers, etc.)."""
        ...


class RateLimitError(Exception):
    """Raised when a provider returns a rate limit response (HTTP 429 etc.)."""
    def __init__(self, message: str = "", retry_after: float = 60.0):
        super().__init__(message)
        self.retry_after = retry_after  # Seconds to wait before retrying


class ProviderError(Exception):
    """Raised for non-retryable provider errors (auth failures, bad requests, etc.)."""
    pass
