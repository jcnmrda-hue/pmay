# PMAY NMRDA v9.5.3 — Compact NOC Application Editor

## UI change
- Kept the existing individual NOC update workflow and fields.
- Moved the selected application's status cards and NOC editing form into a collapsible Streamlit expander.
- The panel is closed by default, keeping long Pending / Received application lists compact.
- Reduced the application list viewport from 300 px to 220 px.
- Arranged NOC status, received date, Gram Panchayat, reference number, remarks and officer/operator in two columns where possible.
- The panel can be opened and closed by clicking its heading. Saving still uses the existing audited `update_noc_records` flow.

## Files changed
- `app.py`
- `tests/test_noc_ui_compact.py`

## Data safety
This is a UI-only patch. It does not modify, migrate, seed, or overwrite the PMAY SQLite database, NOC tracking database, beneficiary register, or Aadhaar encryption key.

## Verification
The full unit test suite is run with `python -m unittest discover -s tests -v`, followed by the project's `verify_installation.py` checks on the target Windows installation.
