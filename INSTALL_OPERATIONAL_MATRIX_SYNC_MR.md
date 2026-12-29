# PMAY NMRDA v9.5.3 - Operational Matrix / Data Synchronization Update

## Existing installation (recommended)

1. Stop the running Streamlit Dashboard (`Ctrl + C`).
2. Make a dated backup of these existing files together:
   - `data/pmay_integrated.db`
   - `data/security/pmay_pii.key`
   - `data/taluka_village_beneficiary_register.db`
3. Extract `PMAY_NMRDA_v9_5_3_Taluka_Operational_Sync_Update_Patch.zip`.
4. Copy the extracted `PMAY_NMRDA_v9_5_3` folder contents over the matching files in your existing project folder. Keep the folder structure.
5. Do **not** replace or delete the three data/key files listed in step 2.
6. Open Command Prompt in the project folder and run:

   ```bat
   run_windows.bat
   ```

7. After the Python environment is available, run the full checks:

   ```bat
   run_all_tests.bat
   ```

8. Re-open the dashboard and check the Taluka-wise Progress, Geo-tagging, Payment & Fund Monitoring and NOC Tracking panels.

## What this update changes

- The Taluka operational matrix displays Taluka/Village/DPR mapping pending plus **Geo-tag Pending**, **Payment Pending** and **NOC Pending**.
- Every count opens the exact list of unique Application Numbers for that taluka and status.
- Selecting an Application Number displays its individual details and the correct next action panel.
- NOC status is edited only in **Mark Individual NOC**. Report drill-downs are view-only.
- Geo-tag status remains sourced from approved Geo-tag imports.
- Installment payment remains a separate stage-driven verification/payment workflow. A completed construction stage does not automatically mark an installment as paid.
- The same Application Number based location resolver is used by the Taluka dashboard, NOC tracking, operational drill-down and PDF report.
- The bundled DPR 1-6 reference is applied only to safe exact-ID Verified records. Existing conflicting values are retained for review. A pre-update database backup is created automatically before first-time baseline application.
- DPR Gram Panchayat reference labels are stored in a separate reference table. Officer-entered NOC GP values and GP Register values have display priority.
- Cross-source Taluka/Village conflicts are marked **Multiple / Review**; unknown locations remain **Not Mapped**. No location is guessed from applicant names or text similarity.

## Counting rules

- Operational matrix and PDF scope: applications whose resolved PMAY status is exactly `Verified`.
- Each application is counted once per application-level queue.
- Payment queues are counted by unique Application Number for the high-level Payment Pending column. Installment detail is counted by unique Application Number + Installment Code.
- Geo-tag, Payment and NOC columns overlap by design. Do not add those columns to derive a total.
- The PDF intentionally has no aggregate grand-total row.
- Not Mapped and Multiple / Review remain visible until an authorized officer confirms the correct location.

## Data snapshot used for the included PDF (23-12-2026)

- Verified applications: 6,675
- Fully mapped (unambiguous Taluka + Village): 4,272
- Not Mapped: 2,253
- Multiple / Review: 3
- Geo-tag Pending: 399
- Payment Pending: 216
- NOC Pending: 5,050

These are values from the bundled local database snapshot. Your live local database may produce different counts after imports or officer updates.

## PDF report

The updated dashboard can generate the **Taluka-wise Operational Follow-up Report** from the operational matrix. A copy generated from the included database snapshot is in `reports/PMAY_NMRDA_Taluka_Operational_Followup_Report_23-12-2026.pdf`.

## Security / data integrity

- Keep `pmay_integrated.db` and its matching `pmay_pii.key` together. Never use a database with a different project's key.
- The update patch deliberately excludes the live database, encryption key and GP sidecar database.
- The complete snapshot is sensitive because it contains encrypted beneficiary data and the matching key. Store it only on an authorized, access-controlled machine.
- Final live Streamlit browser confirmation must be completed on the authorized Windows workstation.
