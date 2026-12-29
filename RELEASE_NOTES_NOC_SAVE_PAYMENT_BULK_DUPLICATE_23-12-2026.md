# PMAY NMRDA v9.5.3 — NOC Save & Payment Workflow Reliability Update

## Changes

### NOC register
- Changed NOC rows only are submitted to SQLite.
- After update, the application reads NOC status back from the database and verifies persistence.
- Status-dependent Streamlit caches are cleared and the data editor is remounted with a new key.
- A success notice appears only after a successful database read-back.
- Removed the persistent Opened Application List panel below the NOC KPI overview. `Mark Individual NOC` remains the only editor.

### Installment payment workflow
- Added one-click `Verify All Eligible + Create Excel` controls for First, Second and Final installments.
- Bulk verification applies only to mapped, Verified PMAY DPR beneficiaries in the selected installment's Pending Verification queue.
- Missing final-installment sanction amounts are skipped; no sanction value is fabricated.
- Centre and State share amounts are calculated separately in the supplied 25-column payment template.
- Default 60/40 split follows the sample workbook only and requires Accounts confirmation.
- The configured cumulative per-beneficiary assistance ceiling is enforced; default ₹250,000 when no fund setting exists.
- Payment recording now uses a SQLite immediate write transaction and repeats the cumulative ceiling, outstanding balance and UTR checks before posting.
- One active payment-file reservation per Application Number/installment prevents duplicate exports.
- Reused CPSMS codes / codes linked to multiple Application Numbers are moved to Mapping / Identity Review and excluded from payment files across installments.
- Missing bank/CPSMS identity fields remain in Preflight Review; no values are guessed.

## Verification
- Full regression suite: 163 tests passed.
- `verify_installation.py`: PASSED.
- SQLite integrity: `ok`.
- Python compilation: passed for `app.py`, `payment_installment_workflow.py`, `payment_generation_export.py`, and `noc_tracking.py`.
- Streamlit is not installed in the build environment; live Windows browser confirmation remains required.

## Data safety
- Patch does not include or replace the live PMAY database or Aadhaar encryption key.
- Use the small update patch for an existing installation.
- The full snapshot contains a database and matching encryption key and must be kept secure.
