# Release Notes — Executive Dashboard Rejected / Withdrawn Visibility

- Executive Dashboard and its Print / Save as PDF output now show separate aggregate status rows for Rejected and Withdrawn applications.
- Executive Dashboard total unique applications includes the complete application population, including Rejected and Withdrawn.
- Rejected/Withdrawn applicant names and related Geo-tag / payment records remain excluded from operational progress sections and all operational queues.
- DPR-wise, Geo-tagging, Payment & Fund and Taluka/Village operational report types retain the operational exclusion.
- Citizen Status Lookup continues to expose the selected application's official status.
- Added a regression assertion for both status rows and the Executive Dashboard Print / Save as PDF action.

## Validation in build environment

- `python -m py_compile app.py report_builder.py`: PASS
- `python -m unittest discover -s tests -v`: 136/136 PASS
- `python verify_installation.py`: PASS; SQLite integrity `ok`; required tables, NOC coverage and Verified-only taluka/source reconciliation passed.
- Generated Executive Dashboard HTML contains: Received 8,632; Verified 6,675; Pending 479; Rejected 1,271; Withdrawn 274 (snapshot values).
- The Executive Dashboard Print / Save as PDF control is present and uses the same HTML.
- Live browser rendering on the user's Windows machine remains to be confirmed.
