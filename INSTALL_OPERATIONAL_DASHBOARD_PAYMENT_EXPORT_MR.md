# PMAY NMRDA v9.5.3 — Operational Dashboard + Payment Excel Update

## Installation on the existing Windows system

1. Close the PMAY Streamlit dashboard (`Ctrl + C` in its terminal).
2. Run `backup_database.bat` from the existing PMAY project. Confirm that the backup completed.
3. Keep the original files together and unchanged:
   - `data/pmay_integrated.db`
   - `data/security/pmay_pii.key`
   - `data/taluka_village_beneficiary_register.db`
4. Extract this patch into the existing `PMAY_NMRDA_v9_5_3` project folder and allow code files to be replaced. Merge the `tests` folder. The patch contains no live database or encryption key.
5. Confirm that `data/reference/payment_generation_template.xlsx` exists. The patch installs the cleaned copy of the uploaded 25-column payment template.
6. Run `run_all_tests.bat`. Continue only if tests and `verify_installation.py` both pass.
7. Start the dashboard with `run_windows.bat`.

## What is included

- Fix for `StreamlitWidgetAlreadyInstantiatedError`: page navigation changes run through widget callbacks, not after the navigation widget is created.
- Taluka / Village / DPR mapping matrix includes an All Talukas total row for each independent KPI: Verified, Taluka Pending, Village Pending, DPR Pending, Location Mapped, Geo-tag Pending, Payment Pending and NOC Pending. Each count opens its matching Application Number list. The columns overlap and must not be added together.
- NOC Received and Pending counts remain prominent, green/red-marked clickable buttons. NOC editing remains in the single Mark Individual NOC panel.
- Payment queues remain separate: Mapping / Identity Review, Pending Verification, Payment to Make and Paid. Only Verified DPR beneficiaries with the required approved construction-stage condition can be verified for payment. Stage completion alone never records a payment.
- Missing or conflicting Taluka/Village mapping blocks payment verification and payment workbook generation. Such entries appear in Mapping / Identity Review / Preflight Review.
- Payment Generation Excel is created from the uploaded template. Only `Payment to Make` records are exported. Missing account, IFSC, bank, CPSMS identity or sanction amount details are shown in Preflight Review; values are never invented. The sample 60/40 Centre/State split is only a default and must be confirmed by Accounts before official submission.
- Aadhaar is blank by default. It may be included only in an unlocked authorised-officer session with the explicit checkbox selected; access is audit-logged.
- Short-lived caching is added to non-PII read queries and the remote Google Fonts dependency is removed. Identity, NOC-history, Aadhaar, mobile and bank-detail queries bypass shared read caching.
- Rejected and Withdrawn remain visible in the Executive Dashboard and its PDF and in Citizen Status Lookup, but remain excluded from Taluka/Village/DPR mapping, NOC, Geo-tag and installment-payment operational queues.

## After installation

Test one record in each queue. Check that navigation buttons open the correct sidebar page, the clicked count displays the correct Application Number list, and the generated payment workbook's `Preflight Review` sheet is clean before sending it to Accounts. The build environment did not run your live Windows Streamlit browser; confirm a normal dashboard start on the authorised workstation.
