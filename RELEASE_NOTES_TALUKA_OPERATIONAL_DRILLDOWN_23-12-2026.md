# PMAY NMRDA v9.5.3 – Taluka Operational Drill-down

**Release date:** 23 December 2026

## Summary

Extended the clickable Taluka-wise NOC reporting pattern into Taluka mapping, application Geo-tagging, construction-stage progression and installment/payment monitoring.

## User-facing changes

- Taluka-wise Progress now contains an expandable Taluka-wise Clickable Operational Mapping & Payment Matrix.
- Geo-tagging panel contains taluka-wise application Geo-tag and construction-stage follow-up.
- Financial Monitoring contains taluka-wise installment queues and CPSMS transfer-process follow-up.
- Each count opens an exact unique Application Number list. Selecting an Application Number shows related application details and a route to the relevant source panel.
- Reporting/drill-down lists are read-only. The single NOC editor remains in Mark Individual NOC.
- Red / orange / green indicators distinguish pending/review/completed queues.

## Data model / counting controls

- Only currently Verified PMAY applications are included in the operational action matrix.
- Mapping flags, application Geo-tag status, approved construction-stage events, installment queue status and CPSMS process status remain separate.
- Counts are deduplicated by Application Number. Installment rows are deduplicated by Application Number + Installment Code.
- Construction-stage completion does not automatically mark an installment paid.
- Ready-to-pay amount sums only queue rows already at `Payment to Make`; Pending Verification amounts are excluded.
- CPSMS process completion is shown separately from confirmed bank credit.
- Application detail tables do not expose mobile or Aadhaar fields.

## Files changed / added

- `app.py` – integrated clickable matrices and view-only drill-down lists into Taluka, Geo-tag and Financial panels.
- `operational_drilldown.py` – derives unique application and installment views from existing sources without mutating them.
- `tests/test_taluka_operational_drilldown.py`
- `tests/test_taluka_operational_ui.py`

## Validation

- `python -m py_compile app.py operational_drilldown.py`: PASS
- `python -m unittest discover -s tests -v`: 119 / 119 PASS
- `python verify_installation.py`: PASS
- SQLite integrity check: `ok`
- No database rows or encryption keys were replaced by the patch build process.
- Live Streamlit browser confirmation remains to be completed on the authorized Windows machine.
