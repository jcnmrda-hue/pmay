from __future__ import annotations

from pathlib import Path
import sqlite3
from contextlib import closing

from status_rules import resolve_application_status, status_case_sql

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "pmay_integrated.db"

# This utility must never initialize/rebuild tables. Verification is read-only.
uri = DB.resolve().as_uri() + "?mode=ro"
all_ok = True
with closing(sqlite3.connect(uri, uri=True, timeout=15)) as conn:
    conn.row_factory = sqlite3.Row
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    print("SQLite integrity:", integrity)
    all_ok &= integrity == "ok"

    fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
    print("Foreign-key check:", "PASS" if not fk_errors else "CHECK REQUIRED")
    all_ok &= not fk_errors

    open_status_warnings = conn.execute(
        "SELECT COUNT(*) FROM data_issues WHERE issue_type='STATUS_CONFLICT' AND resolved=0"
    ).fetchone()[0]
    old_master_labels = conn.execute(
        "SELECT COUNT(*) FROM beneficiary_master WHERE application_status='Status Conflict'"
    ).fetchone()[0]
    print("Current application status:", "PASS" if open_status_warnings == 0 and old_master_labels == 0 else "CHECK REQUIRED")
    all_ok &= open_status_warnings == 0 and old_master_labels == 0

    sql_status = status_case_sql("a")
    sql_rows = conn.execute(
        f"SELECT {sql_status} AS resolved_status, COUNT(*) FROM applications a GROUP BY resolved_status"
    ).fetchall()
    sql_counts = {str(row[0]): int(row[1]) for row in sql_rows}
    python_counts: dict[str, int] = {}
    for row in conn.execute("SELECT * FROM applications").fetchall():
        status = resolve_application_status(dict(row))
        python_counts[status] = python_counts.get(status, 0) + 1
    parity = sql_counts == python_counts
    print("SQL / Python status calculation parity:", "PASS" if parity else "CHECK REQUIRED")
    all_ok &= parity

    app_count = conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
    master_linked = conn.execute(
        "SELECT COUNT(*) FROM beneficiary_master WHERE COALESCE(application_no,'')<>''"
    ).fetchone()[0]
    print(f"Applications: {app_count:,}; application-linked Master rows: {master_linked:,}")

print("Status verification:", "PASSED" if all_ok else "CHECK REQUIRED")
raise SystemExit(0 if all_ok else 1)
