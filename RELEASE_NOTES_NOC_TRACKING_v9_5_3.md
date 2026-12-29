# PMAY NMRDA v9.5.3 — Individual NOC Tracking Patch

## Implemented

- Added application-number based NOC register for all distinct PMAY application and beneficiary records.
- Each row classifies the record as Applicant, Beneficiary, or Applicant + Beneficiary; shared application numbers are counted once.
- Added Pending / Received status, NOC date, Gram Panchayat-wise reporting, reference number, remarks and operator audit history.
- Added Dashboard KPI cards and an NOC Tracking navigation page.
- Added Taluka-wise, composite Taluka + Village-wise, Gram Panchayat-wise, DPR-wise, role-wise and application-level Received/Pending reports.
- Added individual editable status grid and XLSX / XLS / CSV bulk import by Application Number.
- Added complete Excel register / offline update template downloads.
- Added source abstract consistency validation and installation verification of NOC table coverage.
- Added eleven unit tests; full regression suite now contains 102 tests.

## Data safety

- NOC schema creation is a non-destructive migration at dashboard startup.
- Existing application status and source membership flags are not modified by NOC updates.
- NOC status is independent of PMAY application status.
- Only explicit per-Application Number updates or imports can mark a record Received. Aggregate PDF totals are not used to assign individual receipt status.
- Keep the existing production `pmay_integrated.db` and its matched `pmay_pii.key`, along with `taluka_village_beneficiary_register.db`. Do not replace them with the copies in this update ZIP.

## Validation in build environment

- Python bytecode compilation: PASS.
- NOC unit tests: 11 / 11 PASS.
- Full regression test suite: 102 / 102 PASS.
- Full Streamlit browser runtime: not run in this build environment because the Streamlit package is not installed here. Run `run_windows.bat` on the authorised Windows workstation, then `run_all_tests.bat`.

## Source PDF reconciliation warning

The nine visible Taluka rows in the 22-12-2026 abstract sum to 4,461 / 2,904 / 1,557, while the printed Grand Total is 8,358 / 5,354 / 2,957. In addition, the printed Grand Total has a 47-record Received + Pending gap. The software displays this mismatch for verification and does not invent individual NOC Received records from the aggregate report.
