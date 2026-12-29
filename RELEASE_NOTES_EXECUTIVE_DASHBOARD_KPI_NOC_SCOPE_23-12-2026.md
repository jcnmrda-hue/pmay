# PMAY NMRDA v9.5.3 — Executive Dashboard KPI / NOC Scope Separation

**Date:** 23 December 2026

## Changes

- Added **Rejected** and **Withdrawn** to the main Executive Dashboard KPI row, giving six cards: Total Unique Applications, Received, Verified, Pending, Rejected, Withdrawn.
- Kept Rejected and Withdrawn aggregate progress rows in the Executive Dashboard. No applicant names are exposed in this report.
- Removed NOC metrics and the Open NOC Tracking quick button from the main Overview Dashboard.
- Kept NOC Received/Pending counts, drill-downs, and editing exclusively in the dedicated NOC Tracking sidebar page.
- Executive Dashboard HTML and its Print / Save as PDF action share the same output, so the PDF also contains six KPI cards and no NOC panel data.
- Other operational reports retain their four-card layout; Rejected and Withdrawn are not reintroduced into operational populations.

## Validation

- Python compile check: passed for `app.py` and `report_builder.py`.
- Unit/regression suite: **139 / 139 passed**.
- Installation verifier: passed.
- SQLite integrity: `ok`.
- Bundled Executive Dashboard HTML: six KPI cards; Rejected 1,271; Withdrawn 274; no NOC text.
- Chromium visual preview: six KPI cards rendered; NOC not present in body.
- Executive Dashboard PDF: **one A4 landscape page**; Rejected and Withdrawn visible; no NOC text.

## Scope

Rejected and Withdrawn remain in the official application-status overview and Citizen Status Lookup. They remain excluded from Taluka/Village/DPR mapping, NOC processing, Geo-tagging and installment-payment operational queues.
