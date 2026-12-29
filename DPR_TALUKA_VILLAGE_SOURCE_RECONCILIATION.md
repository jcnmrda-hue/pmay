# DPR 1–6 Taluka/Village reference import

Source archive: `TALUKA WISE AND VILLAGE WISE DATA.rar`

The archive contains 46 Excel workbook files across DPR 1 through DPR 6. The review parser checked consolidated and village-specific worksheets (379 populated worksheets), normalised duplicate rows within source workbooks, and grouped records by exact PMAY Application Number. For each application it selected the highest-numbered DPR available.

## Reconciliation summary

| Measure | Count |
|---|---:|
| Source records after in-workbook deduplication | 5,667 |
| Unique application numbers | 4,448 |
| Unique Taluka/Village assignments at highest DPR | 4,396 |
| Conflicting highest-DPR assignments (held for review) | 49 |
| No usable Taluka/Village pair (held for review) | 3 |
| Exact Village match to NMRDA 691 master | 2,711 |
| Exact Gram Panchayat match to NMRDA 691 master | 3,033 |
| Exact match on either Village or Gram Panchayat | 3,256 |
| Neither Village nor Gram Panchayat exact in 691 master | 1,140 |

All 4,448 application numbers in this archive were found in the bundled PMAY `applications` table.

## Import rule

- `dpr_taluka_village_reference.csv` contains one unique latest-DPR location row per application (Application Number, Taluka, Village, GP, source DPR and source sheet). It does not include applicant names or mobile numbers.
- `dpr_taluka_village_review_queue.csv` contains only the conflicting/missing latest-DPR cases and their source alternatives.
- A conflict is never auto-resolved by taking the first sheet or by guessing from an alias.
- Import writes only `applications.taluka` and `applications.village`, plus those same two fields in an already-existing `beneficiary_master` row with `master_id=APP:<Application Number>`.
- A pre-existing non-empty different location is preserved and marked for review; it is not overwritten.
- The DPR archive is a source reference, not a substitute for current daily GPS uploads. The existing daily GPS uploader remains the sole daily upload workflow.

## Validation note

1,140 unique source rows do not text-match either the Village or Gram Panchayat field in the 691-village master exactly. They are retained as unique, application-specific DPR-source mappings and are marked for NMRDA 691 cross-check in the CSV; they are not represented as 691-master-verified.

Reference CSV SHA-256: `00c3d7bd8139e8c5d7969daf9e54f16cd57284247ec354bc5bccb5dec77a8d1f`
