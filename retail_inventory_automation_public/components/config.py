import os
from pathlib import Path

# =========================================================
# PROJECT PATHS
# =========================================================

BASE_DIR = Path(__file__).resolve().parent.parent

AUTH_DIR = BASE_DIR / "auth"
DATA_DIR = BASE_DIR / "data"

TEMP_DIR = DATA_DIR / "temp"
LOG_DIR = DATA_DIR / "logs"
SCREENSHOT_DIR = DATA_DIR / "error_screenshots"
PLAYWRIGHT_DIR = DATA_DIR / "playwright_user_data"

TOKEN_FILE = AUTH_DIR / "token.pickle"
CREDENTIALS_FILE = AUTH_DIR / "credentials.json"

USER_DATA_DIR = str(PLAYWRIGHT_DIR)


# =========================================================
# GOOGLE SHEETS
# =========================================================

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
SPREADSHEET_ID = os.getenv("SPREADSHEET_ID", "YOUR_SPREADSHEET_ID")