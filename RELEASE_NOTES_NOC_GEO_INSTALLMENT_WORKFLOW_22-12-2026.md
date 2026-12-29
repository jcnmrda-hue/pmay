# Release Notes — NOC, Geo-tagging and Installment Workflow (22-12-2026)

## Updated modules
- `app.py`
- `noc_tracking.py`
- New `payment_installment_workflow.py`
- `tests/test_noc_tracking.py`
- New `tests/test_payment_installment_workflow.py`

## User-facing behavior
- PDF GRAND TOTAL row omitted.
- Live NOC status totals and clickable red Pending / green Received application drill-down.
- Taluka-wise Geo-tagging counts with clickable stage-specific beneficiary drill-down.
- Grounding + Foundation / Lintel / Roof stage-based installment queues.
- Verify action adds only PMAY-Verified, DPR-linked beneficiaries to Payment to Make.
- Record Payment Completed captures amount, date, transaction reference, officer and remarks.
- Startup sync treats exact Master-matched rows from the officer-designated payment sheet as NOC Received; ambiguous rows remain in the review queue.
- Manual officer NOC changes are retained and not overwritten by future sync.

## Current bundled snapshot
- Unique applications: 8,699
- NOC Received: 1,625
- NOC Pending: 7,074
- Exact Payment Sheet matches: 1,625
- Payment Sheet identity review: 691; reused code: 1; unmatched: 1
- Stage-eligible beneficiary records: first installment 302, second installment 150, final installment 104

## Verification
- 107/107 regression tests passed.
- SQLite integrity check: `ok`.
- `verify_installation.py`: PASSED.
