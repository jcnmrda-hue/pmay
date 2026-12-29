# PMAY NMRDA v9.5 – Taluka/Village Hardening Release

This release consolidates all Taluka/Village work into one control panel at the top of **Taluka-wise Progress**. The separate GPS upload route, Address/PIN mapping and OpenStreetMap mapping tools are removed.

**First setup:** apply the one-time DPR 1–6 baseline in the first collapsed section. **Daily operation:** upload only the latest GPS Village `.xlsx` in the second, expanded section. There is no separate GPS route.

All Taluka/Village totals, mapped/unmapped counts, village tables, detail panels, comparisons and coverage percentages use only applications with resolved current status exactly `Verified`. Rejected, Withdrawn, Pending, Not Verified, Received and other non-Verified statuses are excluded. CPSMS transfer statuses remain labelled as payment-source statuses, not PMAY application statuses.

The status resolver's SQL and Python implementations now agree for numeric and textual flags and punctuated `Not Verified` labels. Daily GPS conflict approval is bound to the uploaded file hash, current preview contents and latest GPS batch. A previous checkbox approval cannot be reused for a different workbook or changed preview.

DPR baseline is matched on exact Application Number, restricted to Verified applications, and checks both Applications and Beneficiary Master before updating. Daily GPS uses application-site coordinates, not construction-stage event coordinates. Both update paths preserve different existing locations unless explicit approval is given and audit prior/new values.

See `HARDENING_AND_RECONCILIATION_REPORT_16_12_2026.md` for source cross-checks, dry-run results, outstanding review records, database/key hashes and verification results.

Validation: 69 automated regression tests passed; `verify_installation.py` and `verify_status_resolution.py` passed; Python compilation passed. Production database and encryption key were not modified during tests.


## Taluka / Village Beneficiary Register extension – 21-12-2026

- Added a separate, multi-file Taluka-wise / Village-wise beneficiary source register to the existing Taluka-wise Progress page. No new navigation page is added.
- Seeded from 15 user-supplied Taluka/DPR Excel workbooks: 1,737 source rows, 1,186 unique Application Numbers, 1,182 unique complete Taluka/Village assignments, 2 source pair conflicts and 2 incomplete locations.
- The sidecar stores only Application Number, Taluka, Village, Gram Panchayat, duplicate flag and source trace fields. Applicant names, mobile numbers and addresses are discarded during ingestion.
- New files append idempotently by SHA-256 and are reconciled against current PMAY status on every refresh. Only currently Verified applications appear in reports.
- Repeated Application Numbers count once. Conflicting Taluka/Village pairs go to Review; Gram Panchayat-only differences are shown as `Multiple / Review`.
- Added Taluka-wise and Village-wise aggregate reports, CSV downloads, review queue and upload history.
- The backup routine now includes the sidecar register. The bundled-database Taluka analytics test computes its expected Verified population from the actual database instead of assuming 6,675.
- Removed the detailed Payment Sheet register note from Officer PDF output and associated project summary documentation; payment data tables and source processing remain in the application.
- Automated regression suite: 81 tests passed. Database and sidecar read-only checks passed.
