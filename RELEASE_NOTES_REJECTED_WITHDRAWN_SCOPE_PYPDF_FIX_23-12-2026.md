# Release Notes — 23-12-2026

Dashboard footer is corrected to display v9.5.3.

## Rejected / Withdrawn operational scope
- Added an explicit operational exclusion rule for PMAY application statuses `Rejected` and `Withdrawn`.
- Excluded the statuses from default application workflow rows, NOC tracking views and updates, Taluka/Village mapping previews, Taluka/Village beneficiary summaries, installment payment eligibility, operational reports, and officer exports.
- Executive Dashboard and its Print / Save as PDF report now include separate aggregate rows for `Rejected applications` and `Withdrawn applications`; the total unique application population also includes these statuses.
- Individual rejected/withdrawn applicant names and their Geo-tag/payment records remain excluded from the Executive Dashboard's operational progress sections.
- Citizen Status Lookup explicitly opts in for the selected Application Number so citizens/officers can still see the official current status.
- Existing source application rows and audit/NOC history are retained; no source records are deleted.

## PDF dependency fix
- Added pinned `pypdf==5.9.0` to `requirements.txt` because `tests/test_operational_report_pdf.py` imports `pypdf.PdfReader`.
- Added `reportlab` and `pypdf` to environment diagnostics.
- Added regression coverage confirming Executive Dashboard / PDF status visibility while operational report kinds, queues and detail records remain excluded.
- Added regression coverage for package dependency pinning and excluded-status workflow behavior.

## Validation in build environment
- `python -m unittest discover -s tests -v`: 136 tests passed.
- `python verify_installation.py`: PASSED; SQLite integrity `ok`; no missing required tables; 8,699 NOC records/8,699 unique source IDs; no invalid/orphan NOC rows; Taluka Verified-only reconciliation passed.
- Python `diagnostics.py` could not report the build container as READY because the container does not have the runtime packages Streamlit and xlrd installed. Both remain pinned in `requirements.txt` and are installed by the Windows launcher before running tests.
- Live Streamlit browser startup remains to be confirmed on the user's Windows computer.
