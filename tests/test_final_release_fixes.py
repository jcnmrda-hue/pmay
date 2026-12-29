from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from pmay_engine import (
    SCHEMA, classify_dataframe, connect, import_dataframe, init_db,
    preflight_uploads, resolve_preflight_files, import_files,
)
from master_engine import reveal_aadhaar


class FinalReleaseRegressionTests(unittest.TestCase):
    def test_public_citizen_mode_initializes_language_before_skipping_officer_sidebar(self):
        app_source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
        language_init = 'lang = st.session_state.get("pmay_language", "English")'
        citizen_branch = 'if _access_mode == "citizen" and not _officer_authenticated:'
        self.assertIn(language_init, app_source)
        self.assertLess(app_source.index(language_init), app_source.index(citizen_branch))
        self.assertIn('if lang == "मराठी":', app_source[app_source.index('elif page == "Citizen Status Lookup"'):])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pmay_v95_final_")
        self.root = Path(self.tmp.name)
        self.db = self.root / "pmay_test.db"
        init_db(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_status_register_import_replaces_membership_snapshot(self):
        first = pd.DataFrame([
            {"Application_No": "APP-V-1", "Applicant_Name": "One"},
            {"Application_No": "APP-V-2", "Applicant_Name": "Two"},
        ])
        second = pd.DataFrame([
            {"Application_No": "APP-V-2", "Applicant_Name": "Two"},
        ])
        import_dataframe(self.db, first, "Application_Verified_A.xls", "verified")
        result = import_dataframe(self.db, second, "Application_Verified_B.xls", "verified")
        self.assertEqual(result["status"], "Completed")
        with connect(self.db) as conn:
            rows = {r["application_no"]: r["in_verified"] for r in conn.execute(
                "SELECT application_no,in_verified FROM applications WHERE application_no LIKE 'APP-V-%'"
            )}
        self.assertEqual(rows, {"APP-V-1": 0, "APP-V-2": 1})

    def test_bad_status_snapshot_rolls_back_and_preserves_old_membership(self):
        good = pd.DataFrame([{"Application_No": "APP-SAFE-1"}])
        bad = pd.DataFrame([
            {"Application_No": "APP-SAFE-2"},
            {"Application_No": "", "Applicant_Name": "Missing ID"},
        ])
        import_dataframe(self.db, good, "Application_Pending_A.xls", "pending")
        result = import_dataframe(self.db, bad, "Application_Pending_B.xls", "pending")
        self.assertIn("Snapshot rejected", result["status"])
        with connect(self.db) as conn:
            old = conn.execute("SELECT in_pending FROM applications WHERE application_no='APP-SAFE-1'").fetchone()
            new = conn.execute("SELECT 1 FROM applications WHERE application_no='APP-SAFE-2'").fetchone()
        self.assertEqual(old[0], 1)
        self.assertIsNone(new)

    def test_preflight_deduplicates_payload_and_blocks_multiple_pending_snapshots(self):
        csv_a = b"Application_No,Applicant_Name\nAPP-1,One\n"
        csv_b = b"Application_No,Applicant_Name\nAPP-2,Two\n"
        result = preflight_uploads([
            ("Application_Pending_A.csv", csv_a),
            ("Application_Pending_A_copy.csv", csv_a),
            ("Application_Pending_B.csv", csv_b),
        ])
        self.assertEqual(len(result["files"]), 2)
        self.assertEqual(len(result["duplicates"]), 1)
        self.assertIn("pending", result["conflicts"])

    def test_annexure_id_maps_beneficiary_to_dpr(self):
        df = pd.DataFrame([{
            "Application No": "APP-DPR-8", "Annexure ID": "5A27770527016633",
            "Name": "Test Beneficiary", "Category": "OBC",
        }])
        result = import_dataframe(self.db, df, "Beneficiaries Data_BLC_14-12-2026.xls", "beneficiaries")
        self.assertEqual(result["errors"], 0)
        with connect(self.db) as conn:
            dpr = conn.execute("SELECT dpr_no FROM beneficiary_dpr WHERE application_no='APP-DPR-8'").fetchone()
        self.assertEqual(dpr[0], "8")

    def test_application_geo_tagged_register_is_separate_from_stage_events(self):
        df = pd.DataFrame([
            {"Application_ID": "APP-GEO-LIST-1", "Applicant_Name": "Valid", "Latitude": "21.1", "Longitude": "79.1", "Verified_By": "Officer", "Verified_Date": "14/12/2026"},
            {"Application_ID": "APP-GEO-LIST-2", "Applicant_Name": "Invalid", "Latitude": "", "Longitude": "", "Verified_By": "Officer", "Verified_Date": "14/12/2026"},
            {"Application_ID": "APP-GEO-LIST-3", "Applicant_Name": "Zero coordinate", "Latitude": "0", "Longitude": "79.1", "Verified_By": "Officer", "Verified_Date": "14/12/2026"},
        ])
        self.assertEqual(classify_dataframe(df, "Applications_Geo_Tagged_14-12-2026.xls"), "application_geo_tagged")
        result = import_dataframe(self.db, df, "Applications_Geo_Tagged_14-12-2026.xls")
        self.assertEqual(result["inserted"], 3)
        with connect(self.db) as conn:
            counts = dict(conn.execute("SELECT coordinate_status,COUNT(*) FROM application_geo_tags GROUP BY coordinate_status").fetchall())
            stage_count = conn.execute("SELECT COUNT(*) FROM geo_tags").fetchone()[0]
        self.assertEqual(counts, {"MISSING_OR_INVALID": 2, "VALID": 1})
        self.assertEqual(stage_count, 0)

    def test_payment_sheet_source_row_correction_updates_and_snapshot_prunes(self):
        initial = pd.DataFrame([
            {"S.No.": 1, "CPSMS Beneficiary Code": "CPSMS-1", "Category": "OBC", "Beneficiary Name": "One", "Total Amount": "100000"},
            {"S.No.": 2, "CPSMS Beneficiary Code": "CPSMS-2", "Category": "SC", "Beneficiary Name": "Two", "Total Amount": "100000"},
        ])
        import_dataframe(self.db, initial, "PAYMENT SHEET-2318.xls", "payment_sheet_register")
        corrected = pd.DataFrame([
            {"S.No.": 1, "CPSMS Beneficiary Code": "CPSMS-1", "Category": "OBC", "Beneficiary Name": "One", "Total Amount": "90000"},
        ])
        result = import_dataframe(self.db, corrected, "PAYMENT SHEET-2318(1).xls", "payment_sheet_register")
        self.assertEqual(result["errors"], 0)
        with connect(self.db) as conn:
            rows = conn.execute("SELECT source_row,total_amount FROM payment_sheet_register ORDER BY source_row").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0][0], rows[0][1]), (1, 90000.0))

    def test_payment_sheet_blank_amount_clears_previous_values(self):
        initial = pd.DataFrame([{
            "S.No.": 1, "CPSMS Beneficiary Code": "CPSMS-BLANK-1", "Category": "OBC",
            "Beneficiary Name": "One", "Centre Share Payment Amount": "60000",
            "State Share Payment Amount": "40000", "Total Amount": "100000",
        }])
        import_dataframe(self.db, initial, "PAYMENT SHEET-1.xls", "payment_sheet_register")
        corrected = pd.DataFrame([{
            "S.No.": 1, "CPSMS Beneficiary Code": "CPSMS-BLANK-1", "Category": "OBC",
            "Beneficiary Name": "One", "Centre Share Payment Amount": "",
            "State Share Payment Amount": "", "Total Amount": "",
        }])
        result = import_dataframe(self.db, corrected, "PAYMENT SHEET-1-corrected.xls", "payment_sheet_register")
        self.assertEqual(result["errors"], 0)
        with connect(self.db) as conn:
            row = conn.execute("SELECT centre_share_amount,state_share_amount,total_amount,quality_status FROM payment_sheet_register").fetchone()
        self.assertEqual(tuple(row), (None, None, None, "AMOUNT_NOT_PROVIDED"))

    def test_tab_delimited_xls_payment_sheet_is_read_as_text(self):
        from pmay_engine import read_upload
        payload = (
            b"S.No.\tCPSMS Beneficiary Code\tCategory\tTotal Amount\n"
            b"1\tCPSMS-TAB-1\tOBC\t100000\n"
        )
        frames = read_upload("PAYMENT SHEET-1.xls", payload)
        self.assertEqual(len(frames), 1)
        frame = frames[0][1]
        self.assertEqual(classify_dataframe(frame, "PAYMENT SHEET-1.xls"), "payment_sheet_register")
        result = import_dataframe(self.db, frame, "PAYMENT SHEET-1.xls", "payment_sheet_register")
        self.assertEqual(result["errors"], 0)
        with connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM payment_sheet_register").fetchone()[0], 1)

    def test_aggregate_portal_summaries_are_stored_separately_for_reconciliation(self):
        project_summary = pd.DataFrame([{
            "S.No.": 1, "Annexure ID": "5A27770527016633", "Total DUs": 383,
            "Central Assistance": 574.5, "Total Beneficiaries Attached": 383,
        }])
        annexure_summary = pd.DataFrame([{
            "S.No.": 1, "City Name": "NMRDA", "Total Annexure Attached": 8,
            "Total DUs": 5893, "Total Beneficiaries Attached": 5893,
        }])
        focus_summary = pd.DataFrame([{
            "Sr.No": 1, "City_Name": "NMRDA", "Total_Application": 5893,
            "SC": 812, "ST": 512, "OT": 4569,
        }])
        for frame, name, expected in [
            (project_summary, "Project Summary_BLC.xls", "project_summary"),
            (annexure_summary, "Annexure_Generated_City_BLC.xls", "annexure_summary"),
            (focus_summary, "Special Focus Group Report.xls", "special_focus_summary"),
        ]:
            self.assertEqual(classify_dataframe(frame, name), expected)
            result = import_dataframe(self.db, frame, name)
            self.assertEqual(result["errors"], 0)
        with connect(self.db) as conn:
            counts = dict(conn.execute("SELECT report_type,COUNT(*) FROM source_reference_reports GROUP BY report_type").fetchall())
        self.assertEqual(counts, {"annexure_summary": 1, "project_summary": 1, "special_focus_summary": 1})


    def test_conflict_resolution_keeps_non_conflicting_files_and_selected_snapshot(self):
        received = b"Application_No,Applicant_Name\nAPP-R-1,One\n"
        pending_a = b"Application_No,Applicant_Name\nAPP-P-1,One\n"
        pending_b = b"Application_No,Applicant_Name\nAPP-P-2,Two\n"
        preflight = preflight_uploads([
            ("Application_Received.csv", received),
            ("Application_Pending_A.csv", pending_a),
            ("Application_Pending_B.csv", pending_b),
        ])
        selected = resolve_preflight_files(preflight, {"pending": "Application_Pending_B.csv"})
        self.assertEqual([item[0] for item in selected], ["Application_Received.csv", "Application_Pending_B.csv"])

    def test_batched_import_finalizes_after_all_files(self):
        files = [
            ("Application_Received.csv", b"Application_No,Applicant_Name,Mobile_No\nAPP-B-1,One,9000000001\n"),
            ("Application_Verified.csv", b"Application_No,Applicant_Name,Mobile_No\nAPP-B-1,One,9000000001\n"),
        ]
        results = import_files(self.db, files)
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r["errors"] == 0 for r in results))
        with connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM beneficiary_master WHERE application_no='APP-B-1'").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT mobile_no FROM beneficiary_master WHERE application_no='APP-B-1'").fetchone()[0], "9000000001")

    def test_payment_sheet_valid_aadhaar_is_encrypted_and_linked_master_can_reveal(self):
        app = pd.DataFrame([{
            "Application_No": "APP-AAD-1", "Applicant_Name": "Test Person",
            "Father_Name": "Test Parent", "Category": "SC", "Mobile_No": "9000000002",
        }])
        import_dataframe(self.db, app, "Application_Received.csv", "received")
        ben = pd.DataFrame([{
            "Application No": "APP-AAD-1", "Annexure ID": "5A27770527010645",
            "Name": "Test Person", "Father Name": "Test Parent", "Category": "SC",
        }])
        import_dataframe(self.db, ben, "Beneficiaries Data_BLC.xls", "beneficiaries")
        sheet = pd.DataFrame([{
            "S.No.": 1, "CPSMS Beneficiary Code": "APP-AAD-1",
            "Beneficiary Name": "Test Person", "Father/Husband Name": "Test Parent",
            "Category": "SC", "Aadhaar Number": "123456789012",
            "Centre Share Payment Amount": "60000", "State Share Payment Amount": "40000",
            "Total Amount": "100000",
        }])
        result = import_dataframe(self.db, sheet, "PAYMENT SHEET-1.xls", "payment_sheet_register")
        self.assertEqual(result["errors"], 0)
        with connect(self.db) as conn:
            raw_cols = {r[1] for r in conn.execute("PRAGMA table_info(payment_sheet_register)")}
            self.assertNotIn("aadhaar_raw", raw_cols)
            sheet_row = conn.execute("SELECT aadhaar_ciphertext,aadhaar_last4,aadhaar_fingerprint FROM payment_sheet_register").fetchone()
            master_row = conn.execute("SELECT aadhaar_ciphertext,aadhaar_last4 FROM beneficiary_master WHERE application_no='APP-AAD-1'").fetchone()
        self.assertTrue(sheet_row[0])
        self.assertEqual(sheet_row[1], "9012")
        self.assertEqual(reveal_aadhaar(self.db, master_row[0]), "123456789012")

    def test_application_generated_register_export_is_not_reimported_as_rejected(self):
        from pmay_engine import import_file
        data = b"application_no,applicant_name,rejected_reason,current_status\nAPP-OUT-1,One,,Verified\n"
        results = import_file(self.db, "PMAY_NMRDA_Application_Status_Register.xlsx", data)
        self.assertEqual(results[0]["source_type"], "system_report")
        with connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0], 0)

    def test_init_migrates_legacy_geo_duplicate_events_and_preserves_fields(self):
        legacy_db = self.root / "legacy_duplicates.db"
        raw = sqlite3.connect(legacy_db)
        raw.executescript(SCHEMA)
        raw.execute("""INSERT INTO geo_tags(geo_id,application_no,dpr_no,name,construction_stage,remarks,created_at,updated_at)
                       VALUES('old-1','APP-GEO-LEGACY','1','Name','Foundation','', '2026-12-01','2026-12-01')""")
        raw.execute("""INSERT INTO geo_tags(geo_id,application_no,dpr_no,name,construction_stage,remarks,created_at,updated_at)
                       VALUES('old-2','APP-GEO-LEGACY','1','','Foundation','Merged note','2026-12-02','2026-12-02')""")
        raw.commit()
        raw.close()
        init_db(legacy_db)
        with connect(legacy_db) as conn:
            rows = conn.execute("SELECT COUNT(*) FROM geo_tags").fetchone()[0]
            row = conn.execute("SELECT name,remarks FROM geo_tags WHERE application_no='APP-GEO-LEGACY'").fetchone()
        self.assertEqual(rows, 1)
        self.assertEqual(tuple(row), ("Name", "Merged note"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
