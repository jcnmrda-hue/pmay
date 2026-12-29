# Windows SQLite Test Cleanup Fix – v9.5.3

The v9.5.2 Windows test log reported `PermissionError: [WinError 32]` while `TemporaryDirectory.cleanup()` attempted to remove `pmay_workflow.db`.

Root cause: `workflow_status.build_application_workflow()` used `with sqlite3.connect(...)`. Python's SQLite connection context manager commits/rolls back but does not close the connection. The database/WAL handle therefore remained open on Windows.

Fix: the workflow reader now wraps the connection in `contextlib.closing`, ensuring the handle is released after the SELECT completes. A regression test immediately renames the database after the workflow query; this verifies that the file is no longer held open.

Run `run_all_tests.bat` from the project folder. This fix does not alter PMAY statuses, DPR links, geo-tag records, payment data or production database contents.
