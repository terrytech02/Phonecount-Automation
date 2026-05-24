from __future__ import annotations

import logging
import math
import time
from datetime import datetime

import components.runtime as runtime
from components.sheets import (
    find_dashboard_worksheet,
    find_worksheet_by_possible_names,
    get_store_config_for_selected,
    get_store_configs,
    ws_batch_update,
    ws_get,
    ws_get_all_values,
    ws_update,
)
from components.utils import col_to_a1, normalize_tab_name, ui_log, ui_ok, ui_section, ui_wait, debug_log


def detect_dashboard_layout(dashboard_ws, values: list | None = None) -> dict:
    """
    Detects the Dashboard store list by finding known store names directly.
    This does not require a STORES or CURRENT STORE header.
    """
    if values is None:
        values = ws_get_all_values(dashboard_ws)

    known_store_names = {
        "STORE_A",
        "STORE_B",
        "STORE_C",
    }

    found_rows = []

    for r_idx, row in enumerate(values, start=1):
        for c_idx, cell in enumerate(row, start=1):
            clean = str(cell).strip().upper()

            if clean in known_store_names:
                found_rows.append((r_idx, c_idx, clean))

    if not found_rows:
        raise Exception("Could not find the store list on the Dashboard sheet.")

    first_store_row, store_col, _ = found_rows[0]
    stores_row = first_store_row - 1
    checkbox_col = store_col - 1

    if checkbox_col < 1:
        raise Exception("Could not detect checkbox column. It should be directly left of store names.")

    generated_col = max(1, checkbox_col - 1)

    return {
        "values": values,
        "stores_row": stores_row,
        "checkbox_col": checkbox_col,
        "store_col": store_col,
        "generated_col": generated_col,
    }


def get_cached_dashboard_values(dashboard_ws) -> list:
    now = time.time()

    if (
        runtime._CACHED_DASHBOARD_VALUES is not None
        and now - runtime._CACHED_DASHBOARD_VALUES_TIME < runtime.DASHBOARD_VALUES_CACHE_SECONDS
    ):
        return runtime._CACHED_DASHBOARD_VALUES

    values = ws_get_all_values(dashboard_ws)
    runtime._CACHED_DASHBOARD_VALUES = values
    runtime._CACHED_DASHBOARD_VALUES_TIME = now
    return values


def update_dashboard_config_display(spreadsheet) -> None:
    """
    Writes the ALL/default Store_Config cooldown/window into E12/E13.
    Avoids frequent writes by caching the last signature.
    """
    try:
        get_store_configs(spreadsheet)
        defaults = runtime._CACHED_STORE_DEFAULTS or {"cooldown_minutes": 0, "run_window": None}

        cooldown_minutes = defaults.get("cooldown_minutes", 0) or 0
        run_window = defaults.get("run_window") or "ALL"

        line_cooldown = f"Cooldown: {cooldown_minutes} min"
        line_window = f"Window: {run_window}"

        signature = (line_cooldown, line_window)
        now = time.time()

        if (
            runtime._LAST_CONFIG_DISPLAY_SIGNATURE == signature
            and now - runtime._LAST_CONFIG_DISPLAY_WRITE_TIME < runtime.CONFIG_DISPLAY_MIN_REPEAT_SECONDS
        ):
            return

        dashboard_ws = find_dashboard_worksheet(spreadsheet)
        ws_batch_update(dashboard_ws, [
            {"range": "E12", "values": [[line_cooldown]]},
            {"range": "E13", "values": [[line_window]]},
        ])

        runtime._LAST_CONFIG_DISPLAY_SIGNATURE = signature
        runtime._LAST_CONFIG_DISPLAY_WRITE_TIME = now
    except Exception as exc:
        logging.warning(f"Could not update dashboard config display: {exc}")


def is_within_run_window(run_window: str | None) -> bool:
    if not run_window:
        return True

    clean = str(run_window).strip().upper()

    if clean in {"ALL", "ANY", "ALWAYS", "TRUE"}:
        return True

    clean = clean.replace("–", "-").replace("—", "-").replace(" TO ", "-")

    if "-" not in clean:
        return True

    try:
        start_raw, end_raw = [part.strip() for part in clean.split("-", 1)]

        def to_minutes(value: str) -> int:
            parts = value.split(":")
            hours = int(parts[0])
            minutes = int(parts[1]) if len(parts) > 1 else 0
            return hours * 60 + minutes

        start_minutes = to_minutes(start_raw)
        end_minutes = to_minutes(end_raw)
        now = datetime.now()
        now_minutes = now.hour * 60 + now.minute

        if start_minutes == end_minutes:
            return True

        if start_minutes < end_minutes:
            return start_minutes <= now_minutes <= end_minutes

        return now_minutes >= start_minutes or now_minutes <= end_minutes
    except Exception:
        return True


def get_dashboard_store_to_run(spreadsheet, dashboard_ws=None, layout=None):
    dashboard_ws = dashboard_ws or find_dashboard_worksheet(spreadsheet)
    layout = layout or detect_dashboard_layout(dashboard_ws)

    suppress_duplicate_running_ticks(dashboard_ws, layout)

    values = layout["values"]
    checkbox_col = layout["checkbox_col"]
    store_col = layout["store_col"]
    generated_col = layout["generated_col"]
    stores_row = layout["stores_row"]

    checked_stores = []

    for row_number, row in enumerate(values, start=1):
        if row_number <= stores_row or len(row) < store_col:
            continue

        checkbox_value = str(row[checkbox_col - 1]).strip().upper() if len(row) >= checkbox_col else ""
        store_name = str(row[store_col - 1]).strip()

        if not store_name or store_name.upper() in {"STORE", "STORES", "CURRENT STORE"}:
            continue

        if checkbox_value in {"TRUE", "YES", "Y", "1", "✓", "☑"}:
            store_config = get_store_config_for_selected(spreadsheet, store_name)
            run_window = store_config.get("run_window")

            if run_window and not is_within_run_window(run_window):
                safe_untick_store(dashboard_ws, row_number, checkbox_col)
                ui_log(f"{store_name} skipped: outside run window ({run_window}).", "WARNING")
                update_dashboard_detail(
                    spreadsheet,
                    f"{store_name} skipped: outside run window ({run_window}).",
                    "ONLINE",
                )
                continue

            cooldown_minutes = store_config.get("cooldown_minutes", 0) or 0

            if cooldown_minutes and len(row) >= generated_col:
                last_generated_raw = str(row[generated_col - 1]).strip()

                if last_generated_raw:
                    try:
                        last_generated = datetime.strptime(last_generated_raw, "%d/%m/%Y %H:%M:%S")
                        minutes_since = (datetime.now() - last_generated).total_seconds() / 60

                        if minutes_since < cooldown_minutes:
                            remaining_seconds = max(
                                0,
                                int(math.ceil((cooldown_minutes - minutes_since) * 60)),
                            )
                            if remaining_seconds >= 60:
                                remaining_text = f"{math.ceil(remaining_seconds / 60)}m remaining"
                            else:
                                remaining_text = f"{remaining_seconds}s remaining"
                            safe_untick_store(dashboard_ws, row_number, checkbox_col)
                            ui_log(
                                f"{store_name} skipped: cooldown {cooldown_minutes}m ({remaining_text}).",
                                "WARNING",
                            )
                            update_dashboard_detail(
                                spreadsheet,
                                f"{store_name} skipped: cooldown {cooldown_minutes}m ({remaining_text}).",
                                "ONLINE",
                            )
                            continue
                    except Exception:
                        pass

            if is_store_currently_running(store_name):
                safe_untick_store(dashboard_ws, row_number, checkbox_col)
                continue

            if was_store_completed_recently(store_name):
                safe_untick_store(dashboard_ws, row_number, checkbox_col)
                continue

            checked_stores.append((dashboard_ws, row_number, store_name, checkbox_col, generated_col))

    if checked_stores:
        selected = checked_stores[0]
        selected_store = selected[2]

        # Queue display is intentionally not refreshed here in low-quota mode.
        # The store will still run in the correct order, and this avoids extra Sheets writes.

        if len(checked_stores) > 1:
            store_names = [item[2] for item in checked_stores]
            ui_log(
                f"Multiple stores are ticked: {', '.join(store_names)}. "
                f"Running only {selected_store} first.",
                "WARNING"
            )

        return selected

    return dashboard_ws, None, None, checkbox_col, generated_col


def wait_for_dashboard_store_tick(page, spreadsheet):
    if not runtime._WAITING_FOR_STORE_LOGGED:
        ui_log("Waiting for store selection...", "WAIT")
        runtime._WAITING_FOR_STORE_LOGGED = True

    while True:
        try:
            if not process_dashboard_controls(page, spreadsheet):
                time.sleep(0.2)
                continue

            dashboard_ws = find_dashboard_worksheet(spreadsheet)
            values = get_cached_dashboard_values(dashboard_ws)
            layout_info = detect_dashboard_layout(dashboard_ws, values)

            # Do not refresh the queue display on every poll; it causes Google Sheets 429s.
            dashboard_ws, dashboard_row, selected_store, checkbox_col, generated_col = get_dashboard_store_to_run(
                spreadsheet,
                dashboard_ws=dashboard_ws,
                layout=layout_info,
            )

            if selected_store:
                ui_log(f"Store selected: {selected_store}", "STORE")
                return dashboard_ws, dashboard_row, selected_store, checkbox_col, generated_col

            time.sleep(runtime.POLL_SECONDS)

        except Exception as exc:
            if 'is_google_sheets_quota_error' in globals() and is_google_sheets_quota_error(exc):
                wait_after_google_sheets_quota_error(spreadsheet, exc)
            else:
                raise


def mark_dashboard_generated(dashboard_ws, row_number: int, checkbox_col: int, generated_col: int) -> None:
    generated_time = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    ws_batch_update(dashboard_ws, [
        {
            "range": f"{col_to_a1(checkbox_col)}{row_number}",
            "values": [[False]],
        },
        {
            "range": f"{col_to_a1(generated_col)}{row_number}",
            "values": [[generated_time]],
        },
    ])

    debug_log(f"Dashboard updated: unticked store and added timestamp {generated_time}")


def set_dashboard_status(spreadsheet, status: str = "ONLINE", message: str = "Waiting for stores") -> None:
    """
    Updates the dashboard status box and the B11:E11 progress/detail box.

    B4 shows the small ONLINE/RUNNING/ERROR indicator.
    B11:E11 shows the current inventory-count generation progress message.
    """
    try:
        dashboard_ws = find_dashboard_worksheet(spreadsheet)

        status = str(status).upper().strip()
        message = str(message or "")

        status_labels = {
            "ONLINE": "🟩 ONLINE",
            "RUNNING": "🟨 RUNNING",
            "RESTARTING": "🟦 RESTARTING",
            "ERROR": "🟧 ERROR",
            "OFFLINE": "🟥 OFFLINE",
        }

        label = status_labels.get(status, status_labels["ONLINE"])

        signature = (status, label, message)
        now = time.time()

        # Skip only exact duplicate writes for a short time.
        # Different progress messages still write to B11:E11.
        if (
            runtime._LAST_DASHBOARD_STATUS_SIGNATURE == signature
            and now - runtime._LAST_DASHBOARD_STATUS_WRITE_TIME < runtime.DASHBOARD_STATUS_MIN_REPEAT_SECONDS
        ):
            return

        ws_batch_update(dashboard_ws, [
            {"range": runtime.STATUS_CELL, "values": [[label]]},
            {"range": runtime.DASHBOARD_DETAIL_RANGE, "values": [[message]]},
        ])

        runtime._LAST_DASHBOARD_STATUS_SIGNATURE = signature
        runtime._LAST_DASHBOARD_STATUS_WRITE_TIME = now

    except Exception as exc:
        logging.warning(f"Could not update dashboard status/progress: {exc}")


def clear_dashboard_top_last_update(spreadsheet) -> None:
    """No-op in low-quota mode. Older versions cleared C3, but this extra write is not needed."""
    return


def update_dashboard_detail(spreadsheet, message: str, status: str = "RUNNING") -> None:
    """
    Writes live inventory-count progress into B11:E11.

    This used to skip RUNNING messages in LOW_QUOTA_MODE, which is why the
    progress box stayed stuck on "Startup check passed".
    """
    try:
        set_dashboard_status(spreadsheet, status, message)
    except Exception as exc:
        logging.warning(f"Could not update dashboard progress detail: {exc}")


def validate_config_tabs(spreadsheet) -> None:
    """
    Lightweight manager-friendly validation for config tabs.
    Warns about common mistakes without blocking the bot.
    """
    try:
        category_ws = find_worksheet_by_possible_names(
            spreadsheet,
            [runtime.CATEGORY_CONFIG_WORKSHEET_NAME, "Category Config", "CategoryConfig"]
        )

        if category_ws:
            rows = category_ws.get_all_values()[1:]
            blank_rows = 0
            duplicate_rows = set()
            seen_rows = set()

            for row in rows:
                product = str(row[0]).strip() if len(row) >= 1 else ""
                category = str(row[1]).strip() if len(row) >= 2 else ""
                sub_category = str(row[2]).strip() if len(row) >= 3 else ""

                if not product and not category and not sub_category:
                    continue

                if not product or (not category and not sub_category):
                    blank_rows += 1
                    continue

                for category_value in [category, sub_category]:
                    category_value = str(category_value).strip()

                    if not category_value:
                        continue

                    key = (product.upper(), category_value.upper())

                    if key in seen_rows:
                        duplicate_rows.add(key)

                    seen_rows.add(key)

            warnings = []

            if blank_rows:
                warnings.append(f"{blank_rows} incomplete Category_Config row(s)")

            if duplicate_rows:
                warnings.append(f"{len(duplicate_rows)} duplicate Category_Config mapping(s)")

            if warnings:
                ui_log("Config warning: " + "; ".join(warnings), "WARNING")

    except Exception as exc:
        ui_log(f"Config validation skipped: {exc}", "WARNING")


def run_startup_health_check(spreadsheet) -> None:
    """
    Runs a clean startup/pre-flight check before the Retail login step.
    Checks required sheets, dashboard layout, config tabs, and write access.
    """
    ui_section("Startup Check")
    ui_wait("Running startup health check...")

    try:
        dashboard_ws = find_dashboard_worksheet(spreadsheet)
        detect_dashboard_layout(dashboard_ws)
        ui_ok("Dashboard detected")
        ui_ok("Dashboard layout verified")
    except Exception as exc:
        raise Exception(f"Startup check failed: Dashboard issue - {exc}") from exc

    required_tabs = [
        runtime.STORES_CONFIG_WORKSHEET_NAME,
        runtime.CATEGORY_CONFIG_WORKSHEET_NAME,
    ]

    missing_tabs = []

    for tab_name in required_tabs:
        ws = find_worksheet_by_possible_names(spreadsheet, [tab_name])
        if ws is None:
            missing_tabs.append(tab_name)
        else:
            ui_ok(f"{tab_name} verified")

    if missing_tabs:
        raise Exception(f"Startup check failed. Missing tabs: {', '.join(missing_tabs)}")

    try:
        validate_config_tabs(spreadsheet)
        ui_ok("Config validation complete")
    except Exception as exc:
        raise Exception(f"Startup check failed: Config validation issue - {exc}") from exc

    try:
        ws_update(dashboard_ws, values=[["Startup check passed"]], range_name=runtime.DASHBOARD_DETAIL_RANGE)
        ui_ok("Google Sheets write access verified")
    except Exception as exc:
        raise Exception(f"Startup check failed: Could not write to Dashboard - {exc}") from exc

    try:
        update_dashboard_config_display(spreadsheet)
    except Exception:
        pass

    ui_ok("Startup health check passed")


def protect_dashboard_status_cells(spreadsheet) -> None:
    """
    Placeholder for protection-friendly behaviour.
    Google protected ranges can vary by account permissions, so this bot avoids hard-locking cells.
    Instead, it keeps rewriting the status cells safely.
    """
    return


def update_dashboard_queue_status(dashboard_ws, layout_info, running_store: str | None = None) -> None:
    """
    Updates queue display beside stores using one batched write and skips repeats.
    This is much lighter on the Google Sheets API than updating cells one-by-one
    every polling loop.
    """
    try:
        values = layout_info["values"]
        stores_row = layout_info["stores_row"]
        checkbox_col = layout_info["checkbox_col"]
        store_col = layout_info["store_col"]

        checked_rows = []
        running_key = normalize_tab_name(running_store) if running_store else runtime._CURRENT_RUNNING_STORE

        for row_idx in range(stores_row + 1, len(values) + 1):
            row = values[row_idx - 1]

            store_name = ""
            if len(row) >= store_col:
                store_name = str(row[store_col - 1]).strip()

            checkbox_value = ""
            if len(row) >= checkbox_col:
                checkbox_value = str(row[checkbox_col - 1]).strip().upper()

            if not store_name:
                continue

            if checkbox_value in {"TRUE", "YES", "Y", "1", "✓", "☑"}:
                checked_rows.append((row_idx, store_name))

        queue_values_by_row = {row_num: "" for row_num in range(5, 10)}

        queue_number = 1
        for row_idx, store_name in checked_rows:
            if running_key and normalize_tab_name(store_name) == running_key:
                status_text = "RUNNING"
            else:
                status_text = f"QUEUE {queue_number}"
                queue_number += 1

            queue_values_by_row[row_idx] = status_text

        signature = tuple(sorted(queue_values_by_row.items()))
        now = time.time()

        if signature == runtime._LAST_QUEUE_STATUS_SIGNATURE:
            return

        if runtime.LOW_QUOTA_MODE and now - runtime._LAST_QUEUE_STATUS_WRITE_TIME < runtime.QUEUE_STATUS_MIN_WRITE_SECONDS:
            debug_log("Skipped queue display update to save Google Sheets quota.")
            return

        updates = [
            {
                "range": f"B{row_num}",
                "values": [[status_text]],
            }
            for row_num, status_text in sorted(queue_values_by_row.items())
        ]

        if updates:
            ws_batch_update(dashboard_ws, updates)

        runtime._LAST_QUEUE_STATUS_SIGNATURE = signature
        runtime._LAST_QUEUE_STATUS_WRITE_TIME = now

    except Exception as exc:
        logging.warning(f"Could not update queue display: {exc}")


def set_current_running_store(store_name: str | None) -> None:
    runtime._CURRENT_RUNNING_STORE = normalize_tab_name(store_name) if store_name else None


def is_store_currently_running(store_name: str) -> bool:
    return runtime._CURRENT_RUNNING_STORE == normalize_tab_name(store_name)


def mark_store_completed_recently(store_name: str) -> None:
    try:
        runtime._COMPLETED_STORE_COOLDOWN[normalize_tab_name(store_name)] = time.time()
    except Exception:
        pass


def was_store_completed_recently(store_name: str, cooldown_seconds: int = 20) -> bool:
    try:
        key = normalize_tab_name(store_name)
        completed_at = runtime._COMPLETED_STORE_COOLDOWN.get(key)

        if not completed_at:
            return False

        return time.time() - completed_at < cooldown_seconds
    except Exception:
        return False


def safe_untick_store(dashboard_ws, row_number: int, checkbox_col: int) -> None:
    """
    Unticks a store checkbox safely.
    """
    try:
        ws_update(
            dashboard_ws,
            values=[[False]],
            range_name=f"{col_to_a1(checkbox_col)}{row_number}",
        )
    except Exception as exc:
        logging.warning(f"Could not untick store checkbox safely: {exc}")


def suppress_duplicate_running_ticks(dashboard_ws, layout_info) -> None:
    """
    If the currently running store is ticked again, untick it so it cannot restart.
    """
    try:
        if not runtime._CURRENT_RUNNING_STORE:
            return

        values = layout_info["values"]
        checkbox_col = layout_info["checkbox_col"]
        store_col = layout_info["store_col"]
        stores_row = layout_info["stores_row"]

        for row_number, row in enumerate(values, start=1):
            if row_number <= stores_row:
                continue

            if len(row) < store_col:
                continue

            store_name = str(row[store_col - 1]).strip()
            checkbox_value = str(row[checkbox_col - 1]).strip().upper() if len(row) >= checkbox_col else ""

            if not store_name:
                continue

            if (
                normalize_tab_name(store_name) == runtime._CURRENT_RUNNING_STORE
                and checkbox_value in {"TRUE", "YES", "Y", "1", "✓", "☑"}
            ):
                safe_untick_store(dashboard_ws, row_number, checkbox_col)

    except Exception as exc:
        logging.warning(f"Could not suppress duplicate running tick: {exc}")


def read_dashboard_control_cells(ws) -> dict:
    try:
        values = ws_get(ws, f"{runtime.RESTART_BOT_CELL}:{runtime.CLEAR_QUEUE_CELL}")

        restart_value = ""
        clear_value = ""

        if values and len(values) >= 1 and len(values[0]) >= 1:
            restart_value = str(values[0][0]).strip().upper()

        if values and len(values) >= 2 and len(values[1]) >= 1:
            clear_value = str(values[1][0]).strip().upper()

        return {
            "restart": restart_value in {"TRUE", "YES", "Y", "1", "✓", "☑"},
            "clear_queue": clear_value in {"TRUE", "YES", "Y", "1", "✓", "☑"},
        }
    except Exception:
        return {"restart": False, "clear_queue": False}


def untick_dashboard_checkbox(ws, cell_name: str) -> None:
    try:
        ws_update(ws, values=[[False]], range_name=cell_name)
    except Exception:
        pass


def clear_queued_store_checkboxes(spreadsheet, keep_running: bool = True) -> int:
    """
    Clears queued store checkboxes while optionally keeping the currently running store ticked.
    Returns the number of cleared queued stores.
    """
    dashboard_ws = find_dashboard_worksheet(spreadsheet)
    layout = detect_dashboard_layout(dashboard_ws)

    values = layout["values"]
    stores_row = layout["stores_row"]
    checkbox_col = layout["checkbox_col"]
    store_col = layout["store_col"]

    updates = []

    for row_number, row in enumerate(values, start=1):
        if row_number <= stores_row:
            continue

        store_name = str(row[store_col - 1]).strip() if len(row) >= store_col else ""
        checkbox_value = str(row[checkbox_col - 1]).strip().upper() if len(row) >= checkbox_col else ""

        if checkbox_value not in {"TRUE", "YES", "Y", "1", "✓", "☑"}:
            continue

        if keep_running and is_store_currently_running(store_name):
            continue

        updates.append({
            "range": f"{col_to_a1(checkbox_col)}{row_number}",
            "values": [[False]]
        })

    if updates:
        ws_batch_update(dashboard_ws, updates)

    try:
        layout = detect_dashboard_layout(dashboard_ws)
        update_dashboard_queue_status(dashboard_ws, layout)
    except Exception:
        pass

    return len(updates)


def restart_bot_session(page, spreadsheet):
    """
    Safe full session reset.

    Keeps the browser/login session alive, but refreshes the bot pages/state:
    - clears running-store memory
    - reloads Stock Search tab
    - keeps queued stores ticked
    """
    ui_log("Restart requested: resetting browser tabs and bot state...", "WARNING")
    set_dashboard_status(spreadsheet, "RESTARTING", "Restarting bot session. Queue will be kept.")

    runtime._CURRENT_RUNNING_STORE = None

    if runtime.BROWSER_CONTEXT is None:
        raise Exception("Browser context is not available, so restart cannot rebuild pages.")

    try:
        if runtime.STOCK_PAGE is None or runtime.STOCK_PAGE.is_closed():
            runtime.STOCK_PAGE = runtime.BROWSER_CONTEXT.new_page()

        runtime.STOCK_PAGE.bring_to_front()
        runtime.STOCK_PAGE.goto(runtime.PORTAL_URL, wait_until="domcontentloaded", timeout=runtime.DEFAULT_TIMEOUT_MS)
        from components.browser import load_stock_search_page
        load_stock_search_page(runtime.STOCK_PAGE)

    except Exception as exc:
        raise Exception(f"Could not restart Stock Search tab: {exc}") from exc

    try:
        dashboard_ws = find_dashboard_worksheet(spreadsheet)
        layout = detect_dashboard_layout(dashboard_ws)
        update_dashboard_queue_status(dashboard_ws, layout)
    except Exception:
        pass

    set_dashboard_status(spreadsheet, "ONLINE", "Bot session restarted. Waiting for stores.")
    ui_log("Bot session restarted successfully.", "SUCCESS")
    return runtime.STOCK_PAGE


def process_dashboard_controls(page, spreadsheet) -> bool:
    """
    Processes manager controls from the Dashboard.

    D12 = Restart Bot

    D13 = Clear Queue

    Returns False if the bot should stop.
    """
    dashboard_ws = find_dashboard_worksheet(spreadsheet)

    controls = read_dashboard_control_cells(dashboard_ws)

    if controls.get("restart"):
        untick_dashboard_checkbox(dashboard_ws, runtime.RESTART_BOT_CELL)

        try:
            restart_bot_session(page, spreadsheet)
        except Exception as exc:
            set_dashboard_status(spreadsheet, "ERROR", f"Restart failed: {exc}")
            ui_log(f"Restart failed: {exc}", "ERROR")

        # Restart takes priority over any other command.
        return False

    if controls.get("clear_queue"):
        cleared = clear_queued_store_checkboxes(spreadsheet, keep_running=True)

        if cleared > 0:
            message = f"Clear queue requested. Cleared {cleared} queued store(s)."
            ui_log(message, "WARNING")
        else:
            message = "No queued stores to clear."
            ui_log(message, "INFO")

        set_dashboard_status(spreadsheet, "ONLINE", message)

        untick_dashboard_checkbox(dashboard_ws, runtime.CLEAR_QUEUE_CELL)

    return True


def dashboard_control_checkpoint(page, spreadsheet) -> bool:
    """
    Checks dashboard control buttons between major bot steps.
    This lets Restart Bot and Clear Queue respond
    during longer inventory-count runs without interrupting a click/download mid-action.
    """
    return process_dashboard_controls(page, spreadsheet)


def is_google_sheets_quota_error(exc: Exception) -> bool:
    text_value = str(exc).lower()
    return (
        "quota exceeded" in text_value
        or "read requests per minute" in text_value
        or "[429]" in text_value
        or "resource has been exhausted" in text_value
    )


def wait_after_google_sheets_quota_error(spreadsheet, exc: Exception) -> None:
    """
    Prevents the script from repeatedly hitting Google Sheets after a 429 quota error.
    """
    quota_message = (
        f"Google Sheets quota hit. "
        f"Waiting {runtime.SHEETS_QUOTA_COOLDOWN_SECONDS} seconds before retrying..."
    )

    # Do not try to write the quota warning back to Google Sheets, because that can
    # immediately trigger another write-quota error. Keep it in the console/log file.
    ui_log(quota_message, "WARNING")
    time.sleep(runtime.SHEETS_QUOTA_COOLDOWN_SECONDS)
    ui_log("Google Sheets cooldown finished. Continuing...", "SUCCESS")
