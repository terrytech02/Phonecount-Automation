from __future__ import annotations

import logging
import re

from components.config import TEMP_DIR
import components.runtime as runtime


def ui_log(message: str, level: str = "INFO") -> None:
    prefixes = {
        "INFO": "[*]",
        "SUCCESS": "[+]",
        "WARNING": "[!]",
        "ERROR": "[X]",
        "WAIT": "[...]",
        "STORE": "[STORE]",
        "DOWNLOAD": "[CSV]",
        "SHEETS": "[SHEETS]",
        "CONFIG": "[CONFIG]",
    }
    logging.info(f"{prefixes.get(level.upper(), '[*]')} {message}")


def ui_section(title: str) -> None:
    logging.info(f"===== {title.upper()} =====")


def ui_boot(message: str) -> None:
    logging.info(f"[BOOT] {message}")


def ui_ok(message: str) -> None:
    logging.info(f"[OK] {message}")


def ui_wait(message: str) -> None:
    logging.info(f"[...] {message}")


def ui_error(message: str) -> None:
    logging.info(f"[ERROR] {message}")


def debug_log(message: str) -> None:
    if runtime.DEBUG_LOGS:
        logging.info(f"[DEBUG] {message}")


def normalize_tab_name(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value).upper().strip())


def safe_filename_store(store_name: str) -> str:
    safe_name = re.sub(r"[^A-Za-z0-9]+", "_", store_name.strip()).strip("_")
    return str(TEMP_DIR / f"{safe_name}_inventory_count.csv")


def col_to_a1(col_num: int) -> str:
    result = ""
    while col_num:
        col_num, remainder = divmod(col_num - 1, 26)
        result = chr(65 + remainder) + result
    return result
