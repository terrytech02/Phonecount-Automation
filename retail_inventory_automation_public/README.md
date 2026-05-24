# Retail Inventory Automation System

A portfolio-safe automation project demonstrating a Python-based inventory export and reporting workflow.

This project showcases:

- Direct API export requests using authenticated browser sessions
- Playwright browser automation for session handling
- Google Sheets integration
- CSV cleaning and inventory counting
- Retry and fallback handling
- Runtime caching to reduce API calls
- Dashboard-style queue/status updates
- Modular Python architecture

## Why this project exists

The goal is to reduce repetitive manual stock reporting by automating the export, cleaning, counting, and spreadsheet update process.

The public version has been sanitised. Real portal URLs, spreadsheet IDs, store names, branch IDs, credentials, exported files, logs, and browser sessions have been removed or replaced with placeholders.

## Architecture

```text
retail_inventory_automation_public/
├── main.py
├── api_export_demo.py
├── components/
│   ├── browser.py
│   ├── categories.py
│   ├── config.py
│   ├── csv_tools.py
│   ├── dashboard.py
│   ├── engine.py
│   ├── logging_setup.py
│   ├── portal.py
│   ├── runtime.py
│   ├── sheets.py
│   ├── store_runner.py
│   └── utils.py
├── .env.example
├── .gitignore
└── requirements.txt
```

## Main workflow

1. Read selected branch/store from a dashboard sheet.
2. Load category configuration from a config sheet.
3. Build a direct API export payload.
4. Download the CSV export.
5. Clean and group the CSV data.
6. Update the reporting sheet.
7. Mark the dashboard run as complete.

## Security note

This repository is a sanitised portfolio version. Before using it in a real environment, configure your own:

- spreadsheet ID
- OAuth credentials
- portal URLs
- branch/store IDs
- category IDs
- dashboard layout

Never commit real credentials, tokens, browser profiles, logs, screenshots, or production CSV exports.

## Technologies

- Python
- Playwright
- Requests
- Pandas
- Google Sheets API
- CSV processing
