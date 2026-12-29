from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from pmay_engine import classify_dataframe, connect, import_dataframe, init_db
from report_builder import build_report_html


class GeoAndPaymentRegisterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pmay_geo_payment_")
        self.root = Path(self.tmp.name)
        self.db = self.root / "pmay_test.db"
        init_db(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_geo_stage_rows_are_distinct_events_not_duplicate_beneficiaries(self):
        geo = pd.DataFrame([
            {"Application_No": "APP-GEO-001", "Construction_Stage": "Grounding/Excavation", "Geotagged_Date": "14/12/2026", "Action_Date": "14/12/2026", "Flag": "Approved"},
            {"Application_No": "APP-GEO-001", "Construction_Stage": "Foundation", "Geotagged_Date": "14/12/2026", "Action_Date": "14/12/2026", "Flag": "Approved"},
            {"Application_No": "APP-GEO-002", "Construction_Stage": "Grounding/Excavation", "Geotagged_Date": "14/12/2026", "Action_Date": "14/12/2026", "Flag": "Approved"},
        ])
        first = import_dataframe(self.db, geo, "Geo-tagging Report (Approved_Rejected_Pending)14 December 2026.xls")
        second = import_dataframe(self.db, geo, "Geo-tagging Report (Approved_Rejected_Pending)14 December 2026.xls")
        self.assertEqual(first["source_type"], "geo_tagging")
        self.assertEqual(first["inserted"], 3)
        self.assertEqual(first["errors"], 0)
        self.assertEqual(second["inserted"], 0)
        self.assertEqual(second["updated"], 0)
        self.assertEqual(second["unchanged"], 3)
        with connect(self.db) as conn:
            rows = conn.execute("SELECT COUNT(*) FROM geo_tags").fetchone()[0]
            apps = conn.execute("SELECT COUNT(DISTINCT application_no) FROM geo_tags").fetchone()[0]
            pairs = conn.execute("SELECT COUNT(*) FROM (SELECT DISTINCT application_no,construction_stage FROM geo_tags)").fetchone()[0]
        self.assertEqual(rows, 3)
        self.assertEqual(apps, 2)
        self.assertEqual(pairs, 3)

    def test_payment_sheet_classified_as_register_not_completed_payment(self):
        df = pd.DataFrame([{
            "CPSMS Beneficiary Code": "APP-PAY-001", "Category": "General",
            "Beneficiary Name": "Test One", "Purpose": "BLC",
            "Centre Share Payment Amount": "60000", "State Share Payment Amount": "40000",
            "Total Amount": "100000", "Component code": "BLC", "Beneficiary type": "Urban",
        }])
        self.assertEqual(classify_dataframe(df, "PAYMENT SHEET-2318.xls"), "payment_sheet_register")

    def test_payment_quality_flags_duplicate_code_and_amounts_are_safe(self):
        # Add one canonical application to verify strict exact-ID linkage.
        app_df = pd.DataFrame([{"Application_No": "APP-PAY-001", "Applicant_Name": "Test One", "Category": "General"}])
        import_dataframe(self.db, app_df, "Application_Received_14 December 2026.xls", "received")

        rows = [
            {"CPSMS Beneficiary Code": "APP-PAY-001", "Category": "General", "Beneficiary Name": "Test One", "Purpose": "BLC", "Centre Share Payment Amount": "60000", "State Share Payment Amount": "40000", "Total Amount": "100000", "Component code": "BLC", "Beneficiary type": "Urban"},
            {"CPSMS Beneficiary Code": "APP-PAY-002", "Category": "OBC", "Beneficiary Name": "Test Two", "Purpose": "BLC", "Centre Share Payment Amount": "60000", "State Share Payment Amount": "", "Total Amount": "60000", "Component code": "BLC", "Beneficiary type": "Urban"},
            {"CPSMS Beneficiary Code": "APP-PAY-003", "Category": "SC", "Beneficiary Name": "Test Three", "Purpose": "BLC", "Centre Share Payment Amount": "", "State Share Payment Amount": "", "Total Amount": "", "Component code": "BLC", "Beneficiary type": "Urban"},
            {"CPSMS Beneficiary Code": "APP-PAY-004", "Category": "ST", "Beneficiary Name": "Test Four", "Purpose": "60000", "Centre Share Payment Amount": "40000", "State Share Payment Amount": "100000", "Total Amount": "", "Component code": "Labour", "Beneficiary type": ""},
            {"CPSMS Beneficiary Code": "APP-PAY-005", "Category": "GENERAL", "Beneficiary Name": "Test Five", "Purpose": "BLC", "Centre Share Payment Amount": "60000", "State Share Payment Amount": "40000", "Total Amount": "100000", "Component code": "BLC", "Beneficiary type": "Urban"},
            {"CPSMS Beneficiary Code": "APP-PAY-005", "Category": "OBC", "Beneficiary Name": "Test Five", "Purpose": "BLC", "Centre Share Payment Amount": "60000", "State Share Payment Amount": "40000", "Total Amount": "100000", "Component code": "BLC", "Beneficiary type": "Urban"},
        ]
        df = pd.DataFrame(rows)
        first = import_dataframe(self.db, df, "PAYMENT SHEET-2318.xls")
        second = import_dataframe(self.db, df, "PAYMENT SHEET-2318.xls")
        self.assertEqual(first["source_type"], "payment_sheet_register")
        self.assertEqual(first["inserted"], 6)
        self.assertEqual(first["errors"], 0)
        self.assertEqual(second["inserted"], 0)
        self.assertEqual(second["updated"], 0)
        self.assertEqual(second["unchanged"], 6, "Re-upload should not create false updates due to timestamp fields")

        with connect(self.db) as conn:
            total_rows = conn.execute("SELECT COUNT(*) FROM payment_sheet_register").fetchone()[0]
            unique_codes = conn.execute("SELECT COUNT(DISTINCT cpsms_beneficiary_code) FROM payment_sheet_register").fetchone()[0]
            exact_apps = conn.execute("SELECT COUNT(DISTINCT application_no) FROM payment_sheet_register WHERE COALESCE(application_no,'')<>''").fetchone()[0]
            duplicate_groups = conn.execute("SELECT COUNT(*) FROM (SELECT cpsms_beneficiary_code FROM payment_sheet_register GROUP BY cpsms_beneficiary_code HAVING COUNT(*)>1)").fetchone()[0]
            qualities = dict(conn.execute("SELECT quality_status,COUNT(*) FROM payment_sheet_register GROUP BY quality_status").fetchall())
            columns = {r[1] for r in conn.execute("PRAGMA table_info(payment_sheet_register)").fetchall()}
            total_amount = conn.execute("SELECT SUM(total_amount) FROM payment_sheet_register").fetchone()[0]
            legacy_payment_rows = conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0]
            cpsms_status_rows = conn.execute("SELECT COUNT(*) FROM cpsms_payment_records").fetchone()[0]
        self.assertEqual(total_rows, 6)
        self.assertEqual(unique_codes, 5)
        self.assertEqual(exact_apps, 1)
        self.assertEqual(duplicate_groups, 1)
        self.assertEqual(qualities.get("AMOUNTS_LISTED_NOT_PAYMENT_PROOF"), 3)
        self.assertEqual(qualities.get("PARTIAL_SHARE_ONLY"), 1)
        self.assertEqual(qualities.get("AMOUNT_NOT_PROVIDED"), 1)
        self.assertEqual(qualities.get("ROW_ALIGNMENT_REVIEW"), 1)
        self.assertEqual(total_amount, 360000.0)
        self.assertEqual(legacy_payment_rows, 0, "Payment Sheet amount register must not become credited payments")
        self.assertEqual(cpsms_status_rows, 0, "Payment Sheet must not become CPSMS status rows")
        self.assertNotIn("aadhaar_raw", columns)
        self.assertNotIn("account_number", columns)
        self.assertNotIn("ifsc", columns)
        self.assertNotIn("bank_account", columns)

    def test_payment_rows_uploaded_before_applications_are_linked_later(self):
        df = pd.DataFrame([{
            "CPSMS Beneficiary Code": "APP-LATE-001", "Category": "OBC",
            "Beneficiary Name": "Later Applicant", "Purpose": "BLC",
            "Centre Share Payment Amount": "60000", "State Share Payment Amount": "40000",
            "Total Amount": "100000", "Component code": "BLC", "Beneficiary type": "Urban",
        }])
        import_dataframe(self.db, df, "PAYMENT SHEET-2318.xls", "payment_sheet_register")
        with connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT application_no FROM payment_sheet_register").fetchone()[0], "")
        app_df = pd.DataFrame([{"Application_No": "APP-LATE-001", "Applicant_Name": "Later Applicant", "Category": "OBC"}])
        import_dataframe(self.db, app_df, "Application_Received_14 December 2026.xls", "received")
        with connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT application_no FROM payment_sheet_register").fetchone()[0], "APP-LATE-001")

    def test_reused_cpsms_code_links_only_the_master_identity(self):
        app_df = pd.DataFrame([{
            "Application_No": "APP-DUP-001",
            "Applicant_Name": "Sudhakr Ganapat Dahake",
            "Father_Name": "Ganapat dahake",
            "Category": "General",
        }])
        import_dataframe(self.db, app_df, "Application_Received_14 December 2026.xls", "received")

        payment_df = pd.DataFrame([
            {
                "CPSMS Beneficiary Code": "APP-DUP-001", "Category": "General",
                "Beneficiary Name": "Sudhakr Ganapat Dahake", "Father/Husband Name": "Ganapat dahake",
                "Purpose": "PMAY 2.0 BLC", "Centre Share Payment Amount": "60000",
                "State Share Payment Amount": "40000", "Total Amount": "100000",
                "Component code": "1", "Beneficiary type": "Labour",
            },
            {
                "CPSMS Beneficiary Code": "APP-DUP-001", "Category": "OBC",
                "Beneficiary Name": "Sunil Wamanrao Kalbande", "Father/Husband Name": "Wamanrao Kalbande",
                "Purpose": "PMAY 2.0 BLC", "Centre Share Payment Amount": "60000",
                "State Share Payment Amount": "40000", "Total Amount": "100000",
                "Component code": "1", "Beneficiary type": "Labour",
            },
        ])
        first = import_dataframe(self.db, payment_df, "PAYMENT SHEET-2318(1).xls", "payment_sheet_register")
        second = import_dataframe(self.db, payment_df, "PAYMENT SHEET-2318(1).xls", "payment_sheet_register")
        self.assertEqual(first["inserted"], 2)
        self.assertEqual(first["errors"], 0)
        self.assertEqual(second["inserted"], 0)
        self.assertEqual(second["updated"], 0)
        self.assertEqual(second["unchanged"], 2)

        with connect(self.db) as conn:
            rows = conn.execute(
                "SELECT source_row,beneficiary_name,category,application_no,identity_review_status,total_amount "
                "FROM payment_sheet_register ORDER BY source_row"
            ).fetchall()
            duplicate_groups = conn.execute(
                "SELECT COUNT(*) FROM (SELECT cpsms_beneficiary_code FROM payment_sheet_register "
                "GROUP BY cpsms_beneficiary_code HAVING COUNT(*)>1)"
            ).fetchone()[0]

        self.assertEqual(len(rows), 2)
        self.assertEqual(duplicate_groups, 1)
        self.assertEqual(rows[0]["application_no"], "APP-DUP-001")
        self.assertEqual(rows[0]["identity_review_status"], "MASTER_MATCH_IN_REUSED_CODE_GROUP")
        self.assertEqual(rows[1]["application_no"], "")
        self.assertEqual(rows[1]["identity_review_status"], "IDENTITY_MISMATCH_REVIEW")
        self.assertEqual(sum(float(row["total_amount"] or 0) for row in rows), 200000.0)

    def test_officer_report_shows_geo_apps_and_stage_records_separately(self):
        geo = pd.DataFrame([
            {"Application_No": "APP-REP-001", "Construction_Stage": "Grounding/Excavation", "Flag": "Approved"},
            {"Application_No": "APP-REP-001", "Construction_Stage": "Foundation", "Flag": "Approved"},
            {"Application_No": "APP-REP-002", "Construction_Stage": "Grounding/Excavation", "Flag": "Approved"},
        ])
        import_dataframe(self.db, geo, "Geo-tagging Report 14 December 2026.xls")
        report = build_report_html(self.db, self.root, "Geo-tagging Progress", language="English")
        self.assertIn("Geo-tagged applications", report)
        self.assertIn("Stage event records", report)
        self.assertIn(">2</b>", report)
        self.assertIn(">3</b>", report)


if __name__ == "__main__":
    unittest.main(verbosity=2)
