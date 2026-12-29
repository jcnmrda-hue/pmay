# PMAY NMRDA v9.5.3 – Windows NOC Test Cleanup Fix

## Error addressed

The startup log showed `PermissionError: [WinError 32]` from `TemporaryDirectory.cleanup()` in two NOC tests. The NOC status assertions had passed; cleanup failed because the test used `with sqlite3.connect(...)`. Python's built-in SQLite connection context manager commits or rolls back a transaction, but does not close the connection/file handle.

## Code change

`tests/test_noc_tracking.py` now wraps both test-only SQLite connections (`pmay_integrated.db` and `taluka_village_beneficiary_register.db`) in `contextlib.closing(...)`, while retaining the transaction context inside. This explicitly closes the file handles before `tearDown()` removes the temporary directory.

No PMAY application logic, NOC status logic, beneficiary data, SQLite database, Aadhaar encryption key, or source register data has been changed by this test cleanup fix.

## Apply the small patch

1. Close any running PMAY Dashboard window.
2. Extract `PMAY_NMRDA_v9_5_3_Windows_NOC_Test_Cleanup_Patch.zip` into the existing project folder, allowing it to overwrite `PMAY_NMRDA_v9_5_3/tests/test_noc_tracking.py`.
3. Do not replace `data/pmay_integrated.db`, `data/security/pmay_pii.key`, or other data files.
4. Run `run_windows.bat`. The startup script will run the complete regression suite before starting Streamlit.

Alternatively, run `run_all_tests.bat` after the project environment has been created.

## Verification performed for this package

- NOC tracking tests: 11 passed.
- Full project unittest suite: 102 passed.
- Python syntax compilation: passed.

The test suite was run in the build environment, not on the user's Windows workstation. The updated test uses explicit SQLite handle closure to address the Windows-specific deletion lock in the supplied error log.
