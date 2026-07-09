"""
production_engine/ai/providers/mock_provider.py
=================================================
Mock AI provider for testing and development.

Returns predictable responses without making any network calls.
Supports configurable failure modes to test retry and fallback logic.

Usage in tests:
    from production_engine.ai.providers.mock_provider import MockProvider
    provider = MockProvider(always_fail=True)
    provider = MockProvider(response='{"email":"test@test.com","phone":"","city":"","state":"","source_website":""}')
"""

from __future__ import annotations

import asyncio
import json
from typing import Optional

from ..base import AIProvider, ProviderError, RateLimitError


class MockProvider(AIProvider):
    """
    Configurable mock AI provider for unit and integration tests.
    """

    def __init__(
        self,
        response: Optional[str] = None,
        always_fail: bool = False,
        always_rate_limit: bool = False,
        latency: float = 0.01,
        call_count_before_fail: Optional[int] = None,
        name: str = "mock",
    ) -> None:
        """
        Args:
            response:               The string to return from query(). If None,
                                    returns a default valid JSON response.
            always_fail:            If True, query() always raises ProviderError.
            always_rate_limit:      If True, query() always raises RateLimitError.
            latency:                Simulated latency in seconds.
            call_count_before_fail: Fail after this many successful calls.
            name:                   The provider name returned by name.
        """
        self._name = name
        self._response = response or json.dumps({
            "city": "San Francisco",
            "state": "CA",
            "email": "contact@example.com",
            "phone": "(415) 555-0100",
            "source_website": "https://www.example.com",
        })
        self._always_fail = always_fail
        self._always_rate_limit = always_rate_limit
        self._latency = latency
        self._call_count_before_fail = call_count_before_fail
        self._call_count = 0

    @property
    def name(self) -> str:
        return self._name

    async def query(self, prompt: str, timeout: float = 90.0) -> str:
        await asyncio.sleep(self._latency)
        self._call_count += 1

        if self._always_rate_limit:
            raise RateLimitError("Mock rate limit", retry_after=1.0)

        if self._always_fail:
            raise ProviderError("Mock provider always fails")

        if (self._call_count_before_fail is not None
                and self._call_count > self._call_count_before_fail):
            raise ProviderError(f"Mock provider failed after {self._call_count_before_fail} calls")

        return self._response

    async def health_check(self) -> bool:
        return not self._always_fail and not self._always_rate_limit

    async def close(self) -> None:
        pass  # No resources to release

    @property
    def total_calls(self) -> int:
        return self._call_count
