from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from urllib.parse import urlencode

import pandas as pd
import requests

import components.runtime as runtime
from components.categories import close_open_dropdowns
from components.sheets import (
    find_store_worksheet,
    find_worksheet_by_possible_names,
    get_cached_store_layout,
    ws_batch_update,
    ws_get_all_values,
)
from components.utils import col_to_a1, debug_log, normalize_tab_name, ui_log


EXPORT_BOX_SEARCH_URL = os.getenv("EXPORT_BOX_SEARCH_URL", "https://example-portal.local/StockSearches/ExportBoxSearchToCSV")
DOWNLOAD_CSV_URL = os.getenv("DOWNLOAD_CSV_URL", "https://example-portal.local/stock-searches/DownloadCSV")
API_DOWNLOAD_RETRIES = 15
API_DOWNLOAD_WAIT_SECONDS = 2


def _click_first_working(page, selectors: list[str], description: str, timeout: int = runtime.SHORT_TIMEOUT_MS) -> bool:
    """
    Tries a list of scoped selectors and clicks the first visible/enabled match.
    Deliberately avoids broad page-wide text selectors so it cannot click portal navigation.
    """
    for selector in selectors:
        try:
            locator = page.locator(selector).first
            locator.wait_for(state="visible", timeout=timeout)
            locator.scroll_into_view_if_needed(timeout=timeout)
            locator.click(timeout=timeout)
            debug_log(f"Clicked {description} using selector: {selector}")
            return True
        except Exception:
            continue

    return False


def _click_search_button(page) -> None:
    """
    Clicks ONLY the Search button inside #boxSearch.
    This prevents accidental clicks on portal/global search or navigation.
    """
    close_open_dropdowns(page)

    selectors = [
        "#boxSearch > div.col-md-12 > div.col-md-12 > div > span:nth-child(1) > input",
        "#boxSearch input[value='Search']",
        "#boxSearch input[type='button'][value='Search']",
        "#boxSearch input[type='submit'][value='Search']",
        "#boxSearch button:has-text('Search')",
    ]

    if _click_first_working(page, selectors, "Stock Search button"):
        return

    try:
        clicked = page.evaluate(
            """
            () => {
                const box = document.querySelector('#boxSearch');
                if (!box) return false;

                const candidates = Array.from(box.querySelectorAll('input, button'));
                const btn = candidates.find(el => {
                    const text = ((el.value || el.innerText || el.textContent || '') + '').trim().toLowerCase();
                    return text === 'search';
                });

                if (!btn) return false;

                btn.scrollIntoView({block: 'center', inline: 'center'});
                btn.click();
                return true;
            }
            """
        )

        if clicked:
            return
    except Exception:
        pass

    raise Exception("Could not click the Retail Stock Search button inside #boxSearch.")


def _open_export_dropdown(page) -> None:
    """
    Opens ONLY the export dropdown inside the #boxSearch results area.
    Avoids broad text=Export selectors because those can hit portal nav/home items.
    """
    selectors = [
        "#boxSearch div.BoxExportBtn.pull-right > div > div",
        "#boxSearch div.BoxExportBtn .ui.dropdown",
        "#boxSearch div.BoxExportBtn div.dropdown",
        "#boxSearch div.BoxExportBtn",
    ]

    start_time = time.time()
    last_error = None

    while time.time() - start_time < 75:
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass

        for selector in selectors:
            try:
                locator = page.locator(selector).first
                locator.wait_for(state="visible", timeout=1500)
                locator.scroll_into_view_if_needed(timeout=runtime.SHORT_TIMEOUT_MS)
                locator.click(timeout=runtime.SHORT_TIMEOUT_MS)
                page.wait_for_timeout(500)

                if page.locator("#boxSearch div.BoxExportBtn div.menu.transition.visible").count() > 0:
                    debug_log(f"Opened export dropdown using selector: {selector}")
                    return

                if page.locator("#boxSearch div.BoxExportBtn div.menu").count() > 0:
                    debug_log(f"Opened export dropdown using selector: {selector}")
                    return

            except Exception as exc:
                last_error = exc

        page.wait_for_timeout(500)

    raise Exception(f"Export dropdown did not become available after search. Last error: {last_error}")


def _click_csv_export_option(page) -> None:
    """
    Clicks ONLY the CSV option inside the BoxExportBtn menu.
    """
    selectors = [
        "#boxSearch div.BoxExportBtn div.menu.transition.visible div.item:has-text('CSV')",
        "#boxSearch div.BoxExportBtn div.menu div.item:has-text('CSV')",
        "#boxSearch div.BoxExportBtn div.menu.transition.visible > div > div:nth-child(2)",
        "#boxSearch div.BoxExportBtn div.menu > div > div:nth-child(2)",
    ]

    if _click_first_working(page, selectors, "CSV export option"):
        return

    try:
        clicked = page.evaluate(
            """
            () => {
                const exportBox = document.querySelector('#boxSearch div.BoxExportBtn');
                if (!exportBox) return false;

                const items = Array.from(exportBox.querySelectorAll('div.item, a, button, div'));
                const item = items.find(el => ((el.innerText || el.textContent || '') + '').toLowerCase().includes('csv'));

                if (!item) return false;

                item.scrollIntoView({block: 'center', inline: 'center'});
                item.click();
                return true;
            }
            """
        )

        if clicked:
            return
    except Exception:
        pass

    raise Exception("Could not click the CSV export option inside the Retail export menu.")


def _click_csv_download_link(page):
    """
    Clicks ONLY the download link inside the Retail export popup and returns the Playwright download.
    Does not click generic page links.
    """
    selectors = [
        "#frm-common-popup div.modal-body a",
        "#frm-common-popup a:has-text('download')",
        "#frm-common-popup a:has-text('Download')",
        "#frm-common-popup a[href]",
    ]

    page.wait_for_timeout(500)

    with page.expect_download(timeout=runtime.DEFAULT_TIMEOUT_MS) as download_info:
        clicked = False

        for selector in selectors:
            try:
                locator = page.locator(selector).first
                locator.wait_for(state="visible", timeout=runtime.SHORT_TIMEOUT_MS)
                locator.scroll_into_view_if_needed(timeout=runtime.SHORT_TIMEOUT_MS)
                locator.click(timeout=runtime.SHORT_TIMEOUT_MS)
                clicked = True
                break
            except Exception:
                continue

        if not clicked:
            try:
                clicked = page.evaluate(
                    """
                    () => {
                        const popup = document.querySelector('#frm-common-popup');
                        if (!popup) return false;

                        const links = Array.from(popup.querySelectorAll('a[href]'));
                        const link = links.find(a => {
                            const text = ((a.innerText || a.textContent || a.href || '') + '').toLowerCase();
                            return text.includes('csv') || text.includes('download') || a.href;
                        });

                        if (!link) return false;

                        link.scrollIntoView({block: 'center', inline: 'center'});
                        link.click();
                        return true;
                    }
                    """
                )
            except Exception:
                clicked = False

        if not clicked:
            raise Exception("Could not click the CSV download link inside the Retail export popup.")

    return download_info.value


def _copy_browser_cookies_to_requests(page) -> requests.Session:
    """Creates a requests session using the current Playwright browser cookies."""
    session = requests.Session()

    try:
        cookies = page.context.cookies(os.getenv("PORTAL_ORIGIN", "https://example-portal.local"))
    except Exception:
        cookies = page.context.cookies()

    for cookie in cookies:
        try:
            session.cookies.set(
                cookie.get("name"),
                cookie.get("value"),
                domain=cookie.get("domain"),
                path=cookie.get("path", "/"),
            )
        except Exception:
            continue

    debug_log(f"Copied {len(cookies)} browser cookies into direct API session.")
    return session


def _api_headers() -> dict:
    return {
        "accept": "application/json, text/plain, */*",
        "content-type": "application/json",
        "origin": os.getenv("PORTAL_ORIGIN", "https://example-portal.local"),
        "referer": os.getenv("PORTAL_REFERER", "https://example-portal.local/stock-searches"),
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/148.0.0.0 Safari/537.36"
        ),
        "x-requested-with": "XMLHttpRequest",
    }



def get_category_ids_from_config(spreadsheet, categories: list[str]) -> list[int]:
    """
    Reads Retail category IDs from Category_Config column C.

    Expected Category_Config layout:
        A = Inventory Count group name
        B = Retail portal category name
        C = Retail category ID

    Returns IDs in the same order as `categories`.
    Raises if any selected category is missing an ID, so caller can fall back to
    the old browser-click flow safely.
    """
    if not categories:
        raise Exception("No categories supplied for category ID lookup.")

    ws = find_worksheet_by_possible_names(
        spreadsheet,
        [runtime.CATEGORY_CONFIG_WORKSHEET_NAME, "Category Config", "CategoryConfig"],
    )

    if ws is None:
        raise Exception("Category_Config tab not found, so category IDs cannot be loaded.")

    values = ws_get_all_values(ws)
    id_by_category = {}

    for row in values[1:]:
        portal_category = str(row[1]).strip() if len(row) >= 2 else ""
        category_id_raw = str(row[2]).strip() if len(row) >= 3 else ""

        if not portal_category or not category_id_raw:
            continue

        try:
            category_id = int(float(category_id_raw))
        except Exception:
            continue

        id_by_category[normalize_tab_name(portal_category)] = category_id

    category_ids = []
    missing = []

    for category in categories:
        key = normalize_tab_name(category)
        category_id = id_by_category.get(key)

        if category_id is None:
            missing.append(category)
        else:
            category_ids.append(category_id)

    if missing:
        raise Exception(
            "Missing Retail category IDs in Category_Config column C for: "
            + ", ".join(missing[:12])
            + ("..." if len(missing) > 12 else "")
        )

    return category_ids


def _extract_category_ids_from_dropdown(page, categories: list[str]) -> list[int]:
    """
    Reads category IDs from the Retail category dropdown DOM.

    If Retail changes the DOM and IDs cannot be found, this raises an exception so
    the bot can safely fall back to the old browser export flow.
    """
    if not categories:
        raise Exception("No categories supplied for direct API export.")

    try:
        dropdown = page.locator(runtime.CATEGORY_DROPDOWN_SELECTOR)
        dropdown.click(timeout=runtime.SHORT_TIMEOUT_MS)
        page.wait_for_timeout(250)
    except Exception:
        pass

    result = page.evaluate(
        """
        (categories) => {
            const items = Array.from(document.querySelectorAll('div.categoryDropDown div.menu div.item'));

            function normalize(value) {
                return String(value || '').trim().toLowerCase();
            }

            function readId(item) {
                const attrNames = [
                    'data-id',
                    'data-category-id',
                    'data-categoryid',
                    'data-value-id',
                    'category-id',
                    'categoryid'
                ];

                for (const attrName of attrNames) {
                    const raw = item.getAttribute(attrName);
                    if (raw && /^\\d+$/.test(raw.trim())) {
                        return Number(raw.trim());
                    }
                }

                const outer = item.outerHTML || '';
                const match = outer.match(/(?:categoryId|categoryid|CategoryId|id)[^0-9]{1,20}(\\d{2,})/);
                if (match) {
                    return Number(match[1]);
                }

                return null;
            }

            const found = [];
            const missing = [];

            for (const category of categories) {
                const wanted = normalize(category);
                const item = items.find(el =>
                    normalize(el.getAttribute('data-value')) === wanted ||
                    normalize(el.innerText || el.textContent) === wanted
                );

                if (!item) {
                    missing.push(category);
                    continue;
                }

                const id = readId(item);

                if (!id) {
                    missing.push(category);
                    continue;
                }

                found.push(id);
            }

            return { found, missing };
        }
        """,
        categories,
    )

    found = result.get("found") or []
    missing = result.get("missing") or []

    if missing or len(found) != len(categories):
        raise Exception(
            "Could not read category IDs for direct API export. "
            f"Found {len(found)}/{len(categories)}. Missing: {missing[:8]}"
        )

    return [int(value) for value in found]


def _build_download_url(export_response: dict) -> str:
    download_url = None

    for field in ["downloadUrl", "DownloadUrl", "url", "Url"]:
        value = export_response.get(field)
        if value:
            download_url = str(value)
            break

    if download_url:
        if download_url.startswith("/"):
            return os.getenv("PORTAL_ORIGIN", "https://example-portal.local") + download_url
        return download_url

    boxes_guid = (
        export_response.get("boxesReportFileGuid")
        or export_response.get("BoxesReportFileGuid")
        or export_response.get("Guid")
        or export_response.get("guid")
    )

    file_guid = (
        export_response.get("fileGuid")
        or export_response.get("FileGuid")
        or boxes_guid
    )

    if not boxes_guid or not file_guid:
        raise Exception(f"Export response did not contain a usable CSV GUID: {export_response}")

    query = urlencode({
        "boxesReportFileGuid": boxes_guid,
        "fileGuid": file_guid,
    })
    return f"{DOWNLOAD_CSV_URL}?{query}"


def search_and_download_csv_direct_api(
    page,
    csv_filename: str,
    categories: list[str],
    branch_id: str,
    category_ids: list[int] | None = None,
) -> None:
    """
    Fast Retail export path.

    Uses the same logged-in browser cookies, then calls the portal's backend CSV
    export endpoint directly. If this raises, caller should fall back to the old
    browser-click export path.
    """
    if not branch_id:
        raise Exception("Missing branch_id for direct API export.")

    if category_ids is None:
        category_ids = _extract_category_ids_from_dropdown(page, categories)

    if len(category_ids) != len(categories):
        raise Exception(
            f"Category ID count mismatch: {len(category_ids)} IDs for {len(categories)} categories."
        )

    session = _copy_browser_cookies_to_requests(page)
    headers = _api_headers()

    payload = {
        "categories": categories,
        "categoryIds": category_ids,
        "branchIds": [str(branch_id)],
        "sortColumn": "boxname",
        "sortDirection": "asc",
        "firstRecord": 0,
        "count": 2147483647,
        "authCode": None,
        "sharingEmailaddress": None,
    }

    ui_log("Exporting CSV via direct Retail API...", "DOWNLOAD")

    response = session.post(
        EXPORT_BOX_SEARCH_URL,
        headers=headers,
        json=payload,
        timeout=120,
    )

    if response.status_code != 200:
        raise Exception(f"Direct API export failed: HTTP {response.status_code} - {response.text[:300]}")

    try:
        export_data = response.json()
    except Exception as exc:
        raise Exception(f"Direct API export did not return JSON: {response.text[:300]}") from exc

    if export_data.get("IsError") is True:
        raise Exception(f"Direct API export returned IsError=True: {export_data}")

    download_url = _build_download_url(export_data)

    last_status = None
    last_content_type = None
    last_bytes = 0

    for attempt in range(1, API_DOWNLOAD_RETRIES + 1):
        download_response = session.get(download_url, headers=headers, timeout=120)
        last_status = download_response.status_code
        last_content_type = (download_response.headers.get("content-type") or "").lower()
        last_bytes = len(download_response.content)

        debug_log(
            f"Direct API download attempt {attempt}/{API_DOWNLOAD_RETRIES}: "
            f"status={last_status}, content_type={last_content_type}, bytes={last_bytes}"
        )

        if (
            download_response.status_code == 200
            and "html" not in last_content_type
            and ("csv" in last_content_type or last_bytes > 500)
        ):
            dest_path = os.path.abspath(str(csv_filename))
            with open(dest_path, "wb") as file_obj:
                file_obj.write(download_response.content)

            validate_downloaded_csv(dest_path)
            ui_log("CSV downloaded via direct API", "DOWNLOAD")
            return

        time.sleep(API_DOWNLOAD_WAIT_SECONDS)

    raise Exception(
        "Direct API CSV did not become ready. "
        f"Last status={last_status}, content_type={last_content_type}, bytes={last_bytes}"
    )


def search_and_download_csv(
    page,
    csv_filename: str,
    categories: list[str] | None = None,
    branch_id: str | None = None,
    category_ids: list[int] | None = None,
) -> None:
    """
    Downloads Retail CSV.

    Tries the faster direct API route first when categories + branch_id are
    supplied. If anything fails, falls back to the original browser-click export
    flow so the existing bot behaviour stays safe.
    """
    if categories and branch_id:
        try:
            search_and_download_csv_direct_api(
                page=page,
                csv_filename=csv_filename,
                categories=categories,
                branch_id=branch_id,
                category_ids=category_ids,
            )
            return
        except Exception as exc:
            ui_log(f"Direct API export failed, falling back to browser export: {exc}", "WARNING")

    close_open_dropdowns(page)

    _click_search_button(page)
    ui_log("Searching stock...", "INFO")

    _open_export_dropdown(page)

    ui_log("Exporting CSV from Retail...", "DOWNLOAD")
    _click_csv_export_option(page)

    download = _click_csv_download_link(page)

    dest_path = os.path.abspath(str(csv_filename))

    try:
        download.save_as(dest_path)
        debug_log("CSV downloaded successfully")
    except Exception as exc:
        import shutil

        orig_path = download.path()
        if orig_path and os.path.exists(orig_path):
            shutil.move(orig_path, dest_path)
            debug_log(f"CSV file renamed to {dest_path} using fallback.")
        else:
            raise Exception(f"CSV download fallback failed: {exc}")

    validate_downloaded_csv(dest_path)
    ui_log("CSV downloaded and verified", "DOWNLOAD")


def read_retail_csv(path: str | Path) -> pd.DataFrame:
    attempts = [
        {"encoding": "utf-16", "sep": None, "engine": "python"},
        {"encoding": "utf-16-le", "sep": None, "engine": "python"},
        {"encoding": "utf-8-sig", "sep": None, "engine": "python"},
        {"encoding": "cp1252", "sep": None, "engine": "python"},
    ]

    for opts in attempts:
        try:
            df_try = pd.read_csv(path, on_bad_lines="skip", **opts)
            header_text = " ".join(str(c) for c in df_try.columns)
            if "\\x00" not in repr(header_text) and "\x00" not in header_text:
                return df_try
        except Exception:
            pass

    return pd.read_csv(path, encoding="cp1252", sep=None, engine="python", on_bad_lines="skip")


def clean_csv_for_products(input_csv: str, output_csv: str) -> None:
    df = read_retail_csv(input_csv).dropna(how="all")

    df.columns = [
        str(col).replace("\x00", "").replace("\ufeff", "").strip()
        for col in df.columns
    ]

    cat_col = None
    qty_col = None

    for col in df.columns:
        clean_col = str(col).replace("\x00", "").replace("\ufeff", "").strip().lower()

        if clean_col == "category":
            cat_col = col

        if clean_col in {"qty", "quantity"}:
            qty_col = col

    if not cat_col:
        raise Exception(f"'Category' column not found in CSV. Columns: {list(df.columns)}")

    if not qty_col:
        logging.warning("'Qty' column not found. Creating Qty = 1 for each row.")
        qty_col = "Qty"
        df[qty_col] = 1

    cleaned = df[[cat_col, qty_col]].copy()
    cleaned.columns = ["Category", "Qty"]

    cleaned["Category"] = cleaned["Category"].astype(str).str.strip()
    cleaned["Qty"] = pd.to_numeric(cleaned["Qty"], errors="coerce").fillna(0).astype(int)

    cleaned.to_csv(output_csv, index=False, encoding="utf-8-sig", sep=",")
    debug_log(f"Cleaned CSV saved to {output_csv}")


def calculate_group_counts(cleaned_csv_path: str, group_map: dict) -> dict:
    """
    Counts stock from cleaned Retail CSV.

    Counts stock from cleaned Retail CSV.
    Uses exact normalised matching plus safe contains matching for minor Retail wording differences.
    """
    df = pd.read_csv(cleaned_csv_path, encoding="utf-8-sig", sep=",", on_bad_lines="skip")
    df.columns = [str(col).replace("\x00", "").replace("\ufeff", "").strip() for col in df.columns]

    if "Category" not in df.columns:
        raise Exception(f"No 'Category' column found in cleaned CSV. Columns: {list(df.columns)}")

    qty_col = "Qty" if "Qty" in df.columns else None

    if qty_col:
        df[qty_col] = pd.to_numeric(df[qty_col], errors="coerce").fillna(0).astype(int)
    else:
        qty_col = "__qty_fallback__"
        df[qty_col] = 1

    df["Category"] = df["Category"].astype(str).str.strip()
    df["_Category_Normalized"] = df["Category"].apply(normalize_tab_name)

    def category_matches(csv_norm: str, wanted_norm: str) -> bool:
        if not csv_norm or not wanted_norm:
            return False

        if csv_norm == wanted_norm:
            return True

        if len(wanted_norm) >= 10 and wanted_norm in csv_norm:
            return True

        if len(csv_norm) >= 10 and csv_norm in wanted_norm:
            return True

        return False

    group_counts = {}
    matched_indexes = set()

    for group, cat_list in group_map.items():
        wanted_norms = [normalize_tab_name(cat) for cat in cat_list if str(cat).strip()]

        mask = df["_Category_Normalized"].apply(
            lambda csv_norm: any(category_matches(csv_norm, wanted_norm) for wanted_norm in wanted_norms)
        )

        group_counts[group] = int(df.loc[mask, qty_col].sum())
        matched_indexes.update(df.loc[mask].index.tolist())

    group_counts["TOTAL"] = (
        group_counts.get("GROUP_A", 0)
        + group_counts.get("PRODUCT_GROUP", 0)
        + group_counts.get("GROUP_B", 0)
        + group_counts.get("GROUP_C", 0)
        + group_counts.get("EXCLUDED_GROUP", 0)
    )

    return group_counts


def get_cached_store_update_targets(worksheet, configured_group_map: dict, fallback_product_names: list[str]) -> dict:
    """
    Caches store sheet product rows and IN STOCK column briefly.

    This speeds up repeated runs because the bot does not need to scan the same
    store sheet layout from scratch every time.
    """
    desired_products = set()

    if configured_group_map:
        desired_products.update(str(p).strip().upper() for p in configured_group_map.keys())

    desired_products.update(str(p).strip().upper() for p in fallback_product_names)

    cached_layout = get_cached_store_layout(worksheet, list(desired_products))

    return {
        "instock_col": cached_layout["instock_col"],
        "product_rows": cached_layout["product_rows"],
    }


def update_google_sheet_from_csv(
    spreadsheet,
    csv_path: str,
    selected_store: str,
    fallback_product_names: list[str],
    configured_group_map: dict,
) -> int:
    worksheet = find_store_worksheet(spreadsheet, selected_store)
    debug_log(f"Updating Google Sheet tab: {worksheet.title}")

    targets = get_cached_store_update_targets(
        worksheet,
        configured_group_map,
        fallback_product_names,
    )

    instock_col = targets["instock_col"]
    product_rows = targets["product_rows"]

    group_counts = calculate_group_counts(csv_path, configured_group_map)

    normalized_counts = {
        normalize_tab_name(group): count
        for group, count in group_counts.items()
    }

    # Business rule: Grade F should always be written as 0, even if it is not in Category_Config.
    normalized_counts[normalize_tab_name("EXCLUDED_GROUP")] = 0

    updates = []

    for product_key, count in normalized_counts.items():
        row_number = product_rows.get(product_key)

        if row_number:
            updates.append({
                "range": f"{col_to_a1(instock_col)}{row_number}",
                "values": [[count]],
            })

    if updates:
        ws_batch_update(worksheet, updates)

    ui_log(f"Updated {len(updates)} rows", "SHEETS")
    return len(updates)


def delete_csv_files_after_success(*file_paths: str) -> None:
    """Deletes temporary CSV files after a successful inventory count run."""
    for file_path in file_paths:
        if not file_path:
            continue

        path_obj = Path(file_path)

        try:
            if path_obj.exists():
                path_obj.unlink()
        except Exception as exc:
            logging.warning(f"Could not delete CSV file {path_obj}: {exc}")


def validate_downloaded_csv(csv_filename: str) -> None:
    """
    Makes sure the downloaded CSV exists and is not empty.
    """
    path = Path(csv_filename)

    if not path.exists():
        raise Exception(f"CSV download failed. File was not created: {csv_filename}")

    size = path.stat().st_size

    if size < runtime.DOWNLOAD_MIN_BYTES:
        raise Exception(f"CSV download looks empty or incomplete: {csv_filename} ({size} bytes)")
