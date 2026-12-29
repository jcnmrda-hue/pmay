# Release Notes — PMAY NMRDA v9.5.3 NOC Simple Entry

## UI changes
- Replaced the large multi-row `st.data_editor` workflow with a single-application NOC entry surface.
- Search by Application Number or Applicant Name.
- Pending is the default status filter; Received and All Statuses remain available.
- Taluka, Village, DPR and Record Type filters are grouped under a collapsed optional-filter expander.
- Select one application to see PMAY status, current NOC status, Taluka/Village and DPR.
- Set NOC to Pending or Received using a horizontal radio control.
- Received date defaults to the current local date for new Received entries.
- Gram Panchayat, NOC reference number and remarks are grouped under optional details.
- Single Save NOC Entry button persists one selected application's record.

## Data integrity
- The save path still uses `update_noc_records` and validates the values by reading them back from SQLite.
- Cache invalidation remains in place for NOC, operational, installment, application-workflow and operational-PDF data.
- A separate widget revision key remounts inputs after save without modifying keys for already-instantiated widgets.
- NOC history is retained. No schema or database migration was added.
- Rejected and Withdrawn records remain excluded from operational NOC tracking.

## Validation
- Python compile check passed for `app.py`.
- Full unit-test suite: 163 tests passed.
- `verify_installation.py`: passed; SQLite integrity `ok`.
- Browser-level Streamlit interaction was not run in the build environment because Streamlit is not installed there; final UI confirmation is required on the target Windows machine.
