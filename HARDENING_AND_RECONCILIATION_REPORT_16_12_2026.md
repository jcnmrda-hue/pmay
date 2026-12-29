# PMAY NMRDA v9.5 – Full Taluka/Village Hardening & Reconciliation

**Build date:** 16 December 2026

## 1. Single Taluka/Village control panel

- The daily GPS Village Excel uploader is embedded at the top of **Taluka-wise Progress**.
- The one-time DPR 1–6 starting baseline is in the same panel and is shown first, collapsed by default. Apply this once before the first daily GPS update.
- After initial setup, daily work uses only the GPS Village `.xlsx` upload in this panel.
- The separate GPS upload route, Address/PIN mapping page, OpenStreetMap mapping page and retired alternate mapping modules are removed.

## 2. Verified-only dashboard scope

- Taluka/Village application totals, mapped/unmapped totals, village totals, progress percentages, comparison tables, detail panels and related source-register aggregates use only the resolved current application status `Verified`.
- Rejected, Withdrawn, Pending, Not Verified, Received and status-not-found records are excluded from this dashboard population.
- CPSMS transfer statuses are kept as payment-source statuses and are not counted as PMAY application statuses.
- SQL and Python status resolution now handle text flags (`true`, `yes`, non-zero values) and punctuated `Not Verified` labels consistently.

## 3. Source and location safeguards

- DPR baseline is matched by exact Application Number and selects the latest available DPR source record.
- Source archive contained 4,448 unique Application Numbers. The import reference contains 4,396 unique, usable Taluka/Village pairs; 49 latest-DPR conflicts and 3 missing/invalid location rows are left in the source review queue.
- Current Application and Beneficiary Master location values are both checked before either source can update them.
- Existing differing locations are not overwritten by default. Daily GPS override requires a separate explicit approval bound to the uploaded file hash, current preview contents and latest GPS batch, so a previous checkbox state cannot approve a changed workbook/preview.
- Apply rechecks current Verified status and both stored location pairs to prevent stale-preview writes.
- Every changed pair records prior Application and Beneficiary Master values, new values, source, coordinates, batch and action in an audit table.
- Application-site coordinate priority is application geo-tag, DPR-linked beneficiary GPS, then beneficiary GPS. Construction-stage event coordinates are not substituted for application-site locations.
- Daily GPS records must have a unique exact coordinate match (rounded to seven decimal places), Nagpur district label and a Taluka/Village pair in the NMRDA 691-village master.

## 4. Dry-run against a temporary copy of the bundled PMAY database

The test used a temporary copy. It did **not** modify the packaged production database or encryption key.

### DPR baseline dry-run

| Measure | Result |
|---|---:|
| Unique DPR reference rows | 4,396 |
| Applications present | 4,396 |
| Current Verified applications | 4,395 |
| Ready and safely applied in test copy | 4,003 |
| Existing Application/Beneficiary Master conflicts preserved | 392 |
| Non-Verified applications skipped | 1 |

### GPS Excel dry-run, after the DPR baseline

| Measure | Result |
|---|---:|
| Valid GPS source points | 5,889 |
| Unique source coordinates | 3,818 |
| Verified applications with usable source coordinates | 6,276 |
| Exact coordinate matches | 5,916 |
| Eligible Nagpur + NMRDA 691 pairs | 4,281 |
| Safe updates applied in test copy | 1,213 |
| Already matching locations | 1,458 |
| Existing differing locations held for explicit review | 1,610 |
| Outside district | 73 |
| Not present in NMRDA 691 master | 1,562 |
| No exact match | 360 |
| Ambiguous source coordinates | 0 |

### Resulting verified-only Taluka dashboard on the test copy

| Measure | Result |
|---|---:|
| Verified applications | 6,675 |
| Complete Taluka + Village mappings | 5,216 |
| Still not fully mapped | 1,459 |
| Location coverage | 78.1% |

Taluka counts in the dry-run: Hingna 1,484; Kalmeshwar 147; Kamptee 925; Kuhi 25; Mouda 1,126; Nagpur Rural 327; Parseoni 651; Saoner 367; Umred 164. The `Not Mapped` group contains 1,459 currently Verified applications.

## 5. Checks completed

- Automated regression suite: **69 tests passed**.
- `verify_installation.py`: **PASSED**. SQLite integrity, required tables, source-register reconciliation against Verified applications, coordinates, natural keys, import errors and encryption-key/Aadhaar decryption checks passed.
- `verify_status_resolution.py`: **PASSED**. SQLite integrity, foreign keys, current application status and SQL/Python status parity passed.
- Both verification scripts open SQLite in read-only URI mode; the bundled database SHA-256 was checked before and after verification and remained identical.
- Python syntax compilation: passed.
- Packaged production database SHA-256: `77dca00f712db2b3e77ecae48c5f33e0b78cd6d4dc0813181c6f8d70aa723ad0`
- Packaged encryption key SHA-256: `68bb18312e2e59017b9a6f0893c4bfc5b1266a6d93808114ceb03d79a70c3a99`

## 6. Remaining data work (not software bugs)

The 1,459 Verified applications still not fully mapped and 1,610 GPS source conflicts are deliberately not auto-resolved. They need review against official current revenue/village records or an officer-confirmed current GPS reference. The 1,562 source points outside the 691-village master may include valid villages not currently represented in that master; they must not be added automatically without an approved master update. Postal PIN values and address-based guesses are not used in this build.

## 7. Deployment note

The package's database and key are the preserved bundled pair. Before installing over an existing live system, back up the live database and matching key together, then copy that exact pair into the updated project. Do not replace a live key with a key from another database. The Streamlit interface could not be launched in this packaging environment because Streamlit is not installed there; run the Windows launcher on the target computer to complete the UI startup check.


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
