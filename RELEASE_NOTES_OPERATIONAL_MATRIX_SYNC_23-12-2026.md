# PMAY NMRDA v9.5.3 - Operational Matrix Synchronization Release

**Release date:** 23 December 2026

## Included

1. Unified exact-Application-Number location resolver across Application Register, manual mapping, Gram Panchayat beneficiary register, Beneficiary Master and the DPR GP reference.
2. Cross-source Taluka/Village discrepancies are marked `Multiple / Review`; missing/unknown mappings remain `Not Mapped`.
3. The mapping matrix includes clickable `Geo-tag Pending`, `Payment Pending` and `NOC Pending` columns in addition to Taluka, Village and DPR mapping queues.
4. Clickable counts open exact, unique Application Number lists. Selected records can be navigated to the designated mapping, Geo-tag, Payment or single NOC editor panel.
5. Taluka-wise and operational summaries share the same location resolver and Verified-only application scope.
6. The Gram Panchayat DPR reference sync is exact-ID keyed, separately audited, idempotent and does not overwrite officer-entered NOC GP values.
7. The PDF operational report includes mapping, Geo-tag Pending, Payment Pending and NOC Pending; the printed source PDF grand-total row remains excluded.
8. Added reconciliation, GP sync, operational queue and PDF tests.

## Current bundled database checks

- Unique application records: 8,699
- NOC rows: 8,699 (one per Application Number)
- Verified applications: 6,675
- Verified, unambiguous Taluka + Village mapped: 4,272
- Not Mapped: 2,253
- Multiple / Review: 3
- Geo-tag Pending: 399
- Payment Pending: 216
- NOC Pending: 5,050
- DPR GP reference rows inserted in this build: 4,001
- SQLite integrity: `ok`
- Installation verification: passed
- Automated tests: 131 / 131 passed

## Mapping limitations

The 2,253 Not Mapped applications and 3 Multiple / Review applications are not automatically assigned to a taluka/village. They require an authoritative Application Number keyed update from the officer or source register. The update deliberately avoids guessing from names, PIN codes or approximate village spelling.

## Verification boundary

Python compilation, automated regression tests, database integrity and the installation verification script passed in the build environment. Streamlit is not installed in that environment, so the live interactive browser layout has not been executed here; launch and confirm it on the authorized Windows workstation after applying the patch.
