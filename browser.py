import asyncio
import os
import traceback
from playwright.async_api import async_playwright, Page, BrowserContext, expect, Error as PlaywrightError
import config

class BrowserManager:
    def __init__(self):
        self.playwright = None
        self.context: BrowserContext = None
        
    def _log(self, message: str):
        if config.DEBUG_MODE:
            safe_msg = message.encode('ascii', 'ignore').decode('ascii')
            print(f"[DEBUG] {safe_msg}")
            
    async def _handle_error(self, page: Page, step_name: str, exception: Exception):
        print(f"\n[ERROR] Browser automation failed during step: '{step_name}'")
        try:
            safe_url = page.url.encode('ascii', 'ignore').decode('ascii')
            safe_title = (await page.title()).encode('ascii', 'ignore').decode('ascii')
            print(f"Current URL: {safe_url}")
            print(f"Page Title: {safe_title}")
        except:
            pass
        print(f"Exact error:\n{traceback.format_exc()}")
        
        try:
            error_dir = os.path.dirname(os.path.abspath(__file__))
            screenshot_path = os.path.join(error_dir, f"error_{step_name}.png")
            html_path = os.path.join(error_dir, f"error_{step_name}.html")
            
            await page.screenshot(path=screenshot_path)
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(await page.content())
                
            print(f"[INFO] Saved screenshot to {screenshot_path}")
            print(f"[INFO] Saved page HTML to {html_path}")
        except Exception as e:
            print(f"[ERROR] Failed to save error screenshot/html: {e}")
            
    async def start(self):
        """Starts Playwright and launches a persistent browser context."""
        self._log("Starting Playwright persistent context (async)...")
        self.playwright = await async_playwright().start()
        
        os.makedirs(config.BROWSER_USER_DATA_DIR, exist_ok=True)
        
        self.context = await self.playwright.chromium.launch_persistent_context(
            user_data_dir=config.BROWSER_USER_DATA_DIR,
            headless=config.HEADLESS,
            args=["--disable-blink-features=AutomationControlled"]
        )
        
    async def create_worker_page(self) -> Page:
        """Creates and returns a new page (tab) for a worker."""
        page = await self.context.new_page()
        # Close default page if it exists and is blank
        for p in self.context.pages:
            if p != page and p.url == "about:blank":
                try:
                    await p.close()
                except:
                    pass
        return page

    async def navigate_and_check_login(self, page: Page):
        """Navigates to the AI URL and waits if login or CAPTCHA is required."""
        try:
            self._log(f"Navigating to {config.AI_URL}")
            await page.goto(config.AI_URL, wait_until="domcontentloaded", timeout=120000)
            
            self._log(f"Current URL: {page.url}")
            self._log(f"Page Title: {await page.title()}")
            
            await page.wait_for_selector("body", state="visible", timeout=15000)
            
            # Check for Google account login page
            if "accounts.google.com" in page.url or "sign-in" in page.url.lower():
                print("\n*** LOGIN REQUIRED ***")
                print("Please log into your Google account in the opened browser window.")
                print("The script will automatically resume once the Gemini chat input is detected...")
                
                try:
                    # Wait up to 5 minutes for login to succeed
                    await page.wait_for_url("**/gemini.google.com/**", timeout=300000)
                    self._log("URL indicates login success, waiting for input box to become ready...")
                    await page.get_by_role("textbox").first.wait_for(state="visible", timeout=60000)
                    print("\n[SUCCESS] Login detected. Resuming automation...")
                except PlaywrightError:
                    print("\n[ERROR] Timed out waiting for login to complete.")
                    raise
            else:
                self._log("Login Status: Appears logged in.")
                
        except Exception as e:
            await self._handle_error(page, "navigate_and_check_login", e)
            raise
            
    async def get_ai_response(self, page: Page, prompt: str) -> str:
        """
        Submits the prompt on the specified page and waits asynchronously for the response.
        """
        try:
            self._log(f"Current URL before prompt: {page.url}")
            
            # Verify chat input exists
            input_box = None
            try:
                input_box = page.get_by_role("textbox", name="Enter a prompt here")
                await expect(input_box).to_be_visible(timeout=5000)
            except:
                try:
                    input_box = page.get_by_role("textbox").first
                    await expect(input_box).to_be_visible(timeout=5000)
                except:
                    raise Exception("Chat input box not found on page.")

            # Fill the prompt
            await input_box.fill(prompt)
            
            # Locate and click send button or press Enter
            send_button = page.get_by_label("Send message")
            try:
                await expect(send_button).to_be_visible(timeout=5000)
                await send_button.click()
            except:
                self._log("Send button not found or not clickable. Pressing Enter...")
                await input_box.press("Enter")
                
            # Wait for generation to finish by checking the "Stop response" button
            self._log("Waiting for generation to finish...")
            
            stop_btn = page.get_by_label("Stop response")
            
            # Wait up to 5 seconds for the stop button to appear
            has_appeared = False
            for _ in range(10):  # 10 * 0.5s = 5s
                await asyncio.sleep(0.5)
                if await stop_btn.is_visible():
                    has_appeared = True
                    self._log("Stop response button appeared. Polling for completion...")
                    break
            
            if has_appeared:
                # Poll every 1 second until the stop button disappears (up to config.REQUEST_TIMEOUT)
                start_time = asyncio.get_event_loop().time()
                timeout = config.REQUEST_TIMEOUT
                while asyncio.get_event_loop().time() - start_time < timeout:
                    await asyncio.sleep(1)
                    if not await stop_btn.is_visible():
                        self._log(f"Stop response button disappeared. Generation complete in {asyncio.get_event_loop().time() - start_time:.1f}s.")
                        break
                else:
                    self._log("Timed out waiting for Stop response button to disappear.")
            else:
                self._log("Stop response button did not appear. Using fallback stability check...")
                # Fallback: stability check
                previous_len = -1
                stable_count = 0
                for _ in range(10):
                    await asyncio.sleep(5)
                    try:
                        current_text = await page.inner_text("body", timeout=5000)
                        current_len = len(current_text)
                        if current_len > 0 and current_len == previous_len:
                            stable_count += 1
                            if stable_count >= 2:
                                break
                        else:
                            stable_count = 0
                        previous_len = current_len
                    except Exception as e:
                        self._log(f"Error checking text stability: {e}")

            # Extract the final response text
            response_text = ""
            try:
                articles = await page.get_by_role("article").all()
                if articles:
                    response_text = await articles[-1].inner_text()
                else:
                    response_text = await page.inner_text("body")
            except Exception as e:
                self._log(f"Error extracting response: {e}")
                try:
                    response_text = await page.inner_text("body")
                except:
                    pass
                    
            self._log(f"Extracted {len(response_text)} characters of response text.")
            return response_text
                
        except Exception as e:
            await self._handle_error(page, "get_ai_response", e)
            return ""
            
    async def stop(self):
        """Closes context and stops Playwright."""
        self._log("Stopping browser (async)...")
        if self.context:
            await self.context.close()
        if self.playwright:
            await self.playwright.stop()
