"""
production_engine/ai/providers/groq_provider.py
================================================
Groq API provider implementation.
"""

from __future__ import annotations

import httpx
import json
import logging
from ..base import AIProvider, ProviderError, RateLimitError
from ...config.settings import settings

logger = logging.getLogger(__name__)


class GroqProvider(AIProvider):
    """
    Groq Chat completion client.
    """

    def __init__(self) -> None:
        self._api_key = settings.AI_GROQ_API_KEY
        self._model = settings.AI_GROQ_MODEL
        self._base_url = settings.AI_GROQ_BASE_URL
        self._client: httpx.AsyncClient | None = None

    @property
    def name(self) -> str:
        return "groq"

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(settings.REQUEST_TIMEOUT_SECONDS),
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json"
                }
            )
        return self._client

    async def query(self, prompt: str, timeout: float = 90.0) -> str:
        if not self._api_key:
            raise ProviderError("AI_GROQ_API_KEY is not configured")

        client = self._get_client()
        url = f"{self._base_url}/chat/completions"
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": "You are a helpful assistant. You must output ONLY a valid JSON object. Do not include any intro, explanation, or markdown formatting. Start your response directly with '{'."},
                {"role": "user", "content": prompt}
            ],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "max_tokens": 1024
        }

        try:
            response = await client.post(url, json=payload, timeout=timeout)
            if response.status_code == 429:
                raise RateLimitError("Groq API rate limited", retry_after=30.0)
            if response.status_code != 200:
                raise ProviderError(f"Groq error {response.status_code}: {response.text}")

            data = response.json()
            return data["choices"][0]["message"]["content"]
        except RateLimitError:
            raise
        except Exception as e:
            raise ProviderError(f"Groq request failed: {e}")

    async def health_check(self) -> bool:
        if not self._api_key:
            return False
        try:
            res = await self.query("Return JSON containing 'status': 'ok'", timeout=10.0)
            return "status" in res.lower()
        except Exception:
            return False

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None
