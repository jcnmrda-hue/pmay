"""Safe deployment diagnostics for PMAY NMRDA v9.5.

Prints versions, file presence, SQLite integrity and aggregate row counts only.
Never prints application identifiers, mobile numbers, Aadhaar numbers or ciphertext.
"""
from __future__ import annotations

import importlib
import importlib.metadata
import os
import shutil
import sqlite3
from contextlib import closing
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "pmay_integrated.db"
KEY_PATH = ROOT / "data" / "security" / "pmay_pii.key"
REQUIRED_MODULES = {
    "streamlit": "streamlit",
    "pandas": "pandas",
    "plotly": "plotly",
    "openpyxl": "openpyxl",
    "xlrd": "xlrd",
    "cryptography": "cryptography",
    "reportlab": "reportlab",
    "pypdf": "pypdf",
}
REQUIRED_FILES = [
    ROOT / "app.py",
    ROOT / "pmay_engine.py",
    ROOT / "master_engine.py",
    ROOT / "report_builder.py",
    ROOT / "taluka_analytics.py",
    ROOT / "gps_daily_taluka_update.py",
    ROOT / "dpr_location_baseline.py",
    ROOT / "requirements.txt",
]


def main() -> int:
    errors: list[str] = []
    print("PMAY NMRDA v9.5 – Environment Check")
    print("=" * 46)
    print(f"Operating system: {sys.platform}")
    print(f"Python: {sys.version.split()[0]}")
    if not ((3, 11) <= sys.version_info[:2] <= (3, 13)):
        errors.append("Use Python 3.11, 3.12 or 3.13 for this release.")

    print("\nRuntime packages:")
    for module, dist in REQUIRED_MODULES.items():
        try:
            importlib.import_module(module)
            version = importlib.metadata.version(dist)
            print(f"  OK  {module}: {version}")
        except Exception as exc:  # safe exception class only; no environment values
            print(f"  FAIL {module}: {type(exc).__name__}")
            errors.append(f"Package unavailable: {module}")

    print("\nProject files:")
    for path in REQUIRED_FILES:
        ok = path.is_file()
        print(f"  {'OK  ' if ok else 'FAIL'} {path.relative_to(ROOT)}")
        if not ok:
            errors.append(f"Missing project file: {path.name}")

    print("\nData store:")
    print(f"  Database present: {'YES' if DB_PATH.is_file() else 'NO'}")
    print(f"  Encryption key present: {'YES' if KEY_PATH.is_file() and KEY_PATH.stat().st_size >= 32 else 'NO'}")
    if not DB_PATH.is_file():
        errors.append("Database file is missing.")
    if not KEY_PATH.is_file() or KEY_PATH.stat().st_size < 32:
        errors.append("Encryption key is missing or invalid. Restore the matching key with the database.")

    if DB_PATH.is_file():
        try:
            with closing(sqlite3.connect(str(DB_PATH), timeout=15)) as conn:
                integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                print(f"  SQLite integrity: {integrity}")
                if integrity != "ok":
                    errors.append("SQLite database integrity check failed.")
                tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                for table in ("applications", "beneficiary_dpr", "application_geo_tags", "geo_tags", "payment_sheet_register"):
                    if table in tables:
                        count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                        print(f"  {table}: {count:,} rows")
                    else:
                        errors.append(f"Database table missing: {table}")
        except Exception as exc:
            print(f"  FAIL database check: {type(exc).__name__}")
            errors.append("Could not read the SQLite database.")

    free_gb = shutil.disk_usage(ROOT).free / (1024**3)
    print(f"\nFree disk space: {free_gb:.1f} GB")
    if free_gb < 1.0:
        errors.append("Less than 1 GB free disk space. Free space before starting the app.")

    print("\nResult:", "READY" if not errors else "NOT READY")
    for item in errors:
        print(" -", item)
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
