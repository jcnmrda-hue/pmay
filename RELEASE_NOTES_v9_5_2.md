# PMAY NMRDA v9.5.2 – Verification to Geo-tagging, DPR and Payment Workflow

## Workflow logic

1. A current `Verified` PMAY application with no valid application-level geo-tag is shown as `Pending for Geotagging`.
2. An application-level geo-tag Excel row is matched only by exact Application Number / Application ID. Valid coordinates change the derived geo-tag status to `Application Geo-tagged`.
3. Geo-tagging does not create DPR membership. The application remains `Not in DPR` until the same Application Number is present in an imported official DPR beneficiary register. The dashboard separately identifies `Verified – Geo-tagged; DPR Inclusion Pending`.
4. After a construction-stage geo-tag event is imported, if no linked payment/process record is present the application appears in `Pending for Payment & Process`. Pending, completed-list, success-confirmed and failed/returned evidence remain separate. Payment Sheet amounts alone are not counted as payment proof.
5. Citizen Status Lookup shows PMAY Citizen Status plus separate DPR, application geo-tagging, construction stage and payment/process workflow. It never rewrites the source Citizen Status.

## UI changes

- Verified follow-up queues added to Taluka-wise Progress and Geo-tagging Monitoring.
- Queue workbooks can be exported without Mobile / Aadhaar columns.
- Citizen Status Lookup now shows matched application geo-tag coordinate details, DPR membership and next action.
- Download Centre adds an Application Workflow Follow-up Register.
- Import classification supports Application Geotagging Register workbooks with Application ID / Application Number and Latitude / Longitude fields, including generic `Geotagging.xlsx` filenames. Construction-stage workbooks remain classified separately.

## Current bundled snapshot – read-only reconciliation

- Verified applications: 6,675
- Verified but Not in DPR: 782
- Verified pending application geo-tagging / invalid coordinate review: 399
- Already geo-tagged but Not in DPR: 386
- Construction-stage geo-tagged Verified applications: 378
- Pending Payment & Process: 354
- Process Completed List (not bank-credit verification): 20
- Failed / Returned review: 4

These are derived counts from the bundled 16 December 2026 database snapshot. They will recalculate automatically after new files are imported.

## Validation

- `python -m py_compile app.py pmay_engine.py workflow_status.py verify_installation.py`: passed.
- `python -m unittest discover -s tests -v`: 90 tests ran. On the target Windows workstation, 8 teardown errors exposed an unclosed SQLite handle in the workflow reader; fixed in v9.5.3.
- `python verify_installation.py`: passed; SQLite integrity and source reconciliation passed.
- Windows interactive launch and Excel upload smoke test still require execution on the target Windows workstation.
