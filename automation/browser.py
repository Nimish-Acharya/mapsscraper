"""browser.py - starts/stops the Playwright browser and checks the website is reachable."""

import requests                                   # to ask "is the website up?"
from playwright.sync_api import sync_playwright   # Playwright's synchronous (step-by-step) API

import config


class WebsiteUnavailable(Exception):
    """Raised when the destination website cannot be opened at all."""


def website_is_reachable(url=None):
    """Quick check using a plain HTTP request. Returns True/False."""
    try:
        requests.get(url or config.TARGET_URL, timeout=5)   # any answer at all means 'up'
        return True
    except requests.RequestException:
        return False


class BrowserSession:
    """Use with:  with BrowserSession() as page:  ...  (opens and always closes the browser)."""

    def __enter__(self):
        self._playwright = sync_playwright().start()        # start the Playwright engine
        self._browser = self._playwright.chromium.launch(   # open Chromium
            headless=config.HEADLESS, slow_mo=config.SLOW_MO_MS)
        self._context = self._browser.new_context(viewport={"width": 1280, "height": 900})
        self.page = self._context.new_page()                # one browser tab
        self.page.set_default_timeout(config.PAGE_TIMEOUT_MS)
        return self.page

    def __exit__(self, exc_type, exc, traceback):           # runs when the 'with' block ends
        for closer in (self._context.close, self._browser.close, self._playwright.stop):
            try:
                closer()
            except Exception:
                pass                                        # closing problems are not important
        return False                                        # do not hide real errors
