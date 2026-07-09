"""
production_engine/search/tavily.py
===================================
Tavily search service implementation.

Asynchronously resolves an entity name to their official business website URL.
"""

from __future__ import annotations

import httpx
import logging
from typing import Optional
from ..config.settings import settings

logger = logging.getLogger(__name__)


class TavilySearchService:
    """
    Search client utilising Tavily API to locate official websites.
    """

    API_URL = "https://api.tavily.com/search"

    def __init__(self) -> None:
        self._api_key = settings.TAVILY_API_KEY
        self._client: Optional[httpx.AsyncClient] = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(15.0),
                headers={"Content-Type": "application/json"},
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._client

    async def find_website(self, entity_name: str) -> Optional[str]:
        """
        Queries Tavily for the official website URL of the entity.
        Returns:
            The discovered URL or None.
        """
        if not self._api_key:
            logger.warning("Tavily API key is missing. Skipping Tavily search.")
            return None

        # Build clean query focused on finding the official homepage
        query = f"{entity_name} official business website homepage"
        payload = {
            "api_key": self._api_key,
            "query": query,
            "search_depth": "basic",
            "max_results": 5,
        }

        try:
            client = self._get_client()
            response = await client.post(self.API_URL, json=payload)
            if response.status_code != 200:
                logger.error(f"Tavily search failed with code {response.status_code}: {response.text}")
                return None

            data = response.json()
            results = data.get("results", [])
            if not results:
                return None

            # Extract the most promising URL from results
            for result in results:
                url = result.get("url", "")
                if url and not any(x in url.lower() for x in ["facebook.com", "linkedin.com", "twitter.com", "instagram.com", "wikipedia.org"]):
                    logger.info(f"Tavily resolved website for '{entity_name}': {url}")
                    return url

            # Fallback to the first result if all are social media
            fallback_url = results[0].get("url")
            logger.info(f"Tavily fallback resolved website for '{entity_name}': {fallback_url}")
            return fallback_url

        except Exception as e:
            logger.error(f"Tavily query failed for '{entity_name}': {e}")

        return None

    async def close(self) -> None:
        """Close client resources."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None
