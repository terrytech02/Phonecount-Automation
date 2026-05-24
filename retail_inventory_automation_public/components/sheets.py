from __future__ import annotations

import logging
import os
import pickle
import time
from random import random
from collections import Counter

import gspread
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request

import components.runtime as runtime
from components.utils import debug_log, normalize_tab_name, ui_log


def is_google_sheets_quota_error(exc: Exception) -> bool:
    text_value = str(exc).lower()
    return (
        "quota exceeded" in text_value
        or "read requests per minute" in text_value
        or "[429]" in text_value
        or "resource has been exhausted" in text_value
    )


def with_sheets_backoff(operation, *args, **kwargs):
    attempts = 4
    delay = 2

    for attempt in range(1, attempts + 1):
        try:
            return operation(*args, **kwargs)
        except Exception as exc:
            if not is_google_sheets_quota_error(exc) or attempt == attempts:
                raise

            time.sleep(delay + random())
            delay *= 2


def ws_get_all_values(ws):
    return with_sheets_backoff(ws.get_all_values)


def ws_get(ws, range_name: str):
    return with_sheets_backoff(ws.get, range_name)


def ws_update(ws, *, values, range_name):
    return with_sheets_backoff(ws.update, values=values, range_name=range_name)


def ws_batch_update(ws, updates):
    return with_sheets_backoff(ws.batch_update, updates)


def find_worksheet_by_possible_names(spreadsheet, possible_names):
    for name in possible_names:
        try:
            return spreadsheet.worksheet(name)
        except Exception:
            pass

    possible_keys = {normalize_tab_name(name) for name in possible_names}

    for ws in spreadsheet.worksheets():
        if normalize_tab_name(ws.title) in possible_keys:
            return ws

    return None


def get_gspread_client():
    creds = None

    if os.path.exists(runtime.TOKEN_FILE):
        with open(runtime.TOKEN_FILE, "rb") as token:
            creds = pickle.load(token)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(runtime.CREDENTIALS_FILE),
                runtime.SCOPES,
            )
            creds = flow.run_local_server(port=0)

        with open(runtime.TOKEN_FILE, "wb") as token:
            pickle.dump(creds, token)

    return gspread.authorize(creds)


def ensure_config_tabs_exist(spreadsheet) -> None:
    existing_keys = [normalize_tab_name(ws.title) for ws in spreadsheet.worksheets()]

    if normalize_tab_name(runtime.STORES_CONFIG_WORKSHEET_NAME) not in existing_keys:
        ws = spreadsheet.add_worksheet(title=runtime.STORES_CONFIG_WORKSHEET_NAME, rows=20, cols=6)
        ws_update(
            ws,
            values=[["Enabled", "Store Name", "Retail Branch Name", "Sheet Tab", "Cooldown Minutes", "Run Window"]],
            range_name="A1:F1",
        )
        ws_update(
            ws,
            values=[
                ["TRUE", "STORE_A", "Store A", "STORE_A", "", ""],
                ["TRUE", "STORE_B", "Store B", "STORE_B", "", ""],
                ["TRUE", "STORE_C", "Store C", "STORE_C", "", ""],
            ],
            range_name="A2:F4",
        )
        ui_log("Created Stores_Config tab", "SHEETS")

    if normalize_tab_name(runtime.CATEGORY_CONFIG_WORKSHEET_NAME) not in existing_keys:
        ws = spreadsheet.add_worksheet(title=runtime.CATEGORY_CONFIG_WORKSHEET_NAME, rows=300, cols=2)
        ws_update(ws, values=[["INVENTORY COUNT NAME", "Retail PORTAL CATEGORY"]], range_name="A1:B1")
        ui_log("Created empty Category_Config tab", "SHEETS")


def get_store_configs(spreadsheet) -> dict:
    now = time.time()

    if (
        runtime._CACHED_STORE_CONFIGS is not None
        and now - runtime._CACHED_STORE_CONFIGS_TIME < runtime.STORE_CONFIG_CACHE_SECONDS
    ):
        return runtime._CACHED_STORE_CONFIGS

    ws = find_worksheet_by_possible_names(
        spreadsheet,
        [runtime.STORES_CONFIG_WORKSHEET_NAME, "Stores Config", "StoresConfig"],
    )

    if ws is None:
        logging.warning("Stores_Config tab not found. Falling back to Dashboard store names.")
        return {}

    values = ws_get_all_values(ws)
    configs = {}
    defaults = {"cooldown_minutes": 0, "run_window": None}

    for row in values[1:]:
        enabled = str(row[0]).strip().upper() if len(row) >= 1 else "TRUE"
        store_name = str(row[1]).strip() if len(row) >= 2 else ""
        retail_branch = str(row[2]).strip() if len(row) >= 3 else store_name
        sheet_tab = str(row[3]).strip() if len(row) >= 4 else store_name
        cooldown_raw = str(row[4]).strip() if len(row) >= 5 else ""
        run_window = str(row[5]).strip() if len(row) >= 6 else ""

        if not store_name or enabled in {"FALSE", "NO", "N", "0"}:
            continue

        if normalize_tab_name(store_name) in {"ALL", "*", "DEFAULT", "DEFAULTS"}:
            defaults["cooldown_minutes"] = _parse_cooldown_minutes(cooldown_raw)
            defaults["run_window"] = run_window or None
            continue

        configs[normalize_tab_name(store_name)] = {
            "store_name": store_name,
            "retail_branch": retail_branch or store_name,
            "sheet_tab": sheet_tab or store_name,
            "cooldown_minutes": _parse_cooldown_minutes(cooldown_raw),
            "run_window": run_window or None,
        }

    for config in configs.values():
        if not config.get("cooldown_minutes"):
            config["cooldown_minutes"] = defaults.get("cooldown_minutes", 0)

        if not config.get("run_window"):
            config["run_window"] = defaults.get("run_window")

    debug_log(f"Loaded {len(configs)} store config rows.")
    runtime._CACHED_STORE_CONFIGS = configs
    runtime._CACHED_STORE_CONFIGS_TIME = now
    runtime._CACHED_STORE_DEFAULTS = defaults
    return configs


def get_store_config_for_selected(spreadsheet, selected_store: str) -> dict:
    configs = get_store_configs(spreadsheet)
    key = normalize_tab_name(selected_store)

    defaults = runtime._CACHED_STORE_DEFAULTS or {"cooldown_minutes": 0, "run_window": None}

    return configs.get(
        key,
        {
            "store_name": selected_store,
            "retail_branch": selected_store,
            "sheet_tab": selected_store,
            "cooldown_minutes": defaults.get("cooldown_minutes", 0),
            "run_window": defaults.get("run_window"),
        },
    )


def _parse_cooldown_minutes(value: str) -> int:
    try:
        return max(0, int(float(str(value).strip())))
    except Exception:
        return 0


def find_dashboard_worksheet(spreadsheet):
    """
    Finds and caches the Dashboard worksheet.
    This reduces Google Sheets read requests and supports your updated layout.
    """
    try:
        spreadsheet_id = spreadsheet.id
    except Exception:
        spreadsheet_id = None

    if (
        runtime._CACHED_DASHBOARD_WS is not None
        and runtime._CACHED_SPREADSHEET_ID == spreadsheet_id
    ):
        return runtime._CACHED_DASHBOARD_WS

    preferred_names = [runtime.DASHBOARD_WORKSHEET_NAME, "Dashboard", "DASHBOARD", "Main"]

    for name in preferred_names:
        try:
            ws = spreadsheet.worksheet(name)
            runtime._CACHED_DASHBOARD_WS = ws
            runtime._CACHED_SPREADSHEET_ID = spreadsheet_id
            return ws
        except Exception:
            pass

    known_store_names = {
        "STORE_A",
        "STORE_B",
        "STORE_C",
    }

    for ws in spreadsheet.worksheets():
        flat_values = [str(cell).strip().upper() for row in ws_get_all_values(ws) for cell in row]

        if (
            "STORES" in flat_values
            or "CURRENT STORE" in flat_values
            or any(store in flat_values for store in known_store_names)
        ):
            runtime._CACHED_DASHBOARD_WS = ws
            runtime._CACHED_SPREADSHEET_ID = spreadsheet_id
            return ws

    available_tabs = [ws.title for ws in spreadsheet.worksheets()]
    raise Exception(f"Could not find Dashboard/Main tab. Available tabs: {available_tabs}")


def find_store_worksheet(spreadsheet, selected_store: str):
    """
    Finds the correct store worksheet tab.

    Handles:
    - STORE_A / STORE_A
    - STORE_C / STORE_C
    - exact tab names
    - normalised tab names
    """
    worksheets = spreadsheet.worksheets()

    selected_raw = str(selected_store).strip()
    selected_key = normalize_tab_name(selected_raw)

    aliases = {
        "STOREA": "STORE_A",
        "STORE_A": "STORE_A",
        "STOREB": "STORE_B",
        "STORE_B": "STORE_B",
        "STOREC": "STORE_C",
        "STORE_C": "STORE_C",
    }

    possible_names = aliases.get(selected_key, [selected_raw])

    for name in possible_names:
        try:
            return spreadsheet.worksheet(name)
        except Exception:
            pass

    possible_keys = {normalize_tab_name(name) for name in possible_names}
    possible_keys.add(selected_key)

    for ws in worksheets:
        if normalize_tab_name(ws.title) in possible_keys:
            return ws

    available_tabs = [ws.title for ws in worksheets]
    raise Exception(
        f"Could not find worksheet tab for store '{selected_store}'. "
        f"Looked for: {possible_names}. Available tabs: {available_tabs}"
    )


def detect_store_sheet_layout(worksheet, desired_products=None) -> dict:
    values = ws_get_all_values(worksheet)
    desired_set = {str(p).strip().upper() for p in desired_products or [] if str(p).strip()}

    product_hits_by_col = Counter()
    instock_col = None
    header_row = None
    name_row = None

    for r_idx, row in enumerate(values, start=1):
        for c_idx, cell in enumerate(row, start=1):
            clean = str(cell).strip().upper()

            if clean in {"IN STOCK", "INSTOCK", "IN-STOCK"}:
                instock_col = c_idx
                header_row = r_idx

            if clean in {"NAME", "SIGNATURE"} and name_row is None:
                name_row = r_idx

            if desired_set and clean in desired_set:
                product_hits_by_col[c_idx] += 1

    if product_hits_by_col:
        product_col = product_hits_by_col.most_common(1)[0][0]
    elif instock_col and instock_col > 1:
        product_col = instock_col - 1
    else:
        product_col = 1

    if instock_col is None:
        instock_col = product_col + 1
        logging.warning(f"Could not find IN STOCK header in {worksheet.title}. Using column {instock_col} as fallback.")

    if name_row is None:
        name_row = len(values) + 1
        logging.warning(f"Could not find Name/Signature row in {worksheet.title}.")

    debug_log(f"Detected layout for {worksheet.title}: product_col={product_col}, instock_col={instock_col}")

    return {
        "values": values,
        "product_col": product_col,
        "instock_col": instock_col,
        "header_row": header_row,
        "name_row": name_row,
    }


def _store_layout_cache_key(worksheet, desired_products=None):
    desired_set = sorted(
        {
            normalize_tab_name(p)
            for p in (desired_products or [])
            if str(p).strip()
        }
    )
    return (worksheet.title, tuple(desired_set))


def get_cached_store_layout(worksheet, desired_products=None) -> dict:
    """
    Returns cached layout + product row mapping for a store sheet.

    This prevents repeated full-sheet reads within a short window, which
    reduces Google Sheets quota usage on stores with large tabs.
    """
    now = time.time()
    cache_key = _store_layout_cache_key(worksheet, desired_products)

    cached = runtime._STORE_SHEET_LAYOUT_CACHE.get(cache_key)

    if cached and now - cached.get("time", 0) < runtime.STORE_SHEET_LAYOUT_CACHE_SECONDS:
        return cached["data"]

    layout = detect_store_sheet_layout(worksheet, desired_products)
    sheet_data = layout["values"]
    product_col = layout["product_col"]
    instock_col = layout["instock_col"]
    name_row = layout["name_row"]

    product_rows = {}
    product_names = []

    for row_number, row in enumerate(sheet_data[1:], start=2):
        if not row or len(row) < product_col:
            continue

        sheet_product = str(row[product_col - 1]).strip()
        if not sheet_product:
            continue

        normalized = normalize_tab_name(sheet_product)
        product_rows[normalized] = row_number

    for row in sheet_data[: name_row - 1]:
        if len(row) < product_col:
            continue

        product = str(row[product_col - 1]).strip().upper()

        if product and product not in product_names:
            product_names.append(product)

    data = {
        "instock_col": instock_col,
        "product_rows": product_rows,
        "product_names": product_names,
    }

    runtime._STORE_SHEET_LAYOUT_CACHE[cache_key] = {
        "time": now,
        "data": data,
    }

    return data


def get_products_from_store_sheet(worksheet, configured_group_map: dict, fallback_product_names: list[str]) -> list[str]:
    all_possible_products = set()

    if configured_group_map:
        all_possible_products.update(str(p).strip().upper() for p in configured_group_map.keys())

    all_possible_products.update(str(p).strip().upper() for p in fallback_product_names)

    cached_layout = get_cached_store_layout(worksheet, all_possible_products)
    found_products = [
        product
        for product in cached_layout.get("product_names", [])
        if product in all_possible_products
    ]

    debug_log(f"{worksheet.title} products to update: {found_products}")
    return found_products


def ensure_dashboard_grid_size(spreadsheet) -> None:
    """
    Ensures the Dashboard/Main sheet has enough rows/columns for addon cells like F2.
    This prevents Daily Reset errors when the visible dashboard is made compact.
    """
    try:
        dashboard_ws = find_dashboard_worksheet(spreadsheet)

        if dashboard_ws.row_count < 20:
            dashboard_ws.add_rows(20 - dashboard_ws.row_count)

        if dashboard_ws.col_count < 6:
            dashboard_ws.add_cols(6 - dashboard_ws.col_count)

    except Exception as exc:
        logging.warning(f"Could not expand dashboard grid safely: {exc}")
