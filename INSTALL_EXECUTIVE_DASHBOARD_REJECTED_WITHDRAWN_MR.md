# PMAY NMRDA v9.5.3 — Executive Dashboard Rejected/Withdrawn Visibility Update

## Scope

- Executive Dashboard screen and its Print / Save as PDF output include separate aggregate rows for `Rejected applications` and `Withdrawn applications`.
- The Executive Dashboard total unique application denominator includes all current application statuses.
- Rejected and Withdrawn applicant details and associated Geo-tag/payment events remain excluded from operational sections and queues.
- Taluka/Village/DPR operational mapping, NOC, Geo-tagging, installment/payment queues and operational reports remain Verified/eligible-only as previously configured.
- Citizen Status Lookup continues to show the selected application's official Rejected or Withdrawn status.
- No application rows, source flags, NOC history, beneficiary rows, payment rows, or Aadhaar encryption keys are deleted or rebuilt by this UI/report update.

## Apply to an existing installation

1. Stop the PMAY Dashboard.
2. Back up `data/pmay_integrated.db`, `data/security/pmay_pii.key`, and `data/taluka_village_beneficiary_register.db` together.
3. Extract the patch ZIP.
4. Copy the files under `PMAY_NMRDA_v9_5_3/` into the matching paths of the existing project, replacing only the included code/test/documentation files.
5. Run `run_all_tests.bat` (or `python -m unittest discover -s tests -v`).
6. Run `verify_installation.py`, then start with `run_windows.bat`.

## Important

Use the patch for an existing installation. Do not replace the live database or its matching Aadhaar encryption key. The Executive Dashboard PDF is produced from the same report HTML as the Executive Dashboard screen; use its **Print / Save as PDF** button.
