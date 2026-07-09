"""
production_engine/ai/providers/gemini_api.py
=============================================
Google Gemini REST API provider.

Uses httpx for async HTTP. Significantly faster than the Playwright browser
approach (~1–3s/row vs ~15–20s/row). Requires AI_GEMINI_API_KEY in .env.

Handles:
  - HTTP 429 (rate limit) → raises RateLimitError with Retry-After
  - HTTP 400 (bad request) → raises ProviderError (permanent, do not retry)
  - HTTP 500/503 → raises ProviderError (transient, will retry)
  - Connection errors → raises ProviderError (transient)

API reference: https://ai.google.dev/api/generate-content
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

import httpx

from ..base import AIProvider, ProviderError, RateLimitError
from ...config.settings import settings

logger = logging.getLogger(__name__)


class GeminiAPIProvider(AIProvider):
    """
    Google Gemini REST API provider.

    Uses a shared httpx.AsyncClient for connection pooling — more efficient
    than creating a new client per request.
    """

    def __init__(self) -> None:
        self._api_key = settings.AI_GEMINI_API_KEY
        self._model = settings.AI_GEMINI_MODEL
        self._base_url = settings.AI_GEMINI_API_BASE_URL
        self._client: httpx.AsyncClient | None = None

    @property
    def name(self) -> str:
        return "gemini_api"

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(settings.REQUEST_TIMEOUT_SECONDS),
                headers={"Content-Type": "application/json"},
                http2=False,  # Set to False to avoid dependency on missing h2 package
            )
        return self._client

    def _build_url(self) -> str:
        return (
            f"{self._base_url}/models/{self._model}:generateContent"
            f"?key={self._api_key}"
        )

    def _build_payload(self, prompt: str) -> dict:
        return {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,         # Low temperature for factual tasks
                "maxOutputTokens": 512,     # We only need a short JSON response
                "responseMimeType": "text/plain",
            },
            "safetySettings": [
                # Disable safety filters for business contact queries
                # (contact info can trigger "personally identifiable information" filters)
                {
                    "category": "HARM_CATEGORY_HARASSMENT",
                    "threshold": "BLOCK_NONE",
                },
                {
                    "category": "HARM_CATEGORY_DANGEROUS_CONTENT",
                    "threshold": "BLOCK_NONE",
                },
            ],
        }

    async def query(self, prompt: str, timeout: float = 90.0) -> str:
        if not self._api_key:
            raise ProviderError("AI_GEMINI_API_KEY is not configured")

        url = self._build_url()
        payload = self._build_payload(prompt)
        client = self._get_client()

        try:
            response = await asyncio.wait_for(
                client.post(url, content=json.dumps(payload)),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            raise asyncio.TimeoutError(f"Gemini API timed out after {timeout}s")
        except httpx.ConnectError as e:
            raise ProviderError(f"Gemini API connection failed: {e}")
        except httpx.RequestError as e:
            raise ProviderError(f"Gemini API request error: {e}")

        # Handle HTTP errors
        if response.status_code == 429:
            retry_after = float(response.headers.get("Retry-After", 60))
            raise RateLimitError(
                f"Gemini API rate limited (429)", retry_after=retry_after
            )
        if response.status_code == 400:
            raise ProviderError(
                f"Gemini API bad request (400): {response.text[:200]}"
            )
        if response.status_code >= 500:
            raise ProviderError(
                f"Gemini API server error ({response.status_code}): {response.text[:200]}"
            )
        if response.status_code != 200:
            raise ProviderError(
                f"Gemini API unexpected status {response.status_code}: {response.text[:200]}"
            )

        # Parse response
        try:
            data = response.json()
            candidates = data.get("candidates", [])
            if not candidates:
                # Check for prompt blocking
                if data.get("promptFeedback", {}).get("blockReason"):
                    raise ProviderError(
                        f"Prompt blocked: {data['promptFeedback']['blockReason']}"
                    )
                return ""

            parts = candidates[0].get("content", {}).get("parts", [])
            if not parts:
                return ""

            return parts[0].get("text", "")

        except (KeyError, IndexError, json.JSONDecodeError) as e:
            raise ProviderError(f"Gemini API response parse error: {e}")

    async def health_check(self) -> bool:
        """Verify API key is configured and endpoint is reachable."""
        if not self._api_key:
            return False
        try:
            # Minimal test query
            result = await asyncio.wait_for(
                self.query("Say 'ok' in one word.", timeout=15.0),
                timeout=15.0,
            )
            return bool(result)
        except Exception:
            return False

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None
