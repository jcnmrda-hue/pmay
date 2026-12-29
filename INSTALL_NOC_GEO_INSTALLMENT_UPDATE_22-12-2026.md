# PMAY NMRDA v9.5.3 — NOC, Taluka Geo-tagging and Installment Workflow Update

## What's included

- Removed the printed `PDF GRAND TOTAL` row from the NOC PDF Abstract Validation screen. The screen shows the nine source taluka rows and their calculated sum only.
- NOC Received / Pending values are live counts from the unique-Application-Number NOC register. The NOC Received and red Pending counts are clickable and open the matching application list; the officer can select an Application Number and edit its NOC status, received date, Gram Panchayat, NOC reference and remarks.
- The officer-designated `PAYMENT SHEET-2318(4).xls` is byte-identical to the `(3)` file already imported in the supplied v9.5.3 database. At startup, exact CPSMS-code-to-Master identity matches are used to mark NOC Received. One Application Number is counted once.
- Identity-mismatch rows, the reused CPSMS code row and the unmatched row are held for manual review; they are not auto-marked.
- Taluka-wise Geo-tagging summary is added for Grounding/Excavation, Foundation, Lintel and Roof. Completed and red Pending counts are clickable and open the corresponding beneficiary/application list and application details.
- Installment workflow:
  - First installment: Grounding/Excavation AND Foundation Approved; target ₹1,00,000.
  - Second installment: Lintel Approved; target ₹1,00,000.
  - Final installment: Roof Approved; officer must enter the approved sanctioned amount before verification.
  - Only PMAY-Verified beneficiaries linked to a DPR can be verified and added to `Payment to Make`.
  - The red Verify count opens the eligible application list. Selecting an application and clicking `Verify & Add to Payment to Make List` sends it to the payment queue.
  - `Payment to Make` lets the officer record the payment amount, date, transaction/UTR reference, operator and remarks. Partial payments retain the remaining balance.
- NOC and payment status changes have an audit history. A later manual officer change to NOC Pending is not overwritten by a subsequent startup sync.

## Payment Sheet matching results in the supplied database

- 2,318 source rows were already imported.
- 1,625 unique Application Numbers have exact Master identity matches and are marked NOC Received.
- First-installment amount evidence within those 1,625 exact matches: 1,525 at the full ₹1,00,000, 8 partial-amount records, and 92 with no amount recorded.
- 691 identity-mismatch rows, 1 reused-code row and 1 unmatched row are not automatically linked or marked.
- The source workbook does not provide NOC certificate number/date or payment UTR/bank-credit evidence. These fields are not fabricated; an officer can enter the NOC certificate reference and payment transaction details separately.

## Install the patch over an existing v9.5.3 project

1. Stop the Dashboard (`Ctrl + C`).
2. Run `backup_database.bat`, or make a safe backup of `data/pmay_integrated.db`, `data/security/pmay_pii.key`, and `data/taluka_village_beneficiary_register.db` together.
3. Extract the patch ZIP into the existing v9.5.3 project root and allow the listed code files to replace their older versions.
4. **Do not replace or delete your live `data` folder or the encryption key.** The SQLite database and PII key must remain the original matching pair.
5. Run `run_all_tests.bat`.
6. If the Dashboard does not already contain the Payment Sheet register rows, import `PAYMENT SHEET-2318(4).xls` once through Excel Auto Import. If the same `(3)` snapshot is already imported, do not import it again because the two files are byte-identical.
7. Start the Dashboard with `run_windows.bat`.

## Full package

The full package includes a database snapshot with 1,625 exact-match NOC Received rows and the new installment workflow schema. Use it in a separate folder for a clean test or restore. Do not extract it over a live project containing newer local records. The database and its included `data/security/pmay_pii.key` must be kept together and access-controlled.

## Verification

- Python syntax compilation passed for `app.py`, `noc_tracking.py`, and `payment_installment_workflow.py`.
- Regression suite: 107 tests passed.
- `verify_installation.py`: PASSED; SQLite integrity `ok`, all 8,699 application IDs covered by the NOC register, no orphan/invalid NOC rows, no duplicate Geo-tag natural-key groups, and no plaintext Aadhaar/bank columns.
- Full Streamlit browser startup could not be exercised in the build container because Streamlit is not installed in that container. Run `run_windows.bat` on the authorized Windows computer for final interactive confirmation.
