from __future__ import annotations

import time

import components.runtime as runtime
from components.browser import ensure_logged_in_or_pause, ensure_stock_page, load_stock_search_page
from components.categories import get_category_config, get_retail_categories_for_store_sheet, select_categories
from components.csv_tools import (
    clean_csv_for_products,
    delete_csv_files_after_success,
    get_category_ids_from_config,
    search_and_download_csv,
    search_and_download_csv_direct_api,
    update_google_sheet_from_csv,
)
from components.dashboard import (
    dashboard_control_checkpoint,
    mark_dashboard_generated,
    mark_store_completed_recently,
    set_current_running_store,
    set_dashboard_status,
    update_dashboard_detail,
    is_google_sheets_quota_error,
)
from components.sheets import get_store_config_for_selected
from components.utils import debug_log, safe_filename_store, ui_log


PRODUCT_NAMES = []  # Deprecated: inventory-count names now come only from Category_Config column A.


def run_store_generation(page, spreadsheet, dashboard_info) -> None:
    page = ensure_stock_page(page)
    run_started_at = time.time()
    dashboard_ws, dashboard_row, selected_store, checkbox_col, generated_col = dashboard_info
    set_current_running_store(selected_store)

    store_config = get_store_config_for_selected(spreadsheet, selected_store)
    category_config = get_category_config(spreadsheet)

    retail_branch_name = store_config["retail_branch"]
    target_sheet_tab = store_config["sheet_tab"]

    csv_filename = safe_filename_store(selected_store)
    cleaned_csv = safe_filename_store(selected_store).replace(".csv", "_cleaned.csv")

    set_dashboard_status(spreadsheet, "RUNNING", f"Generating {selected_store}")
    ui_log(f"{selected_store} started", "STORE")
    debug_log(f"Retail branch: {retail_branch_name} | Sheet tab: {target_sheet_tab}")
    debug_log(f"Creating CSV: {csv_filename}")

    load_stock_search_page(page)
    if not dashboard_control_checkpoint(page, spreadsheet):
        return

    update_dashboard_detail(spreadsheet, f"Preparing direct API export for {selected_store}")
    ensure_logged_in_or_pause(page, spreadsheet)
    from components.portal import get_exact_retail_branch_for_store, select_branch_by_store_name

    exact_branch = get_exact_retail_branch_for_store(retail_branch_name)
    branch_id = exact_branch["value"]

    categories = get_retail_categories_for_store_sheet(
        spreadsheet,
        target_sheet_tab,
        category_config,
        PRODUCT_NAMES,
    )
    if not dashboard_control_checkpoint(page, spreadsheet):
        return

    update_dashboard_detail(spreadsheet, f"Exporting CSV via direct API for {selected_store}")

    try:
        category_ids = get_category_ids_from_config(spreadsheet, categories)
        search_and_download_csv_direct_api(
            page=page,
            csv_filename=csv_filename,
            categories=categories,
            branch_id=branch_id,
            category_ids=category_ids,
        )
    except Exception as exc:
        if not getattr(runtime, "ALLOW_BROWSER_CLICK_FALLBACK", False):
            raise Exception(
                "Direct API export failed and browser-click fallback is disabled. "
                "This prevents the bot from clicking branch/category dropdowns. "
                "Check Category_Config column C has Retail category IDs for every selected category. "
                f"Original API error: {exc}"
            ) from exc

        ui_log(f"Direct API full export failed, using browser fallback: {exc}", "WARNING")

        update_dashboard_detail(spreadsheet, f"Fallback: selecting branch for {selected_store}")
        select_branch_by_store_name(page, retail_branch_name)
        if not dashboard_control_checkpoint(page, spreadsheet):
            return

        update_dashboard_detail(spreadsheet, f"Fallback: selecting {len(categories)} categories for {selected_store}")
        select_categories(page, categories)
        if not dashboard_control_checkpoint(page, spreadsheet):
            return

        update_dashboard_detail(spreadsheet, f"Fallback: exporting CSV for {selected_store}")
        search_and_download_csv(page, csv_filename)

    if not dashboard_control_checkpoint(page, spreadsheet):
        return

    update_dashboard_detail(spreadsheet, f"Cleaning CSV for {selected_store}")
    clean_csv_for_products(csv_filename, cleaned_csv)
    if not dashboard_control_checkpoint(page, spreadsheet):
        return

    update_dashboard_detail(spreadsheet, f"Updating sheet for {selected_store}")
    rows_updated = update_google_sheet_from_csv(
        spreadsheet=spreadsheet,
        csv_path=cleaned_csv,
        selected_store=target_sheet_tab,
        fallback_product_names=PRODUCT_NAMES,
        configured_group_map=category_config["group_map"],
    )
    if not dashboard_control_checkpoint(page, spreadsheet):
        return

    mark_dashboard_generated(dashboard_ws, dashboard_row, checkbox_col, generated_col)
    mark_store_completed_recently(selected_store)
    set_current_running_store(None)

    delete_csv_files_after_success(csv_filename, cleaned_csv)

    runtime_seconds = int(time.time() - run_started_at)
    runtime_text = f"{runtime_seconds // 60}m {runtime_seconds % 60}s"
    set_dashboard_status(spreadsheet, "ONLINE", f"Completed {selected_store} in {runtime_text}. Waiting for next store.")

    ui_log(f"{selected_store} completed | {rows_updated} rows updated | {runtime_text}", "SUCCESS")

    load_stock_search_page(page)


def run_store_generation_with_retries(page, spreadsheet, dashboard_info) -> None:
    page = ensure_stock_page(page)
    last_error = None
    selected_store = dashboard_info[2]

    for attempt in range(1, runtime.STORE_RUN_RETRIES + 1):
        try:
            if attempt > 1:
                update_dashboard_detail(
                    spreadsheet,
                    f"Retrying {selected_store} - attempt {attempt}/{runtime.STORE_RUN_RETRIES}",
                    "RUNNING"
                )
                ui_log(f"Retrying {selected_store} - attempt {attempt}/{runtime.STORE_RUN_RETRIES}", "WARNING")
                load_stock_search_page(page)

            run_store_generation(page, spreadsheet, dashboard_info)
            return

        except Exception as exc:
            last_error = exc

            if is_google_sheets_quota_error(exc):
                raise

            if attempt < runtime.STORE_RUN_RETRIES:
                continue

    raise last_error
