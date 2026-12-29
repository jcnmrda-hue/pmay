# Taluka-wise / Village-wise Beneficiary Register – Initial Seed

Generated from the 15 Taluka/DPR Excel files supplied in this conversation. The source workbooks are not bundled because they contain personal information. The application-number/location-only rows are retained in `data/taluka_village_beneficiary_register.db`.

## Import totals

| Measure | Count |
|---|---:|
| Uploaded source files | 15 |
| Source rows parsed | 1,737 |
| Unique Application Numbers | 1,186 |
| Repeated source rows collapsed in reports | 551 |
| Current Verified applications in source | 1,186 |
| Single unambiguous Taluka/Village pair | 1,182 |
| Taluka/Village pair conflicts | 2 |
| Missing Taluka/Village pair | 2 |
| Village-level report rows | 141 |

## Taluka summary

| Taluka | Verified Beneficiaries | Distinct Villages |
|---|---:|---:|
| HINGNA | 380 | 42 |
| KALMESHWAR | 130 | 16 |
| KAMPTEE | 294 | 26 |
| MOUDA | 20 | 3 |
| NAGPUR RURAL | 31 | 12 |
| PARSEONI | 186 | 26 |
| SAONER | 88 | 12 |
| UMRED | 53 | 4 |
| **Total** | **1,182** | **141** |

The total beneficiaries count is unique Application Numbers across the report. Village counts are distinct within each Taluka. Three records have conflicting Gram Panchayat names but a consistent Taluka/Village pair; these are counted once and the GP value is shown as `Multiple / Review`.

## Source-file volumes

| File | Rows |
|---|---:|
| HINGANA.xlsx | 236 |
| KALMESHWER (1).xlsx | 59 |
| KAMPTEE (1).xlsx | 208 |
| Nagpur RURAL - 1.xlsx | 16 |
| PARSHIONI (1).xlsx | 72 |
| SAONER.xlsx | 44 |
| HINGANA (2).xlsx | 147 |
| KALMESHWER (2).xlsx | 71 |
| KAMPTEE (2).xlsx | 87 |
| MOUDA - 2.xlsx | 20 |
| NG RURAL (1).xlsx | 15 |
| PARSHIONI (2).xlsx | 114 |
| PMAY NMRDA DPR 2- 551.xlsx | 551 |
| SAONER (1).xlsx | 44 |
| UMRED.xlsx | 53 |

## Operating rules

1. This beneficiary register is distinct from GPS Taluka/Village mapping and does not update Application or Beneficiary Master location fields.
2. The Application Number is the deduplication key. A repeated ID with the same Taluka/Village pair is counted once.
3. Conflicting Taluka/Village pairs are not automatically assigned; they appear in the Review tab.
4. Current PMAY status is recalculated from the live Applications table on every dashboard refresh; only `Verified` contributes to counts.
5. New workbooks can be appended from the Taluka-wise Progress page. Identical files are skipped; changed files are added as new evidence and disagreements are reviewed.
6. Personal columns are discarded during import. The source Excel files themselves are not stored in the application.
