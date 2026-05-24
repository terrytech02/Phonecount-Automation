from __future__ import annotations

from datetime import datetime
import re

import components.runtime as runtime
from components.config import SCREENSHOT_DIR
from components.utils import debug_log, ui_log


def wait_until_visible(locator, description: str, timeout: int = runtime.DEFAULT_TIMEOUT_MS):
    """
    Waits for a Playwright locator to become visible.
    Gives a clearer error if the portal does not load the expected element.
    """
    try:
        locator.first.wait_for(state="visible", timeout=timeout)
    except Exception as exc:
        raise Exception(f"Timed out waiting for: {description}") from exc


def wait_until_attached(locator, description: str, timeout: int = runtime.DEFAULT_TIMEOUT_MS):
    """
    Waits for a Playwright locator to exist in the page.
    """
    try:
        locator.first.wait_for(state="attached", timeout=timeout)
    except Exception as exc:
        raise Exception(f"Timed out waiting for: {description}") from exc


def ensure_stock_page(page=None):
    """
    Returns a usable Stock Search page.

    If the original stock page was closed or replaced while Serial Search is open,
    this safely creates/restores the Stock Search tab and brings it back to front.
    """
    candidate = page or runtime.STOCK_PAGE

    try:
        if candidate is not None and not candidate.is_closed():
            runtime.STOCK_PAGE = candidate
            candidate.bring_to_front()
            return candidate
    except Exception:
        pass

    if runtime.BROWSER_CONTEXT is None:
        raise Exception("Browser context is not available, so the Stock Search page cannot be restored.")

    runtime.STOCK_PAGE = runtime.BROWSER_CONTEXT.new_page()
    runtime.STOCK_PAGE.goto(runtime.PORTAL_URL, wait_until="domcontentloaded", timeout=runtime.DEFAULT_TIMEOUT_MS)
    runtime.STOCK_PAGE.bring_to_front()
    return runtime.STOCK_PAGE


def load_stock_search_page(page) -> None:
    page = ensure_stock_page(page)
    """
    Loads the Retail Stock Search page safely.

    If the portal hangs on an infinite load, this stops/reloads and retries.
    """
    last_error = None

    for attempt in range(1, int(runtime.PORTAL_LOAD_RETRIES) + 1):
        try:
            debug_log(f"Loading Retail Stock Search page... attempt {attempt}/{runtime.PORTAL_LOAD_RETRIES}")

            page.goto(runtime.PORTAL_URL, wait_until="domcontentloaded", timeout=runtime.DEFAULT_TIMEOUT_MS)

            page.locator("p.moduletitle", has_text="Stock Searches").wait_for(
                state="attached",
                timeout=runtime.DEFAULT_TIMEOUT_MS,
            )

            debug_log("Retail Stock Search page loaded")
            return

        except Exception as exc:
            last_error = exc
            ui_log(f"Retail portal load attempt {attempt} failed. Retrying...", "WARNING")

            try:
                page.evaluate("window.stop()")
            except Exception:
                pass

            try:
                page.reload(wait_until="domcontentloaded", timeout=runtime.SHORT_TIMEOUT_MS)
            except Exception:
                pass

            page.wait_for_timeout(2000)

    raise Exception(f"Retail portal page kept loading and could not recover: {last_error}")


def detect_login_required(page) -> bool:
    """
    Best-effort check for portal logout/session expiry.
    """
    try:
        page_text = page.locator("body").inner_text(timeout=3000).lower()
        return (
            "login" in page_text
            and ("password" in page_text or "username" in page_text or "email" in page_text)
        )
    except Exception:
        return False


def ensure_logged_in_or_pause(page, spreadsheet) -> None:
    """
    If the Retail portal session expires, pause until the user logs back in.
    """
    if not detect_login_required(page):
        return

    from components.dashboard import set_dashboard_status

    set_dashboard_status(
        spreadsheet,
        "ERROR",
        "Retail portal login required. Log in manually in the browser, then press ENTER in PowerShell."
    )
    ui_log("Retail portal login required. Log in manually, then press ENTER here.", "WARNING")
    input("Retail portal login required. Log in manually, then press ENTER here...")
    load_stock_search_page(page)


def save_error_screenshot(page, label: str = "error") -> str | None:
    """Saves a Playwright screenshot when something fails, without crashing the bot."""
    try:
        if page is None or page.is_closed():
            return None

        folder = SCREENSHOT_DIR
        folder.mkdir(exist_ok=True)
        safe_label = re.sub(r"[^A-Za-z0-9_-]+", "_", str(label)).strip("_") or "error"
        filename = folder / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{safe_label}.png"
        page.screenshot(path=str(filename), full_page=True)
        return str(filename)
    except Exception:
        return None
