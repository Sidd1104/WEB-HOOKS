"""
production_engine/scrapers/http_scraper.py
===========================================
Asynchronous HTTP client for downloading website HTML content.
"""

from __future__ import annotations

import httpx
import logging
import random
from typing import Optional

logger = logging.getLogger(__name__)

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/121.0"
]


class HTTPScraper:
    """
    Lightweight HTTP Client to fetch webpage content asynchronously.
    """

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(10.0),
                follow_redirects=True,
                verify=False,
                limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
            )
        return self._client

    async def fetch_html(self, url: str) -> Optional[str]:
        """
        Downloads raw HTML from a URL with custom user-agent rotation.
        """
        headers = {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Referer": "https://www.google.com/",
            "Connection": "keep-alive"
        }

        try:
            client = self._get_client()
            response = await client.get(url, headers=headers)
            if response.status_code == 200:
                return response.text
            logger.debug(f"Failed to fetch {url} - Status Code: {response.status_code}")
        except Exception as e:
            logger.debug(f"HTTP request error fetching {url}: {e}")

        return None

    async def close(self) -> None:
        """Close client resources."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None
