"""
tests/unit/test_router.py
==========================
Unit tests for scoring-based AI Provider Router.
"""

import pytest
from production_engine.ai.router import ProviderRouter
from production_engine.ai.providers.mock_provider import MockProvider


@pytest.mark.asyncio
async def test_scoring_and_routing():
    # Construct mock providers with names matched by calculate_score
    p1 = MockProvider(response='{"email":"gemini@test.com"}', latency=0.20, name="gemini_api")
    p2 = MockProvider(response='{"email":"openai@test.com"}', latency=0.01, name="openai")

    router = ProviderRouter([p1, p2])

    # Record some latency entries manually to simulate calls
    router._health["gemini_api"].latency_window.append(0.20)
    router._health["openai"].latency_window.append(0.01)

    # Calculate scores after latency entries are populated
    score_p1 = router.calculate_score("gemini_api")
    score_p2 = router.calculate_score("openai")

    # Since p2 (openai) has significantly lower latency (0.01s vs 0.20s), it should score higher
    # despite having a slightly higher cost weight.
    assert score_p2 > score_p1

    # Route request
    res, provider_name = await router.query("Test prompt")
    assert provider_name == "openai"
    assert "openai@test.com" in res

    await router.stop()
