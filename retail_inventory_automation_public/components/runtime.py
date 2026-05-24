from __future__ import annotations
import os

from components.config import (
    TEMP_DIR,
    USER_DATA_DIR,
    TOKEN_FILE,
    CREDENTIALS_FILE,
    SCREENSHOT_DIR,
)

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
PORTAL_URL = os.getenv("PORTAL_URL", "https://example-portal.local/stock-searches#/box-search")

SPREADSHEET_ID = os.getenv("SPREADSHEET_ID", "YOUR_SPREADSHEET_ID")

DASHBOARD_WORKSHEET_NAME = os.getenv("DASHBOARD_WORKSHEET_NAME", "Dashboard")
STORES_CONFIG_WORKSHEET_NAME = "Store_Config"
CATEGORY_CONFIG_WORKSHEET_NAME = "Category_Config"

STATUS_CELL = "B4"
LAST_UPDATE_CELL = "C3"
CURRENT_STORE_CELL = "E3"

RESTART_BOT_CELL = "D12"
CLEAR_QUEUE_CELL = "D13"

# Dashboard progress/detail message box on Main sheet.
# In your layout this is the merged-looking box B11:E11.
DASHBOARD_DETAIL_RANGE = "B11:E11"
ERROR_MESSAGE_RANGE = DASHBOARD_DETAIL_RANGE

# Runtime state (shared across modules)
STOCK_PAGE = None
BROWSER_CONTEXT = None

_CACHED_DASHBOARD_WS = None
_CACHED_SPREADSHEET_ID = None
_CACHED_CATEGORY_CONFIG = None
_CACHED_CATEGORY_CONFIG_TIME = 0
CATEGORY_CONFIG_CACHE_SECONDS = 300
_CACHED_STORE_CONFIGS = None
_CACHED_STORE_CONFIGS_TIME = 0
_CACHED_STORE_DEFAULTS = None
STORE_CONFIG_CACHE_SECONDS = 300
_STORE_SHEET_LAYOUT_CACHE: dict = {}
STORE_SHEET_LAYOUT_CACHE_SECONDS = 300

ONE_STORE_AT_A_TIME = True

_CURRENT_RUNNING_STORE = None
_COMPLETED_STORE_COOLDOWN: dict = {}

# Dashboard write throttles/caches to reduce Google Sheets 429 quota errors.
_LAST_DASHBOARD_STATUS_SIGNATURE = None
_LAST_DASHBOARD_STATUS_WRITE_TIME = 0
_LAST_QUEUE_STATUS_SIGNATURE = None
_LAST_QUEUE_STATUS_WRITE_TIME = 0
DASHBOARD_STATUS_MIN_REPEAT_SECONDS = 45
QUEUE_STATUS_MIN_WRITE_SECONDS = 60
_LAST_CONFIG_DISPLAY_SIGNATURE = None
_LAST_CONFIG_DISPLAY_WRITE_TIME = 0
CONFIG_DISPLAY_MIN_REPEAT_SECONDS = 120
DASHBOARD_VALUES_CACHE_SECONDS = 12
_CACHED_DASHBOARD_VALUES = None
_CACHED_DASHBOARD_VALUES_TIME = 0
LOW_QUOTA_MODE = True

# Direct API mode.
# False means: if the API export cannot run because Category_Config column C IDs
# are missing/invalid, stop with a clear error instead of clicking branch/category UI.
ALLOW_BROWSER_CLICK_FALLBACK = False

_WAITING_FOR_STORE_LOGGED = False
_STOP_AFTER_CURRENT_STORE = False

POLL_SECONDS = 2
SHEETS_QUOTA_COOLDOWN_SECONDS = 75

DEBUG_LOGS = False
KEEP_DEBUG_CSVS = False  # Disabled: no category summary/unmatched CSVs are created
QUIET_WAITING_LOGS = True

CATEGORY_CLICK_DELAY = 0.12
SHORT_WAIT = 0.45
PAGE_WAIT = 0.8
BRANCH_SELECT_WAIT = 1.5

MY_Retail_BRANCHES = {
    "STORE_A": {"name": "Store A", "value": "80"},
    "STORE_B": {"name": "Store B", "value": "120"},
    "STORE_C": {"name": "Store C", "value": "139"},
    "STORE_D": {"name": "Store D", "value": "94"},
    "STORE_E": {"name": "Store E", "value": "158"},
}

DEFAULT_TIMEOUT_MS = 30000
SHORT_TIMEOUT_MS = 10000
PORTAL_LOAD_RETRIES = 3
STORE_RUN_RETRIES = 2
DOWNLOAD_MIN_BYTES = 50

BRANCH_DROPDOWN_SELECTOR = (
    "#collapseOne > div > div > div:nth-child(2) > "
    "div.selection.multiple.search.branchDropDown.ui.dropdown.ng-isolate-scope"
)

CATEGORY_DROPDOWN_SELECTOR = (
    "#collapseOne > div > div > div:nth-child(3) > "
    "div.selection.multiple.search.categoryDropDown.ui.dropdown.ng-isolate-scope"
)

SEARCH_BUTTON_SELECTOR = (
    "#boxSearch > div.col-md-12 > div.col-md-12 > div > span:nth-child(1) > input"
)

EXPORT_BUTTON_SELECTOR = (
    "#boxSearch > div:nth-child(2) > div.col-md-12.padding10 > "
    "div.BoxExportBtn.pull-right > div > div"
)

CSV_EXPORT_OPTION_SELECTOR = (
    "#boxSearch > div:nth-child(2) > div.col-md-12.padding10 > "
    "div.BoxExportBtn.pull-right > div > div > div.menu.transition.visible > "
    "div > div:nth-child(2)"
)

CSV_DOWNLOAD_LINK_SELECTOR = (
    "#frm-common-popup > div > div > div.modal-body > "
    "div.modal-body-text.paddingbootom15 > a"
)
