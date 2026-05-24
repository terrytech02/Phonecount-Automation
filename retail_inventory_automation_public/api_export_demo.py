import json
import time
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright
import os

# =========================================================
# CONFIG
# =========================================================

PORTAL_URL = os.getenv("PORTAL_URL", "https://example-portal.local/stock-searches#/box-search")

EXPORT_URL = os.getenv("EXPORT_URL", "https://example-portal.local/StockSearches/ExportBoxSearchToCSV")

PLAYWRIGHT_USER_DATA = "./data/playwright_user_data"

OUTPUT_CSV = "example_export.csv"

# Example test payload
# Replace with your real categories/categoryIds if needed.
PAYLOAD = {
    "categories": [
        "Example Category A",
        "Example Category B",
        "Example Category C",
    ],
    "categoryIds": [
        1001,
        1002,
        1003,
    ],
    "branchIds": [
        "1"
    ],
    "sortColumn": "boxname",
    "sortDirection": "asc",
    "firstRecord": 0,
    "count": 2147483647,
    "authCode": None,
    "sharingEmailaddress": None,
}

# =========================================================
# START
# =========================================================

print("[TEST] Opening Chromium only for session cookies.")
print("[NOTE] If the page spins forever, do NOT worry.")
print("[NOTE] Press ENTER after you know the profile is logged in.")

with sync_playwright() as p:
    context = p.chromium.launch_persistent_context(
        PLAYWRIGHT_USER_DATA,
        headless=False,
    )

    page = context.new_page()

    try:
        page.goto(PORTAL_URL, wait_until="domcontentloaded", timeout=15000)
    except Exception:
        pass

    input(
        "[TEST] Make sure you are logged into the portal in this browser, then press ENTER here..."
    )

    # =====================================================
    # COPY PLAYWRIGHT COOKIES -> REQUESTS SESSION
    # =====================================================

    session = requests.Session()

    cookies = context.cookies()

    for cookie in cookies:
        try:
            session.cookies.set(
                cookie["name"],
                cookie["value"],
                domain=cookie.get("domain"),
                path=cookie.get("path"),
            )
        except Exception:
            pass

    print(f"[TEST] Copied {len(cookies)} browser cookies into requests session.")

    # =====================================================
    # HEADERS
    # =====================================================

    headers = {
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

    # =====================================================
    # EXPORT REQUEST
    # =====================================================

    print("[TEST] Sending direct ExportBoxSearchToCSV request...")

    response = session.post(
        EXPORT_URL,
        headers=headers,
        json=PAYLOAD,
        timeout=120,
    )

    print(f"[TEST] Export status: {response.status_code}")
    print(f"[TEST] Export content-type: {response.headers.get('content-type')}")

    response.raise_for_status()

    # Save raw debug response
    Path("retail_export_response_debug.json").write_text(
        response.text,
        encoding="utf-8",
    )

    print("[DEBUG] Export response saved to: retail_export_response_debug.json")

    # =====================================================
    # PARSE RESPONSE
    # =====================================================

    try:
        data = response.json()
    except Exception:
        print("[ERROR] Export response was not valid JSON.")
        print(response.text)
        raise

    download_url = None

    # Try common fields
    possible_fields = [
        "downloadUrl",
        "DownloadUrl",
        "url",
        "Url",
    ]

    for field in possible_fields:
        value = data.get(field)

        if value:
            download_url = value
            break

    # Build manually from GUIDs
if not download_url:
    boxes_guid = (
        data.get("boxesReportFileGuid")
        or data.get("BoxesReportFileGuid")
        or data.get("Guid")
        or data.get("guid")
    )

    file_guid = (
        data.get("fileGuid")
        or data.get("FileGuid")
        or boxes_guid
    )

    if boxes_guid and file_guid:
        download_url = (
            "https://example-portal.local/"
            "stock-searches/DownloadCSV"
            f"?boxesReportFileGuid={boxes_guid}"
            f"&fileGuid={file_guid}"
        )

    if not download_url:
        print("[ERROR] Could not find download URL in export response.")
        print(json.dumps(data, indent=2))
        raise Exception("Download URL not found.")

    print(f"[TEST] Download URL detected: {download_url}")

    # =====================================================
    # DOWNLOAD RETRY LOOP
    # =====================================================

    success = False

    for attempt in range(1, 16):
        print(f"[TEST] Download attempt {attempt}/15")

        download_response = session.get(
            download_url,
            headers=headers,
            timeout=120,
        )

        content_type = (
            download_response.headers.get("content-type", "")
            .lower()
        )

        content_length = len(download_response.content)

        print(f"[TEST] Status: {download_response.status_code}")
        print(f"[TEST] Content-Type: {content_type}")
        print(f"[TEST] Bytes: {content_length}")

        # Success conditions
        if (
            "csv" in content_type
            or content_length > 500
        ):
            with open(OUTPUT_CSV, "wb") as f:
                f.write(download_response.content)

            print(f"[OK] Direct API CSV saved to: {Path(OUTPUT_CSV).resolve()}")
            success = True
            break

        print("[TEST] CSV not ready yet. Waiting 2 seconds...")
        time.sleep(2)

    if not success:
        print("[ERROR] CSV export never became ready.")

try:
    context.close()
except Exception:
    pass