# PMAY NMRDA v9.5.3 – One-Time Setup / Cross-Computer Deployment Verification

## Added deployment files

- `run_windows.bat` – one-click Windows start wrapper.
- `setup_and_run_windows.ps1` – detects Python 3.11–3.13, installs official Python 3.13.17 for the current user when missing, checks the installer SHA-256, creates/reuses `.venv` for short roots or a short per-project environment under `%LOCALAPPDATA%\PMAY` for long roots (Windows Error 206 protection), installs pinned direct dependencies, runs `pip check`, diagnostics and tests, then starts Streamlit.
- `Dockerfile` + `docker-compose.yml` – cross-platform Docker packaging for Windows/macOS/Linux without host Python.
- `start_docker_windows.bat`, `start_docker_mac_linux.sh` – Docker startup helpers.
- `run_local_mac_linux.sh` – native Python option for macOS/Linux.
- `diagnostics.py` + `doctor_windows.bat` – environment/database/key checks with no personal-number values in output.
- `RUN_ON_ANY_COMPUTER_MR.md` – operator setup and troubleshooting guide.

## Runtime selection

- Native Windows setup: Python 3.11, 3.12 or 3.13; if none is found, download Python 3.13.17 Windows x64 installer from python.org and verify SHA-256 before installation.
- Pinned direct application dependencies: Streamlit 1.68.0, pandas 2.2.3, Plotly 6.5.2, openpyxl 3.1.5, xlrd 2.0.1, cryptography 46.0.4.
- Docker uses Python 3.13 slim image and installs the same pinned requirements.
- Default web access is localhost-only. Docker port is explicitly bound to `127.0.0.1`.
- Database and matching `data/security/pmay_pii.key` stay in persistent `./data` storage.

## Checks completed in this packaging environment

- Python compile check for all main project modules and `diagnostics.py`: passed.
- Unit test suite: 90 tests passed, including eight application-workflow tests.
- `verify_installation.py`: PASSED, including read-only Verified workflow reconciliation and queue counts.
- SQLite `PRAGMA integrity_check`: `ok`.
- Application, DPR, geo-tag, construction-stage, payment-sheet and CPSMS aggregates reconcile to source tables.
- Docker Compose file parsed successfully as YAML.
- Deployment package static tests validate local-only port, persistent data, pinned direct dependencies and launch scripts. The long-path virtual-environment resolver is included; actual Windows launch still requires a workstation smoke test.

## Checks not possible here

This build environment is Linux and does not have Windows PowerShell, Docker Engine or Streamlit installed. Therefore the Windows bootstrapper was not executed on an actual Windows workstation, the Docker image was not built/launched, and the interactive browser UI was not smoke-tested here. The package includes automated checks and the scripts to perform those runtime checks on the target computer. Do not treat a successful source/test pass as a completed Windows/Docker live-launch test.

## Important deployment scope

This is a local-use desktop website package. It is not a central multi-user public website deployment. To serve multiple computers from one URL, deploy on an approved office server with identity authentication, roles, HTTPS, network controls, audit logging, backups and IT-security review. Do not expose the local prototype directly to the Internet.

## Version 9.5.2 workflow update

- Verified applications without a valid application-level geo-tag appear in `Pending for Geotagging`.
- Verified applications absent from the official DPR beneficiary register appear in `Not in DPR`; a valid geo-tag changes only the geo-tag state, not DPR membership.
- A construction-stage geo-tag without linked payment/process status appears in `Pending for Payment & Process`. Linked success, process-completed-list, pending and failed/returned records are kept distinct.
- Citizen Status Lookup now shows the separate DPR / application geo-tag / construction-stage / payment workflow. The original PMAY Citizen Status remains unchanged.
- Application geotagging register filename/column detection accepts Application ID / Application Number with Latitude and Longitude.

## v9.5.3 Windows SQLite cleanup fix

The workflow dashboard now explicitly closes its SQLite read connection. This fixes the Windows `WinError 32` temporary database cleanup error reported by the v9.5.2 test run. Run `run_all_tests.bat` after extracting the new release.
