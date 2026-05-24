from __future__ import annotations

import logging
import time

import components.runtime as runtime
from components.browser import wait_until_visible
from components.sheets import (
    find_worksheet_by_possible_names,
    find_store_worksheet,
    get_products_from_store_sheet,
    ws_get_all_values,
    ws_update,
)
from components.utils import debug_log, normalize_tab_name, ui_log


def get_category_config(spreadsheet) -> dict:
    """
    Loads category groupings from Category_Config only.

    Expected layout:
        Column A = Inventory Count row name / group name, e.g. PRODUCT_GROUP
        Column B = Exact Retail portal category to select/search, e.g. Example Category

    Multiple rows with the same Column A are grouped together and counted into
    the same Inventory Count row.

    There are no built-in/hardcoded category mappings anymore.
    """
    now = time.time()

    if (
        runtime._CACHED_CATEGORY_CONFIG is not None
        and now - runtime._CACHED_CATEGORY_CONFIG_TIME < runtime.CATEGORY_CONFIG_CACHE_SECONDS
    ):
        return runtime._CACHED_CATEGORY_CONFIG

    group_map = {}
    category_map = {}

    ws = find_worksheet_by_possible_names(
        spreadsheet,
        [runtime.CATEGORY_CONFIG_WORKSHEET_NAME, "Category Config", "CategoryConfig"],
    )

    if ws is None:
        raise Exception("Category_Config tab not found. This bot requires Category_Config for all category mappings.")

    values = ws_get_all_values(ws)
    loaded_rows = 0
    skipped_rows = 0

    for row in values[1:]:
        phone_count_name = str(row[0]).strip().upper() if len(row) >= 1 else ""
        portal_category = str(row[1]).strip() if len(row) >= 2 else ""

        if not phone_count_name and not portal_category:
            continue

        if not phone_count_name or not portal_category:
            skipped_rows += 1
            continue

        group_map.setdefault(phone_count_name, [])

        if portal_category not in group_map[phone_count_name]:
            group_map[phone_count_name].append(portal_category)
            loaded_rows += 1

        category_map[normalize_tab_name(portal_category)] = portal_category

    if not group_map:
        raise Exception(
            "Category_Config has no usable mappings. Add rows like: "
            "Column A = PRODUCT_GROUP, Column B = iPhone 15."
        )

    if skipped_rows:
        ui_log(f"Skipped {skipped_rows} incomplete Category_Config row(s)", "WARNING")

    debug_log(f"Loaded {len(group_map)} inventory-count groups and {loaded_rows} portal category mappings from Category_Config.")

    runtime._CACHED_CATEGORY_CONFIG = {"group_map": group_map, "category_map": category_map}
    runtime._CACHED_CATEGORY_CONFIG_TIME = time.time()
    return runtime._CACHED_CATEGORY_CONFIG


def get_all_retail_categories_from_dropdown(page) -> list[str]:
    dropdown = page.locator(runtime.CATEGORY_DROPDOWN_SELECTOR)

    wait_until_visible(dropdown, "Retail category dropdown")
    dropdown.click()

    items = page.locator("div.categoryDropDown div.menu div.item[data-value]")
    wait_until_visible(items, "Retail category dropdown options")

    categories = []
    count = items.count()

    for i in range(count):
        value = items.nth(i).get_attribute("data-value")
        if value:
            value = value.strip()
            if value and value not in categories:
                categories.append(value)

    debug_log(f"Found {len(categories)} Retail categories in portal dropdown.")
    return categories


def auto_append_missing_retail_categories_from_portal(spreadsheet, page) -> tuple[int, int]:
    ws = find_worksheet_by_possible_names(
        spreadsheet,
        [runtime.CATEGORY_CONFIG_WORKSHEET_NAME, "Category Config", "CategoryConfig"],
    )

    if ws is None:
        logging.warning("Category_Config tab not found, so portal categories could not be synced.")
        return 0, 0

    portal_categories = get_all_retail_categories_from_dropdown(page)
    values = ws.get_all_values()

    existing_categories = set()
    last_used_row = 1

    for idx, row in enumerate(values, start=1):
        col_a = str(row[0]).strip() if len(row) >= 1 else ""
        col_b = str(row[1]).strip() if len(row) >= 2 else ""

        if col_a or col_b:
            last_used_row = idx

        if col_b and idx > 1:
            existing_categories.add(col_b)

    rows_to_add = []

    for category in portal_categories:
        category = str(category).strip()

        if category and category not in existing_categories:
            rows_to_add.append([category.upper(), category])
            existing_categories.add(category)

    if rows_to_add:
        start_row = last_used_row + 1
        end_row = start_row + len(rows_to_add) - 1
        ws_update(ws, values=rows_to_add, range_name=f"A{start_row}:B{end_row}")
        ui_log(f"Added {len(rows_to_add)} new Retail categories to Category_Config", "CONFIG")

    total_categories = len(existing_categories)
    debug_log(f"Category_Config total Retail category rows: {total_categories}")

    return len(rows_to_add), total_categories


def get_retail_categories_for_store_sheet(
    spreadsheet,
    selected_store: str,
    category_config: dict,
    fallback_product_names: list[str],
) -> list[str]:
    worksheet = find_store_worksheet(spreadsheet, selected_store)

    if not category_config:
        raise Exception("Category_Config could not be loaded.")

    group_map = category_config["group_map"]
    products_on_sheet = get_products_from_store_sheet(worksheet, group_map, fallback_product_names)

    selected_categories = []

    for product in products_on_sheet:
        product_key = str(product).strip().upper()

        for category in group_map.get(product_key, []):
            if category and category not in selected_categories:
                selected_categories.append(category)

    debug_log(
        f"Store {worksheet.title} will search {len(selected_categories)} Retail categories "
        f"from {len(products_on_sheet)} product rows."
    )

    return selected_categories


def select_categories_click_fallback(page, categories: list[str]) -> int:
    """
    Original reliable click-by-click category selection.
    Used automatically if fast bulk selection does not verify correctly.
    """
    category_dropdown = page.locator(runtime.CATEGORY_DROPDOWN_SELECTOR)

    wait_until_visible(category_dropdown, "category dropdown")
    category_dropdown.click()

    all_items = page.locator("div.categoryDropDown div.menu div.item[data-value]")
    wait_until_visible(all_items, "category dropdown options")

    selected_count = 0
    missing_categories = []

    for category in categories:
        try:
            locator = page.locator(f'div.categoryDropDown div.menu div.item[data-value="{category}"]')
            wait_until_visible(locator, f"category option: {category}", timeout=runtime.SHORT_TIMEOUT_MS)
            locator.first.click()
            selected_count += 1

            page.wait_for_timeout(120)

            debug_log(f"Selected category: {category}")

        except Exception:
            missing_categories.append(category)
            debug_log(f"Category not found or not clickable: {category}")
            continue

    if missing_categories:
        ui_log(f"{len(missing_categories)} categories were not found in Retail dropdown", "WARNING")

    return selected_count


def select_categories_bulk_fast(page, categories: list[str]) -> tuple[bool, int]:
    """
    Fast Semantic UI multi-select attempt.

    It clicks only the categories that are not already active, with tiny waits,
    then verifies active selections from the dropdown items.

    Returns:
        (success, selected_count)
    """
    category_dropdown = page.locator(runtime.CATEGORY_DROPDOWN_SELECTOR)
    wait_until_visible(category_dropdown, "category dropdown")

    category_dropdown.click()

    all_items = page.locator("div.categoryDropDown div.menu div.item[data-value]")
    wait_until_visible(all_items, "category dropdown options")

    result = page.evaluate(
        """
        (categories) => {
            const wanted = new Set(categories);
            const dropdown = document.querySelector('div.categoryDropDown');
            if (!dropdown) {
                return { ok: false, selected: 0, missing: categories.length, reason: 'dropdown not found' };
            }

            const items = Array.from(document.querySelectorAll('div.categoryDropDown div.menu div.item[data-value]'));
            const byValue = new Map(items.map(item => [item.getAttribute('data-value'), item]));

            let selected = 0;
            let missing = 0;
            let clicked = 0;

            for (const category of categories) {
                const item = byValue.get(category);

                if (!item) {
                    missing += 1;
                    continue;
                }

                const alreadySelected =
                    item.classList.contains('active') ||
                    item.classList.contains('selected');

                if (alreadySelected) {
                    selected += 1;
                    continue;
                }

                item.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window }));
                item.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true, view: window }));
                item.click();

                clicked += 1;
            }

            return { ok: true, selected, clicked, missing, reason: '' };
        }
        """,
        categories,
    )

    clicked = int(result.get("clicked") or 0)
    missing = int(result.get("missing") or 0)

    # Give Angular/Semantic UI a short moment to process the dispatched clicks.
    page.wait_for_timeout(max(600, min(1800, clicked * 25)))

    verify = page.evaluate(
        """
        (categories) => {
            const wanted = new Set(categories);
            const items = Array.from(document.querySelectorAll('div.categoryDropDown div.menu div.item[data-value]'));

            let active = 0;
            let missing = 0;

            for (const category of categories) {
                const item = items.find(x => x.getAttribute('data-value') === category);

                if (!item) {
                    missing += 1;
                    continue;
                }

                if (item.classList.contains('active') || item.classList.contains('selected')) {
                    active += 1;
                }
            }

            return { active, missing };
        }
        """,
        categories,
    )

    active = int(verify.get("active") or 0)
    verify_missing = int(verify.get("missing") or 0)

    if verify_missing:
        word = "category" if verify_missing == 1 else "categories"
        ui_log(
            f"{verify_missing} {word} missing from Retail dropdown. Continuing with {active}/{len(categories)}.",
            "WARNING",
        )

    success = active >= (len(categories) - verify_missing)

    return success, active


def close_open_dropdowns(page) -> None:
    """
    Closes any open Semantic UI dropdown/menu safely.

    IMPORTANT: Do not click top-left or random page coordinates here.
    On the Retail portal that can hit navigation/home links and move the bot
    away from the Stock Search page. Escape + JS blur is safer.
    """
    try:
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
    except Exception:
        pass

    try:
        page.evaluate("""
            () => {
                if (document.activeElement && document.activeElement.blur) {
                    document.activeElement.blur();
                }

                document.querySelectorAll('.ui.dropdown.active, .ui.dropdown.visible').forEach(el => {
                    el.classList.remove('active', 'visible');
                });

                document.querySelectorAll('.menu.transition.visible').forEach(el => {
                    el.classList.remove('visible');
                    el.classList.add('hidden');
                });
            }
        """)
    except Exception:
        pass


def select_categories(page, categories: list[str]) -> None:
    total_categories = len(categories)
    ui_log(f"Selecting {total_categories} categories...", "CONFIG")

    try:
        debug_log("Trying fast bulk category selection...")
        success, selected_count = select_categories_bulk_fast(page, categories)

        if success:
            ui_log(f"Categories selected: {selected_count}/{total_categories}", "SUCCESS")
            close_open_dropdowns(page)
            return

        ui_log(
            f"Fast category selection only verified {selected_count}/{total_categories}. Falling back to reliable click mode.",
            "WARNING",
        )

    except Exception as exc:
        ui_log(f"Fast category selection failed: {exc}. Falling back to reliable click mode.", "WARNING")

    selected_count = select_categories_click_fallback(page, categories)
    ui_log(f"Categories selected: {selected_count}/{total_categories}", "SUCCESS")
    close_open_dropdowns(page)
