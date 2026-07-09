"""
production_engine/ai/providers/gemini_browser.py
==================================================
Playwright-based Gemini Web UI provider.

Migrated from the prototype's browser.py with architectural improvements:
  - Implements AIProvider interface (swappable)
  - One shared BrowserContext, N worker pages (same as prototype)
  - Cleaner error handling with typed exceptions
  - Browser health check

This provider is the slowest (~15–20s/row) and most fragile
(UI changes can break it). Use as fallback only when API keys are unavailable.

Worker page lifecycle:
  - Created once per worker on startup
  - Reused for all queries by that worker (amortizes navigation cost)
  - Closed on engine shutdown
"""

from __future__ import annotations

import asyncio
import logging
import traceback
from typing import List, Optional

from playwright.async_api import (
    BrowserContext,
    Page,
    async_playwright,
    expect,
    Error as PlaywrightError,
)

from ..base import AIProvider, ProviderError, RateLimitError
from ...config.settings import settings

logger = logging.getLogger(__name__)


class GeminiBrowserProvider(AIProvider):
    """
    Gemini Web UI via Playwright browser automation.

    Manages a single persistent browser context shared across workers.
    Each worker gets its own browser page (tab) via create_worker_page().
    """

    def __init__(self) -> None:
        self._playwright = None
        self._context: Optional[BrowserContext] = None
        self._started = False
        self._pages: List[Page] = []
        self._page_pool: asyncio.Queue[Page] = asyncio.Queue()
        self._lock = asyncio.Lock()

    @property
    def name(self) -> str:
        return "gemini_browser"

    # -------------------------------------------------------------------------
    # Lifecycle
    # -------------------------------------------------------------------------

    async def start(self) -> None:
        """Start the browser. Must be called before any query."""
        if self._started:
            return
        logger.info("Starting Playwright browser context...")
        self._playwright = await async_playwright().start()
        profile_dir = str(settings.browser_profile_abs_dir)

        import os
        os.makedirs(profile_dir, exist_ok=True)

        self._context = await self._playwright.chromium.launch_persistent_context(
            user_data_dir=profile_dir,
            headless=settings.HEADLESS,
            args=["--disable-blink-features=AutomationControlled"],
        )
        self._started = True
        logger.info("Browser context ready.")

    async def create_worker_page(self) -> Page:
        """Create a new browser tab for a worker."""
        if not self._context:
            raise ProviderError("Browser not started. Call start() first.")
        page = await self._context.new_page()
        # Close any blank default pages
        for p in self._context.pages:
            if p != page and p.url == "about:blank":
                try:
                    await p.close()
                except Exception:
                    pass
        return page

    async def navigate_worker(self, page: Page) -> None:
        """Navigate a page to Gemini and wait for login if required."""
        url = settings.AI_GEMINI_URL
        logger.debug(f"Navigating worker to {url}")
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=120_000)
            await page.wait_for_selector("body", state="visible", timeout=15_000)

            if "accounts.google.com" in page.url or "sign-in" in page.url.lower():
                print("\n*** LOGIN REQUIRED ***")
                print("Please log into your Google account in the browser window.")
                print("The engine will resume once the Gemini chat input is detected...")
                await page.wait_for_url("**/gemini.google.com/**", timeout=300_000)
                await page.get_by_role("textbox").first.wait_for(
                    state="visible", timeout=60_000
                )
                print("\n[OK] Login detected. Resuming...")
        except Exception as e:
            logger.error(f"Navigation failed: {e}")
            raise ProviderError(f"Browser navigation failed: {e}")

    # -------------------------------------------------------------------------
    # AIProvider interface
    # -------------------------------------------------------------------------

    async def _acquire_page(self) -> Page:
        async with self._lock:
            if self._page_pool.empty() and len(self._pages) < settings.WORKER_COUNT:
                page = await self.create_worker_page()
                await self.navigate_worker(page)
                self._pages.append(page)
                return page

        page = await self._page_pool.get()
        try:
            if page.is_closed():
                page = await self.create_worker_page()
                await self.navigate_worker(page)
                for idx, p in enumerate(self._pages):
                    if p.is_closed():
                        self._pages[idx] = page
                        break
                else:
                    self._pages.append(page)
        except Exception:
            page = await self.create_worker_page()
            await self.navigate_worker(page)
            self._pages.append(page)

        return page

    async def _release_page(self, page: Page) -> None:
        self._page_pool.put_nowait(page)

    async def query(self, prompt: str, timeout: float = 90.0) -> str:
        """
        Submit a prompt to Gemini Web UI by acquiring a pooled page tab.
        """
        page = await self._acquire_page()
        try:
            return await self.query_page(page, prompt, timeout)
        finally:
            await self._release_page(page)

    async def query_page(self, page: Page, prompt: str, timeout: float = 90.0) -> str:
        """
        Submit a prompt on a specific page.
        """
        try:
            return await asyncio.wait_for(
                self._do_query(page, prompt),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            raise asyncio.TimeoutError(f"Gemini browser timed out after {timeout}s")
        except (RateLimitError, ProviderError):
            raise
        except Exception as e:
            raise ProviderError(f"Browser query failed: {e}")

    async def _do_query(self, page: Page, prompt: str) -> str:
        # Find and fill the input box
        input_box = None
        for selector_fn in [
            lambda: page.get_by_role("textbox", name="Enter a prompt here"),
            lambda: page.get_by_role("textbox").first,
        ]:
            try:
                box = selector_fn()
                await expect(box).to_be_visible(timeout=5_000)
                input_box = box
                break
            except Exception:
                continue

        if not input_box:
            raise ProviderError("Gemini chat input not found on page.")

        await input_box.fill(prompt)

        # Click Send or press Enter
        send_btn = page.get_by_label("Send message")
        try:
            await expect(send_btn).to_be_visible(timeout=5_000)
            await send_btn.click()
        except Exception:
            await input_box.press("Enter")

        # Wait for generation to complete
        stop_btn = page.get_by_label("Stop response")
        appeared = False
        for _ in range(10):  # Wait up to 5s for stop button to appear
            await asyncio.sleep(0.5)
            if await stop_btn.is_visible():
                appeared = True
                break

        if appeared:
            # Poll until stop button disappears (generation complete)
            start = asyncio.get_event_loop().time()
            while asyncio.get_event_loop().time() - start < settings.REQUEST_TIMEOUT_SECONDS:
                await asyncio.sleep(1)
                if not await stop_btn.is_visible():
                    break
        else:
            # Fallback: text stability check
            prev_len = -1
            stable = 0
            for _ in range(20):
                await asyncio.sleep(3)
                try:
                    cur_len = len(await page.inner_text("body", timeout=5_000))
                    if cur_len == prev_len and cur_len > 0:
                        stable += 1
                        if stable >= 2:
                            break
                    else:
                        stable = 0
                    prev_len = cur_len
                except Exception:
                    break

        # Extract response text
        try:
            articles = await page.get_by_role("article").all()
            if articles:
                return await articles[-1].inner_text()
            return await page.inner_text("body")
        except Exception as e:
            logger.warning(f"Response extraction failed: {e}")
            try:
                return await page.inner_text("body")
            except Exception:
                return ""

    async def health_check(self) -> bool:
        """Check if the browser context is alive."""
        if not self._context or not self._started:
            return False
        try:
            return len(self._context.pages) >= 0  # Any non-exception = alive
        except Exception:
            return False

    async def close(self) -> None:
        """Close browser and Playwright."""
        logger.info("Closing browser...")
        for page in list(self._pages):
            try:
                await page.close()
            except Exception:
                pass
        self._pages.clear()

        while not self._page_pool.empty():
            try:
                self._page_pool.get_nowait()
            except Exception:
                break

        if self._context:
            try:
                await self._context.close()
            except Exception:
                pass
        if self._playwright:
            try:
                await self._playwright.stop()
            except Exception:
                pass
        self._started = False
