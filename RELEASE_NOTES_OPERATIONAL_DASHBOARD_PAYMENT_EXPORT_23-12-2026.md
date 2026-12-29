# Release Notes — 23 December 2026

## Main changes
- Safe callback-based main navigation avoids writing to `st.session_state['main_navigation']` after the radio widget exists.
- All-taluka total row is independently calculated for all eight operational KPIs. The row's KPI buttons open exact application lists.
- Installment workflow distinguishes Mapping / Identity Review, Pending Verification, Payment to Make and Paid. It prevents verification/payment on missing/conflicting mapping and does not infer Paid from a Geo-tag.
- Payment workbook generation uses the cleaned user-supplied 25-column template, exports only verified/mapped DPR beneficiaries in Payment to Make and produces Preflight Review / Generation Notes sheets.
- Payment data fields that are not available from trusted sources remain blank or are flagged for review. Default 60/40 share split must be confirmed by Accounts. Aadhaar export is opt-in and restricted to unlocked authorised sessions.
- NOC counts use prominent primary buttons; the NOC editor remains single and dedicated.
- Non-PII read caching and removal of remote Google Fonts improve repeat navigation and reduce external network dependency.
- Rejected / Withdrawn status remains available on Executive Dashboard and Executive Dashboard PDF and Citizen Status Lookup, while excluded from operational queues.

## Validation
- Python compilation: passed.
- Full unit/regression suite: 148 tests passed.
- `verify_installation.py`: passed.
- SQLite `PRAGMA integrity_check`: `ok`.
- Bundled application register: 8,699 applications; beneficiary register: 5,893 beneficiaries.
- Payment template: exact 25 headers; sample identity row cleared.
- Live Streamlit browser test on the target Windows workstation remains required.
