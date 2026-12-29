# PMAY NMRDA v9.5.3 – Windows SQLite Handle Cleanup Fix

## Fix for user-reported test errors

- Fixed `workflow_status.build_application_workflow()` to explicitly close its SQLite read connection using `contextlib.closing`.
- Python's built-in SQLite connection context manager commits or rolls back but does not close the file handle. On Windows, the unclosed handle prevented `TemporaryDirectory` from removing `pmay_workflow.db`, producing `PermissionError: [WinError 32]`.
- Added a regression test that runs the workflow query and then renames the database file. This exercises the file-release behavior expected by Windows.
- No workflow logic, application status, DPR membership, geotag records, payment data, or production database contents were changed.

## Run tests on Windows

From the extracted project directory, run `run_all_tests.bat`, or run:

```bat
.venv\Scripts\python.exe -m unittest discover -s tests -v
.venv\Scripts\python.exe verify_installation.py
```

The test suite should report 91 tests passing. The Windows workstation should still execute the supplied test launcher to confirm its local Python installation and environment.

## Validation performed for this package

- Python compilation: passed.
- Full regression suite: **91 tests passed** in the build environment.
- `verify_installation.py`: passed; SQLite integrity `ok`, required schema present, no duplicate application+DPR links, no invalid coordinates marked valid, no open data issues, and Verified-only reconciliation passed.
- Target user's Windows startup/test run: not performed from this build environment; run `run_all_tests.bat` after extraction to confirm on that workstation.
