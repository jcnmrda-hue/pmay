from __future__ import annotations

import tempfile
import unittest
from io import BytesIO
from pathlib import Path

import pandas as pd

from pmay_engine import classify_dataframe, import_dataframe, import_file, init_db, connect, read_upload


class PMAYImporterRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pmay_import_regression_")
        self.db = Path(self.tmp.name) / "pmay_test.db"
        init_db(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_html_xls_status_export_preflight_reads_with_lxml(self):
        payload = b"""<html><body><table><tr><th>Application No</th><th>Verification Date</th></tr><tr><td>TEST-HTML-XLS-001</td><td>15/12/2026</td></tr></table></body></html>"""
        sheets = read_upload("Application_Verified_15_December_2026.xls", payload)
        self.assertEqual(len(sheets), 1)
        self.assertEqual(sheets[0][1].iloc[0]["Application No"], "TEST-HTML-XLS-001")

    def test_status_export_takes_priority_over_mobile_profile_columns(self):
        df = pd.DataFrame([{
            "Application_No": "TEST-VERIFIED-001",
            "Applicant_Name": "Example Beneficiary",
            "Mobile_No": "9000000001",
            "Verification_Date": "12/12/2026",
        }])
        self.assertEqual(classify_dataframe(df, "Application_Verified_12_Dec_2026.xls"), "verified")
        first = import_dataframe(self.db, df, "Application_Verified_12_Dec_2026.xls")
        second = import_dataframe(self.db, df, "Application_Verified_12_Dec_2026.xls")
        self.assertEqual(first["inserted"], 1)
        self.assertEqual(first["errors"], 0)
        self.assertEqual(second["unchanged"], 1)
        with connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM applications WHERE application_no='TEST-VERIFIED-001'").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT in_verified FROM applications WHERE application_no='TEST-VERIFIED-001'").fetchone()[0], 1)

    def test_geo_filename_wins_over_approved_rejected_pending_words(self):
        df = pd.DataFrame([{
            "Application_No": "TEST-GEO-001", "Construction_Stage": "Foundation",
            "Latitude1": "21.1", "Longitude1": "79.1", "Flag": "Approved",
        }])
        name = "Geo-tagging Report (Approved_Rejected_Pending)12 December 2026.xls"
        self.assertEqual(classify_dataframe(df, name), "geo_tagging")
        result = import_dataframe(self.db, df, name)
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(result["errors"], 0)

    def test_blank_application_rows_are_skipped_not_errors(self):
        profile = pd.DataFrame([
            {"Application Number": "TEST-PROFILE-001", "Applicant Name": "Test Profile", "Mobile Number": "9000000002"},
            {"Application Number": "", "Applicant Name": "Unlinked CPSMS only", "Mobile Number": "9000000003"},
        ])
        result = import_dataframe(self.db, profile, "PMAY_NMRDA_Single_Beneficiary_Master.xlsx")
        self.assertEqual(result["errors"], 0)
        self.assertEqual(result["skipped"], 1)
        with connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM applications WHERE application_no='TEST-PROFILE-001'").fetchone()[0], 1)

    def test_marathi_application_number_and_profile_columns_are_supported(self):
        df = pd.DataFrame([{
            "अर्ज क्रमांक": "TEST-MR-001", "अर्जदाराचे नाव": "मराठी नमुना",
            "मोबाईल क्रमांक": "9000000004", "तालुका": "Nagpur Rural", "गाव": "Test Village",
        }])
        self.assertEqual(classify_dataframe(df, "Extra_Beneficiary_Profile.xlsx"), "beneficiary_profile")
        result = import_dataframe(self.db, df, "Extra_Beneficiary_Profile.xlsx")
        self.assertEqual(result["errors"], 0)
        with connect(self.db) as conn:
            row = conn.execute("SELECT application_no,applicant_name,mobile_no FROM beneficiary_master WHERE application_no='TEST-MR-001'").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[1], "मराठी नमुना")
            self.assertEqual(row[2], "9000000004")

    def test_instructions_sheet_and_import_history_are_ignored(self):
        self.assertEqual(import_file(self.db, "PMAY_Import_History.xlsx", b"not an excel file")[0]["status"], "Skipped")
        buf = BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as writer:
            pd.DataFrame(columns=["Transaction Type", "Transaction Date", "Amount"]).to_excel(writer, index=False, sheet_name="Fund Ledger")
            pd.DataFrame({"Instructions": ["Fill rows here", "Use RECEIPT or DISBURSEMENT"]}).to_excel(writer, index=False, sheet_name="Instructions")
        result = import_file(self.db, "PMAY_BLC_Fund_Ledger_Template.xlsx", buf.getvalue())
        self.assertEqual(len(result), 2)
        self.assertTrue(all(r["status"] == "Skipped" for r in result))
        self.assertTrue(all(r["errors"] == 0 for r in result))

    def test_blank_geotag_application_row_is_safe_skip(self):
        df = pd.DataFrame([
            {"Application_No": "TEST-GEO-002", "Construction_Stage": "Roof", "Flag": "Approved"},
            {"Application_No": "", "Construction_Stage": "Lintel", "Flag": "Approved"},
        ])
        result = import_dataframe(self.db, df, "Geo-tagging Report DPR-1.xls")
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(result["errors"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
