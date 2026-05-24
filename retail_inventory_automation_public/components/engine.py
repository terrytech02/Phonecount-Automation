"""
Retail Automation Bot - Orchestrator

Important:
- This file is intentionally small.
- Real work lives in components/dashboard.py, store_runner.py, csv_tools.py, etc.
- Do not use the old monolithic engine flow, because that still clicks branch/category dropdowns.
"""

from __future__ import annotations

import argparse
import time

from playwright.sync_api import sync_playwright

import components.runtime as runtime
from components.browser import ensure_stock_page, load_stock_search_page, save_error_screenshot
from components.dashboard import (
    clear_dashboard_top_last_update,
    is_google_sheets_quota_error,
    process_dashboard_controls,
    run_startup_health_check,
    set_current_running_store,
    set_dashboard_status,
    wait_after_google_sheets_quota_error,
    wait_for_dashboard_store_tick,
)
from components.logging_setup import ensure_logging_configured
from components.sheets import (
    ensure_config_tabs_exist,
    ensure_dashboard_grid_size,
    get_gspread_client,
)
from components.store_runner import run_store_generation_with_retries
from components.utils import ui_boot, ui_error, ui_log, ui_ok, ui_section, ui_wait

ensure_logging_configured()


def main() -> None:
    parser = argparse.ArgumentParser(description="Retail Inventory Bot")
    parser.add_argument("--dry-run", action="store_true", help="Run startup checks only and exit")
    parser.add_argument(
        "--sync-categories",
        action="store_true",
        help="Optional: sync portal categories into Category_Config. This opens the category dropdown once.",
    )
    args = parser.parse_args()

    print("")
    print("================================================")
    print("             Retail TOOLS ADDON BOT")
    print("================================================")
    print("")

    ui_boot("Starting system...")

    gc = get_gspread_client()
    spreadsheet = gc.open_by_key(runtime.SPREADSHEET_ID)

    ui_section("Sheets Setup")
    ensure_config_tabs_exist(spreadsheet)
    ensure_dashboard_grid_size(spreadsheet)
    ui_ok("Required config tabs checked")

    run_startup_health_check(spreadsheet)

    if args.dry_run:
        ui_ok("Dry run complete. Startup checks passed.")
        return

    ui_section("Retail Login")

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            str(runtime.USER_DATA_DIR),
            headless=False,
        )
        runtime.BROWSER_CONTEXT = context

        page = context.new_page()
        runtime.STOCK_PAGE = page

        try:
            page.goto(runtime.PORTAL_URL, wait_until="domcontentloaded", timeout=runtime.SHORT_TIMEOUT_MS)
        except Exception:
            # The portal sometimes spins forever. The API export only needs cookies/session.
            pass

        print("")
        input("Log in to your Retail portal manually,\nthen press ENTER once the session is logged in...")

        ui_section("Retail Portal")

        ui_wait("Checking Stock Search session...")
        try:
            load_stock_search_page(page)
        except Exception as exc:
            ui_log(f"Portal page did not fully load, continuing with API session if cookies are valid: {exc}", "WARNING")

        if args.sync_categories:
            from components.categories import auto_append_missing_retail_categories_from_portal

            added_categories, total_categories = auto_append_missing_retail_categories_from_portal(
                spreadsheet,
                page,
            )
            ui_ok(f"Category sync complete ({added_categories} new | {total_categories} total)")
        else:
            ui_ok("Category sync skipped. Using Category_Config for API export.")

        clear_dashboard_top_last_update(spreadsheet)
        set_dashboard_status(spreadsheet, "ONLINE", "Waiting for stores")

        ui_section("System Status")
        ui_ok("System ready")
        ui_wait("Waiting for store selection...")

        while True:
            try:
                if not process_dashboard_controls(page, spreadsheet):
                    time.sleep(0.2)
                    continue

                page = ensure_stock_page(runtime.STOCK_PAGE or page)

                dashboard_info = wait_for_dashboard_store_tick(page, spreadsheet)

                page = ensure_stock_page(page)

                run_store_generation_with_retries(
                    page,
                    spreadsheet,
                    dashboard_info,
                )

            except KeyboardInterrupt:
                set_dashboard_status(spreadsheet, "OFFLINE", "Script stopped")
                ui_error("Bot stopped safely.")
                break

            except Exception as exc:
                if is_google_sheets_quota_error(exc):
                    wait_after_google_sheets_quota_error(spreadsheet, exc)

                else:
                    screenshot_path = save_error_screenshot(page, "store_generation_failed")
                    error_message = str(exc)
                    if screenshot_path:
                        error_message = f"{error_message} | Screenshot: {screenshot_path}"
                    set_dashboard_status(spreadsheet, "ERROR", error_message)
                    set_current_running_store(None)
                    ui_error(f"Store generation failed: {error_message}")

                try:
                    load_stock_search_page(page)
                    time.sleep(0.5)

                except Exception as refresh_error:
                    ui_error(f"Could not refresh page after error: {refresh_error}")

                time.sleep(runtime.POLL_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        try:
            gc = get_gspread_client()
            spreadsheet = gc.open_by_key(runtime.SPREADSHEET_ID)
            set_dashboard_status(spreadsheet, "ERROR", str(exc))
        except Exception:
            pass

        ui_log(f"Fatal error: {exc}", "ERROR")
        raise
