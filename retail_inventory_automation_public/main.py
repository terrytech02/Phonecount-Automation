from pathlib import Path

from components.config import (
    DATA_DIR,
    TEMP_DIR,
    LOG_DIR,
    SCREENSHOT_DIR,
    PLAYWRIGHT_DIR,
)

for folder in [
    DATA_DIR,
    TEMP_DIR,
    LOG_DIR,
    SCREENSHOT_DIR,
    PLAYWRIGHT_DIR,
]:
    Path(folder).mkdir(parents=True, exist_ok=True)

from components.logging_setup import setup_file_logging

setup_file_logging()

def main() -> None:
    from components.engine import main as engine_main
    engine_main()