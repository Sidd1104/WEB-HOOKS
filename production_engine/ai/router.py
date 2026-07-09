"""
production_engine/ai/router.py
================================
ProviderRouter — Intelligent scoring-based AI provider router.

Dynamically scores each provider on every request to select the best route.
Rebalances automatically when health, latency, queue depth, or error rates change.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Dict, List, Optional

from .base import AIProvider, ProviderHealth, ProviderError, RateLimitError
from ..config.settings import settings
from ..monitoring.metrics import metrics

logger = logging.getLogger(__name__)

# Relative cost weight factor per provider
PROVIDER_COST_WEIGHTS = {
    "gemini_api": 0.15,
    "openai": 0.50,
    "deepseek": 0.20,
    "groq": 0.05,
    "gemini_browser": 0.00,
    "mock": 0.01
}

# Average pricing estimate in USD per request
PROVIDER_COST_PER_REQ = {
    "gemini_api": 0.000075,
    "openai": 0.000150,
    "deepseek": 0.000100,
    "groq": 0.000050,
    "gemini_browser": 0.000000,
    "mock": 0.000000
}


class NoProvidersAvailableError(Exception):
    """Raised when all providers are unhealthy or rate-limited."""
    pass


class ProviderRouter:
    """
    Intelligent scoring-based router that selects the highest scoring provider.
    """

    HEALTH_CHECK_INTERVAL = 20.0
    MAX_CONSECUTIVE_FAILURES = 5

    def __init__(self, providers: List[AIProvider]) -> None:
        self._providers: Dict[str, AIProvider] = {p.name: p for p in providers}
        self._health: Dict[str, ProviderHealth] = {
            p.name: ProviderHealth() for p in providers
        }
        self._order: List[str] = [p.name for p in providers]
        self._active_queues: Dict[str, int] = {p.name: 0 for p in providers}
        self._health_check_task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()

    def start_health_checks(self) -> None:
        self._health_check_task = asyncio.create_task(
            self._health_check_loop(), name="provider_health_checker"
        )

    def reset_health(self) -> None:
        """Reset the health tracking state for all providers to a clean, healthy state."""
        for name, h in self._health.items():
            h.is_healthy = True
            h.is_rate_limited = False
            h.consecutive_failures = 0
            h.rate_limit_reset_at = 0.0
            h.total_calls = 0
            h.total_failures = 0
            h.latency_window.clear()
        logger.info("All provider health metrics have been reset to clean/healthy.")

    async def stop(self) -> None:
        if self._health_check_task:
            self._health_check_task.cancel()
            try:
                await self._health_check_task
            except asyncio.CancelledError:
                pass
        for provider in self._providers.values():
            try:
                await provider.close()
            except Exception as e:
                logger.warning(f"Error closing provider {provider.name}: {e}")

    def calculate_score(self, name: str) -> float:
        """
        Calculate score for a provider. Higher score is better.
        Score = (W_health * Health) + (W_latency * LatencyScore) + (W_error * SuccessRate)
                - (W_queue * QueueDepth) - (W_cost * CostWeight)
        """
        h = self._health[name]
        q = self._active_queues[name]

        # Health metric: 0 if rate-limited or unhealthy, 1 otherwise
        is_ready = 1.0 if (h.is_healthy and not h.is_rate_limited) else 0.0

        # Latency metric: inverse of avg latency (higher is better, cap minimum to 0.1s)
        lat_score = 1.0 / max(0.1, h.avg_latency)

        # Success rate metric: success calls / total calls
        success_rate = (h.total_calls - h.total_failures) / max(1, h.total_calls)

        cost_weight = PROVIDER_COST_WEIGHTS.get(name, 0.1)

        score = (
            (settings.WEIGHT_HEALTH * is_ready) +
            (settings.WEIGHT_LATENCY * lat_score) +
            (settings.WEIGHT_ERROR * success_rate) -
            (settings.WEIGHT_QUEUE * q) -
            (settings.WEIGHT_COST * cost_weight)
        )
        return score

    async def query(self, prompt: str, timeout: float = 90.0) -> tuple[str, str]:
        """
        Query the best scoring provider.
        """
        # Try routing to the highest scoring healthy candidate
        attempts = len(self._providers) * 2
        for _ in range(attempts):
            candidate = await self._select_best_provider()
            if not candidate:
                raise NoProvidersAvailableError("All providers are unhealthy or rate-limited")

            # Track in provider active queue
            self._active_queues[candidate.name] += 1
            try:
                response = await self._call_provider(candidate, prompt, timeout)
                return response, candidate.name
            except RateLimitError as e:
                logger.warning(f"Provider {candidate.name} rate limited: {e}")
                h = self._health[candidate.name]
                h.is_rate_limited = True
                h.rate_limit_reset_at = time.time() + e.retry_after
                continue
            except ProviderError as e:
                logger.warning(f"Provider {candidate.name} error: {e}")
                h = self._health[candidate.name]
                h.consecutive_failures += 1
                if h.consecutive_failures >= self.MAX_CONSECUTIVE_FAILURES:
                    h.is_healthy = False
                continue
            except asyncio.TimeoutError:
                logger.warning(f"Provider {candidate.name} timeout.")
                h = self._health[candidate.name]
                h.consecutive_failures += 1
                continue
            finally:
                self._active_queues[candidate.name] = max(0, self._active_queues[candidate.name] - 1)

        raise NoProvidersAvailableError("Exhausted all available providers.")

    async def _select_best_provider(self) -> Optional[AIProvider]:
        async with self._lock:
            now = time.time()
            # Reset rate-limited states if reset time passed
            for name, h in self._health.items():
                if h.is_rate_limited and now >= h.rate_limit_reset_at:
                    h.is_rate_limited = False

            # Score each provider
            scored_candidates = []
            for name, provider in self._providers.items():
                # Only consider healthy and non-rate-limited candidates
                if self._health[name].is_healthy and not self._health[name].is_rate_limited:
                    score = self.calculate_score(name)
                    scored_candidates.append((provider, score))

            if not scored_candidates:
                return None

            # Sort by score descending; pick highest
            scored_candidates.sort(key=lambda x: x[1], reverse=True)
            best = scored_candidates[0][0]
            logger.debug(f"Router selected '{best.name}' (Score: {scored_candidates[0][1]:.2f})")
            return best

    async def _call_provider(self, provider: AIProvider, prompt: str, timeout: float) -> str:
        start = time.monotonic()
        success = False
        try:
            res = await provider.query(prompt, timeout=timeout)
            success = True
            return res
        finally:
            latency = time.monotonic() - start
            h = self._health[provider.name]
            h.total_calls += 1
            if not success:
                h.total_failures += 1
            h.latency_window.append(latency)

            # Record metrics & estimate API cost
            cost = PROVIDER_COST_PER_REQ.get(provider.name, 0.0)
            await metrics.record_ai_call(provider.name, success, latency)
            await metrics.increment("api_calls")
            await metrics.increment("api_cost_micro_usd", int(cost * 1_000_000))

    async def _health_check_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self.HEALTH_CHECK_INTERVAL)
                for name, provider in self._providers.items():
                    if not self._health[name].is_healthy:
                        try:
                            # Use minimal query for health check
                            client_fn = getattr(provider, "health_check", None)
                            if client_fn and await client_fn():
                                self._health[name].is_healthy = True
                                self._health[name].consecutive_failures = 0
                                logger.info(f"Provider {name} recovered and marked healthy.")
                        except Exception:
                            pass
        except asyncio.CancelledError:
            pass

    def provider_stats(self) -> Dict[str, dict]:
        return {
            name: {
                "calls": h.total_calls,
                "failures": h.total_failures,
                "failure_rate": h.failure_rate,
                "avg_latency": h.avg_latency,
                "is_healthy": h.is_healthy,
                "is_rate_limited": h.is_rate_limited,
            }
            for name, h in self._health.items()
        }
