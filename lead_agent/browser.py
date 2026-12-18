"""Headless-browser page retrieval (Playwright) with retries and bot-block detection."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from playwright.sync_api import BrowserContext, Page, Route, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout

log = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
BLOCK_MARKERS = (
    "just a moment", "attention required", "verify you are human", "access denied",
    "captcha", "unusual traffic", "are you a robot", "request blocked",
)
SKIP_RESOURCES = {"image", "media", "font"}  # not needed for text extraction -> faster pages
NO_RETRY_PREFIXES = ("http_404", "http_410", "blocked")

SCROLL_JS = """async () => {
  for (let y = 0; y < document.body.scrollHeight && y < 12000; y += 800) {
    window.scrollTo(0, y);
    await new Promise(r => setTimeout(r, 120));
  }
  window.scrollTo(0, 0);
}"""


@dataclass
class PageResult:
    url: str
    final_url: str = ""
    status: int | None = None
    html: str = ""
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and bool(self.html)


class BrowserSession:
    """Owns one Chromium instance; hands out isolated contexts (one per domain)."""

    def __init__(self, headless: bool = True, timeout_ms: int = 25_000) -> None:
        self.headless = headless
        self.timeout_ms = timeout_ms

    def __enter__(self) -> "BrowserSession":
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=self.headless)
        return self

    def __exit__(self, *exc: object) -> None:
        self._browser.close()
        self._pw.stop()

    def new_context(self) -> BrowserContext:
        ctx = self._browser.new_context(
            user_agent=USER_AGENT, locale="en-US", viewport={"width": 1366, "height": 900}
        )
        ctx.set_default_timeout(self.timeout_ms)
        ctx.route("**/*", self._route)
        return ctx

    @staticmethod
    def _route(route: Route) -> None:
        if route.request.resource_type in SKIP_RESOURCES:
            route.abort()
        else:
            route.continue_()

    def fetch(self, ctx: BrowserContext, url: str, attempts: int = 2) -> PageResult:
        """Fetch a URL. Never raises: failures are returned in PageResult.error."""
        result = PageResult(url=url, error="not attempted")
        for attempt in range(attempts):
            result = self._fetch_once(ctx, url)
            if result.ok or (result.error or "").startswith(NO_RETRY_PREFIXES):
                break
            log.info("retrying %s after '%s'", url, result.error)
            time.sleep(1.5 * (attempt + 1))
        return result

    def _fetch_once(self, ctx: BrowserContext, url: str) -> PageResult:
        page: Page | None = None
        try:
            page = ctx.new_page()
            resp = page.goto(url, wait_until="domcontentloaded")
            status = resp.status if resp else None
            try:  # let JS-rendered content settle, but don't hang on chatty sites
                page.wait_for_load_state("networkidle", timeout=5_000)
            except PlaywrightTimeout:
                pass
            try:
                page.evaluate(SCROLL_JS)  # trigger lazy-loaded sections
            except PlaywrightError:
                pass
            html, title = page.content(), page.title()
            out = PageResult(url=url, final_url=page.url, status=status, html=html)
            probe = f"{title} {html[:3000]}".lower()
            if (status in (403, 429, 503) and any(m in probe for m in BLOCK_MARKERS)) or any(
                m in title.lower() for m in BLOCK_MARKERS
            ):
                out.error = "blocked_by_antibot"
            elif status and status >= 400:
                out.error = f"http_{status}"
            return out
        except PlaywrightTimeout:
            return PageResult(url=url, error="timeout")
        except PlaywrightError as exc:
            return PageResult(url=url, error=f"browser_error: {str(exc).splitlines()[0][:150]}")
        finally:
            if page is not None:
                try:
                    page.close()
                except PlaywrightError:
                    pass
