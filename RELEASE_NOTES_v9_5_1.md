# PMAY NMRDA v9.5.1 – Stability Update

## Windows Error 206 / long installation paths
- Windows setup detects project paths longer than 90 characters.
- For long roots, it creates a project-specific virtual environment below `%LOCALAPPDATA%\PMAY\v9_5_<project-id>` instead of nesting `site-packages` beneath the long project path.
- The project-specific environment path is recorded in `.pmay_venv_path.txt` (machine-local and ignored by Git).
- Maintenance launchers (`doctor_windows.bat`, `backup_database.bat`, `run_all_tests.bat`, and `run_status_resolution_tests.bat`) use the same resolver.
- Existing database, sidecar beneficiary register and PII encryption key are not recreated or overwritten by this path change.

## Included PMAY functions
- Single Taluka-wise Progress work area with daily GPS upload and beneficiary source-register upload.
- Multi-file Taluka/Village beneficiary register with duplicate collapse and conflict/missing-location review.
- Verified-only progress scope and separate GPS conflict approval workflow.
- SQLite backup includes the primary PMAY database, matching PII key, Taluka/Village source register and geo-photo directory when present.

## Verification
- Unit tests in this build: 82 passed.
- Windows PowerShell installation and live Streamlit launch have not been executed in this Linux build environment; run `run_windows.bat` on the target Windows computer for the final workstation check.
