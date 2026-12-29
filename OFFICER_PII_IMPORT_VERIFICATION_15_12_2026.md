# PMAY NMRDA v9.5 – Mobile / Aadhaar and Import Verification

**Verification date:** 15 December 2026  
**Source scope:** Newly uploaded 14 December 2026 PMAY application, DPR beneficiary, geo-tagging, portal summary, Payment Sheet and CPSMS files.  
**Method:** Fresh SQLite database, actual supplied workbooks, batch importer, encrypted-value checks and automated regression tests. No beneficiary personal numbers are reproduced in this report.

## 1. Import result

The selected batch completed with **zero row errors**. Files were parsed and imported by source type; the 186-row `SNAP Failed Reference` companion sheet was intentionally skipped because the main CPSMS sheet already carries the relevant payment status and the companion sheet contains additional Aadhaar-bearing reference material.

| Register | Imported rows / resulting records |
|---|---:|
| Application Received source | 8,632 |
| Application Verified source | 6,678 |
| Selected Pending snapshot | 495 |
| Application Rejected source | 1,271 |
| Application Withdrawn source | 274 |
| Beneficiary DPR 1–8 exports | 5,893 |
| Application-level Geo-tag register | 6,295 |
| Construction-stage Geo-tag events | 934 |
| Project Summary / Annexure / Special Focus source rows | 13 |
| Payment Sheet amount register | 2,318 |
| CPSMS category and all-payment process rows | 2,318 |
| Consolidated master profiles | 9,407 |

The Pending file selected for this baseline was the **495-row candidate** (`Application_Pending_14-12-2026(2).xls`). The other Pending exports differ and are not merged with it. This candidate is not represented as officially certified; confirm the authoritative portal snapshot when importing the next refresh.

## 2. Mobile number check

- **8,664 of 8,699** application records have a Mobile Number in the supplied sources.
- All 8,664 available application-level mobile values normalize to 10 digits.
- **35** application records have no mobile value in the supplied files. The system leaves these blank / “Not available”; it does not invent or complete a number.
- **265** mobile values are shared by more than one application (281 excess application links). The Citizen Status Lookup returns the matching application choices rather than automatically treating a shared number as a unique beneficiary key.

Mobile values are shown in full only after the authorized-officer access password is accepted. They remain masked in the default citizen view and ordinary exports.

## 3. Aadhaar number check

- **2,317** valid 12-digit Aadhaar values are present in the imported CPSMS sources and stored encrypted.
- Of these, **1,609** are linked to an application profile and **708** remain CPSMS-only / unmatched profiles. The unmatched profiles remain separate master rows and can be seen in the authorized full-master export; they are not assigned a fabricated Application Number.
- All 2,317 encrypted values were decrypted successfully with the matching project key and validated as 12-digit values during verification.
- No duplicate Aadhaar fingerprints or Aadhaar conflict flags were found in this imported snapshot.
- The `PAYMENT SHEET-2318(3).xls` Aadhaar column itself contains shortened / malformed digit strings (2,096 eight-digit, 200 seven-digit, 19 six-digit, one eleven-digit, one ten-digit and one blank). **None is a valid 12-digit Aadhaar value**. These cells are not accepted as full Aadhaar; they are not padded, guessed or reconstructed. The valid encrypted values come from the separate CPSMS source records.

Aadhaar is encrypted at rest using `data/security/pmay_pii.key`. Raw Aadhaar values are not stored in plaintext columns and the actual value is not written to audit logs.

## 4. Full Mobile / Aadhaar screen and export

The project now provides an **Authorized Officer Access – Full Mobile & Aadhaar** control on:

- **Citizen Status Lookup:** after unlock, the selected application shows its available full Mobile and Full Aadhaar values.
- **Data Downloads:** after unlock, a separate **Officer Full Mobile + Aadhaar Master** Excel export is available. It includes all master profiles, including unmatched CPSMS-only records where Aadhaar is available.

The access window is 15 minutes and can be locked manually. Standard citizen display and standard master exports remain masked. Access audit entries record the time, operator label, action and Application Number only—never the personal number values.

Configure `PMAY_PII_ACCESS_PASSWORD` before launching Streamlit, or use `.streamlit/secrets.toml`. See `INSTALL_FINAL_MR.md` for Windows commands. The application launcher binds to `127.0.0.1`. This is an additional local UI control, not a full enterprise authentication system; do not publish or share the database/key ZIP on a public or shared network.

## 5. Geo-tag checks

- Application-level Geo-tag register: 6,295 unique application rows.
- Valid coordinates: 6,276.
- Missing / zero / invalid coordinates: 19. These are now explicitly marked `MISSING_OR_INVALID`; they are not counted as valid.
- Construction-stage register: 934 events across 378 applications. Multiple stages for an application are progress events, not duplicate applications.
- Exact duplicate uploaded geo-report payloads are skipped. The unique stage-event natural key is Application + Stage + Geo-tag Date + Action Date.

## 7. Import and regression test results

- Actual supplied batch: **zero import row errors**.
- Python compilation: passed for app, engine, master, report, status and verification modules.
- Automated regression suite: **34 tests passed**.
- Tested cases include batch conflict choice, duplicate payload handling, status snapshot replacement/rollback, tab-delimited `.xls` import, DPR from Annexure ID, application-vs-stage geo separation, zero-coordinate rejection, Payment Sheet blank-value clearing, payment snapshot pruning, Aadhaar encryption/reveal and system-generated export exclusion.
- The Financial Monitoring file uploader now uses the same multi-file preflight and batch import path as Excel Auto Import. It deduplicates by payload content, asks for a choice when multiple snapshots of a register are uploaded, keeps per-file import results visible and no longer immediately reruns the page after the upload.
- SQLite database integrity: `ok`.

The interactive Streamlit browser was not launched in this build environment because Streamlit is not installed here. The package includes its pinned dependency range and Windows launcher; start it on the target machine with `run_windows.bat` after dependency installation.

## 8. What the figures mean

“Available” means a value exists in the supplied source and passed the relevant format check. It does not certify that a mobile number is currently active or that Aadhaar is verified against UIDAI. “CPSMS process list” and “Payment Sheet amount” are source-register statuses/amounts; neither is a bank statement. Follow up with the authoritative portal/bank/beneficiary records for unresolved data-quality rows.


## Payment Sheet – Officer Full PII screen (15 Dec 2026)

The Financial Monitoring page now includes the same 15-minute Authorized Officer password gate. After unlock, it displays and exports Mobile and Aadhaar only for Payment Sheet rows whose Application Number and identity have the exact `MATCHED_TO_MASTER` status. It takes both values from the linked `APP:<Application Number>` row in `beneficiary_master`; the Aadhaar value is decrypted from the encrypted Master column and must be a valid 12-digit value with no conflict flag. The malformed Aadhaar column in the Payment Sheet source is not used or reconstructed. Rows marked identity mismatch, reused CPSMS group, or Application Not Found remain without personal identifiers in this view. Each unlock/view event is logged without logging personal numbers.

The verified Payment Sheet officer view has **1,625 exact identity-matched rows with a full 10-digit Mobile Number** and **1,606 rows with an available, decryptable 12-digit Aadhaar value**. For the remaining matched rows, Aadhaar is blank with an availability note rather than guessed. Rows that are not exact identity matches show no Mobile/Aadhaar.

The default citizen and safe registers remain masked. Full numbers are available only after an officer password has been configured and the officer unlocks the view.