# PMAY NMRDA v9.5.3 — Final Installment Excel Fix

## What changed

- Fixed the bulk Final-installment verification/export flow.
- Added an optional shared Final sanctioned-amount field to the payment panel.
- The shared amount is used only for Final-stage beneficiaries whose individual amount has not already been saved, and only when the same approved amount applies to every selected beneficiary.
- If final sanctioned amounts differ, leave the shared amount as `0`; verify each beneficiary using their own approved amount in the individual Final queue, then prepare the Final Excel.
- First and Second installment workflows are unchanged.
- The Citizen-mode `lang` initialization fix is included in `app.py` so this patch retains the last reported public citizen lookup fix.

## Install on Windows

1. Stop the running Streamlit application.
2. Back up the current `app.py` and `payment_installment_workflow.py`.
3. Extract this patch ZIP into the existing PMAY project folder and replace those two files.
4. Do not replace `data/pmay_integrated.db`, `pmay_pii.key`, `.streamlit/secrets.toml`, or your existing data/reference files.
5. Restart using `run_windows.bat`.

## Generate Final Payment Excel

1. Open the Officer dashboard and go to the Installment Payment workflow.
2. In **Final approved sanction amount**, enter an amount only when the same approved amount applies to every pending Final-stage beneficiary selected for bulk verification.
3. Click **Verify All Eligible + Create Final Excel**.
4. Check Export rows and the Preflight Review sheet before using the workbook.
5. When beneficiaries have different sanctioned amounts, leave the shared amount at `0`, verify each beneficiary individually with their own approved amount, then use **Generate Payment Processing Excel** and select **Final Installment**.

The system continues to hold beneficiaries with incomplete CPSMS identity, bank details, mapping, or cumulative assistance-ceiling checks for review. Generating an Excel file does not mark a beneficiary as Paid.

## Validation

- Python compilation passed.
- Full unit test suite: **165 tests passed**.
- Regression test verifies that the Final installment can be bulk-verified with an explicitly supplied shared approved amount and exported into the 25-column payment workbook.
