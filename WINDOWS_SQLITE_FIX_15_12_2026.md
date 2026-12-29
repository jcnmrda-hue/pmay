# Windows SQLite Cleanup Fix – 15 December 2026

The active daily GPS Taluka/Village update test suite explicitly closes temporary SQLite database handles before temporary-directory cleanup. This avoids `PermissionError: [WinError 32]` on Windows. Production `data/pmay_integrated.db` and `data/security/pmay_pii.key` are preserved.
