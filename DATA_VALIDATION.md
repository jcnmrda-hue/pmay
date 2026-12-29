# PMAY NMRDA Dashboard – Version 9.0 Validation

## Runtime checks

- `app.py`, `pmay_engine.py`, `master_engine.py`, `report_builder.py`, `verify_installation.py` and `seed_database.py` pass Python bytecode compilation.
- SQLite `PRAGMA integrity_check`: `ok`.
- Existing DB preserved from v8.1 package; no beneficiary, payment or fund transaction rows deleted.

## Database row counts

| Table / Data | Rows |
|---|---:|
| applications | 8,447 |
| beneficiaries | 5,893 |
| beneficiary_dpr | 5,893 |
| geo_tags | 750 |
| payments | 0 |
| cpsms_payment_records | 2,318 |
| beneficiary_master | 9,155 |
| fund_transactions | 1 (manual cumulative receipt) |
| import_batches | 29 |
| audit_log | 28,378 |

Cumulative receipt record: `MANUAL-CUMULATIVE-RECEIPT` = ₹359,100,000 (₹35.91 Cr).

## Payment workbook reconciliation

| Source status | Rows | Amount |
|---|---:|---:|
| Process-completed PAY lists | 320 | ₹3.20 Cr |
| REJECTED | 81 | ₹0.81 Cr |
| RETURNED | 2 | ₹0.02 Cr |
| NO_STATUS | 1,915 | ₹19.15 Cr |
| Total | 2,318 | ₹23.18 Cr |

The process-completed PAY lists were labelled as such based on the operator's confirmation, not independent bank-credit / UTR evidence. No-status entries remain unclassified. CPSMS source data does not supply a validated Application Number / DPR / date / UTR for every row, so no unsupported DPR allocation is invented.

## On-demand download builder tests

The following deferred Excel data builders were executed directly against the supplied SQLite database:

| Download | Rows | Result |
|---|---:|---|
| Single Beneficiary Master | 9,155 | Excel generated |
| Application Status Register | 8,447 | Excel generated |
| DPR & Village Consolidated | 8 | Excel generated |
| Geo-tagging Register | 750 | Excel generated |

The Master sheet contains one row per Master profile. Unlinked CPSMS profiles remain separate records and are not incorrectly merged by name alone. Default export masks Mobile and Aadhaar last-four fields. The complete Aadhaar value is never exported.

## Interface / menu validation

Visible navigation keys: `overview`, `import`, `geo`, `financial`, `downloads`, `pdf_reports`, `citizen`.

Removed from navigation and page rendering: Photo Gallery & Upload, standalone Payment Monitoring, standalone BLC Fund & DPR Finance, DPR Monitoring, Beneficiary Search, Single Beneficiary Master view, Reports & Audit.

Header chip row removed. Header title is `PMAY 2.0`; subtitle is `NMRDA • NAGPUR`. The phrase “Integrated Monitoring Portal” is not used in the visible header.

## Test limitations

- Streamlit is not installed in the build container, so full browser UI / interactive click test was not run here.
- Python syntax, SQLite integrity and all 4 download-data queries + xlsx generation were tested.
- Deferred callable data generation requires Streamlit 1.57 or later; `requirements.txt` enforces this version floor.
- User should run the package in PyCharm / Windows to confirm browser behavior and then verify PDF print output on the office machine.


## v9.1 Website / PDF Layout Validation

- `app.py` and `report_builder.py` compile successfully.
- The website overview calls the same Executive Dashboard report builder used by the PDF report page.
- Website overview hides the print-preview toolbar; Officer PDF Reports retains the print toolbar.
- Operational Notes and Latest Excel Imports are absent from the main Dashboard code path.
- Chromium screen render checked at 1280px width; generated one-page A4 Landscape PDF and rendered it for visual inspection.
- Database verification: SQLite integrity `ok`; applications 8,447; beneficiary DPR rows 5,893; geo-tag rows 750; CPSMS records 2,318; import errors 0; encrypted Aadhaar fields retained.


## v9.2 – Logo / dashboard render validation
- Python syntax compilation: `app.py`, `report_builder.py`, `pmay_engine.py`, `master_engine.py` passed.
- NMRDA and PMAY logo assets exist under `assets/` and are embedded in the generated report HTML as two `data:image/webp;base64` URIs.
- Chromium rendered both logo images successfully (`naturalWidth` 408 and 303 pixels).
- Executive Dashboard HTML does not include the compact DPR beneficiary progress table; the DPR-wise Progress report still includes its table.
- Screen screenshot visually inspected at 1600px width.
- Generated A4 Landscape PDF verified as one page.
- SQLite integrity rechecked separately after packaging.


## v9.3 Dashboard / PDF layout verification
- `report_builder.py` compiles successfully.
- Generated Marathi Executive Dashboard HTML from the supplied SQLite database.
- Verified required order: अर्ज स्थिती -> जिओ-टॅगिंग व बांधकाम टप्पा -> आर्थिक / हप्ता स्थिती.
- Confirmed absence of the requested Geo-tag unique-application KPI, PAY explanation paragraph, imported-data footer disclaimer, and three signature placeholders.
- Chromium rendered the Executive Dashboard and generated a one-page A4 Landscape PDF.
- SVG progress bars, both supplied logos, all five application-status indicators, four geo-tag construction stages, and financial cards/category summary are present in the rendered output.
- Database snapshot preserved; no database tables or records were modified by the layout update.


## v9.4 – Large layout validation

- `app.py` and `report_builder.py` pass Python bytecode compilation.
- Chromium screen-rendered the Marathi Executive Dashboard at 1600×830. Main sheet measured approximately 1600×816 pixels, with all content in view.
- Application status and Geo-tagging rows use single-line label / progress bar / count / percentage alignment.
- Financial cards and category-wise table render in the right column; there are no black placeholder blocks.
- The Executive Dashboard PDF renders as one A4 Landscape page.
- NMRDA and PMAY logos, five KPI cards, all application statuses, four construction stages, six financial cards and the category-wise payment summary are present.
- SQLite data snapshot is unchanged; no beneficiary, application, CPSMS payment or fund ledger records were modified.
- Full Streamlit interactive runtime still requires final verification on the user's Windows / PyCharm machine.


## Version 9.5 Final – 14-12-2026 live-source regression validation

The final release includes automated regression tests for status snapshot rollback, exact-payload deduplication, competing snapshot preflight, Annexure ID to DPR mapping, application-level geo-tag import, legacy Geo event migration, Payment Sheet row correction / snapshot pruning, aggregate report snapshots, and OpenPyXL export.

- Unit tests: 28 passed.
- Actual DPR files: 5,893 unique beneficiaries across DPR 1–8; no duplicate Application + DPR links.
- Application-level Geo-tag list: 6,295 rows; 6,276 valid coordinates; 19 missing / invalid.
- Construction-stage Geo reports: 934 unique stage events across 378 applications after identical file copies are removed.
- Status Pending source: three different snapshots were supplied (525 / 495 / 479 records). The importer deliberately blocks selecting multiple versions together; the operator must select the official snapshot.
- Special Focus Group: both an older 8,609-row scope and a newer 5,893-row scope were supplied. The importer blocks mixed versions in one selection.

See `FINAL_DATA_RECONCILIATION_14_12_2026.md` for source-level comparisons and cautions.


## Daily GPS Excel Taluka / Village update

The current release has one Taluka/Village update control panel at the top of the **Taluka-wise Progress** page; there is no separate GPS mapping page. Upload the daily GPS Village `.xlsx` file in its expanded Daily GPS Village Excel Upload section. It reads the `Mapped Points` worksheet when available and requires Latitude, Longitude, Village, Taluka and District columns. Only currently Verified applications are considered. PMAY application-site GPS is matched to the uploaded Excel by exact coordinate key (rounded to seven decimal places). Construction-stage coordinates are not used as application-site fallback. Only unique Nagpur-district Village/Taluka pairs present in the NMRDA 691-village master are eligible. Conflicting existing values in either Applications or Beneficiary Master require an explicit override and are audited. The same top panel includes a one-time initial DPR 1–6 application-number keyed baseline.

Test using the supplied `Json_Village_Taluka_District.xlsx` workbook against a temporary copy of the bundled database:

- Excel rows: 5,893; valid source point rows: 5,889.
- PMAY applications with usable GPS points checked: 6,276.
- Exact coordinate matches: 5,916.
- Eligible Nagpur + NMRDA 691 master pairs: 4,281.
- Additional application records that would be updated in the baseline database: 4,281.
- Outside Nagpur district: 73; outside the NMRDA 691 master: 1,562; no exact coordinate match: 360; invalid application GPS records: 19.

Applying the workbook to a temporary database copy updated 4,281 application Taluka/Village records and created 4,281 audit rows. Taluka-wise Progress then reported 4,281 mapped applications and 4,418 still Not Mapped. The production database and encryption key were hash-checked before and after this dry run and were unchanged.

The dashboard now uses only `applications.taluka` and `applications.village` as its application location source. Address/PIN, historical DPR, OpenStreetMap, polygon-boundary and older point-reference mapping workflows are retired. Existing legacy database records/tables are not dropped, but are not used for new Taluka/Village assignment.

- Unit tests: 54 passed.
- `verify_installation.py` on a temporary copy: PASSED.
- SQLite integrity: `ok`; no duplicate Application + DPR links or duplicate geo natural-key groups; no invalid coordinates marked VALID; source aggregates reconcile.
- A live Streamlit browser launch was not performed in this Linux packaging environment because Streamlit and xlrd are not installed here; the Windows setup installs both from the pinned `requirements.txt` before startup.
