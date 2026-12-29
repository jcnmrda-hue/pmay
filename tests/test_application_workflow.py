from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from pmay_engine import connect, import_dataframe, init_db
from workflow_status import build_application_workflow, workflow_display_frame


class ApplicationWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pmay_workflow_")
        self.db = Path(self.tmp.name) / "pmay_workflow.db"
        init_db(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def _verified(self, app_no: str):
        return import_dataframe(
            self.db,
            pd.DataFrame([{"Application_No": app_no, "Applicant_Name": f"Name {app_no}"}]),
            "Application_Verified.xlsx",
            "verified",
        )

    def test_verified_without_dpr_or_geo_is_pending_for_geotagging(self):
        self._verified("APP-WF-001")
        row = build_application_workflow(self.db, "APP-WF-001").iloc[0]
        self.assertEqual(row["citizen_status"], "Verified")
        self.assertEqual(row["dpr_status"], "Not in DPR")
        self.assertEqual(row["application_geotag_status"], "Pending for Geotagging")
        self.assertEqual(row["verification_dpr_status"], "Verified – Pending for Geotagging")

    def test_workflow_query_releases_database_file_handle(self):
        """The workflow reader must close SQLite handles so Windows can clean up."""
        self._verified("APP-WF-CLOSE-001")
        build_application_workflow(self.db, "APP-WF-CLOSE-001")
        renamed_db = self.db.with_name("pmay_workflow_released.db")
        self.db.replace(renamed_db)
        self.assertTrue(renamed_db.exists())

    def test_application_geotag_exact_application_number_updates_workflow_but_not_dpr(self):
        self._verified("APP-WF-002")
        df = pd.DataFrame([{
            "Application_ID": "APP-WF-002", "Latitude": 21.145, "Longitude": 79.088,
            "Verified_By": "Field Officer", "Verified_Date": "22/12/2026",
        }])
        result = import_dataframe(self.db, df, "Application Geotagging Register.xlsx")
        self.assertEqual(result["source_type"], "application_geo_tagged")
        self.assertEqual(result["errors"], 0)
        row = build_application_workflow(self.db, "APP-WF-002").iloc[0]
        self.assertEqual(row["application_geotag_status"], "Application Geo-tagged")
        self.assertEqual(row["dpr_status"], "Not in DPR", "Geo-tagging must not create false DPR membership")
        self.assertEqual(row["verification_dpr_status"], "Verified – Geo-tagged; DPR Inclusion Pending")
        with connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM beneficiary_dpr WHERE application_no='APP-WF-002'").fetchone()[0], 0)

    def test_generic_geotagging_excel_is_classified_as_application_geo_tag(self):
        self._verified("APP-WF-GENERIC-GEO")
        df = pd.DataFrame([{
            "Application Number": "APP-WF-GENERIC-GEO", "Latitude": 21.145,
            "Longitude": 79.088,
        }])
        result = import_dataframe(self.db, df, "Geotagging.xlsx")
        self.assertEqual(result["source_type"], "application_geo_tagged")
        self.assertEqual(result["errors"], 0)
        row = build_application_workflow(self.db, "APP-WF-GENERIC-GEO").iloc[0]
        self.assertEqual(row["application_geotag_status"], "Application Geo-tagged")

    def test_official_dpr_membership_is_detected_separately(self):
        self._verified("APP-WF-003")
        ben = pd.DataFrame([{"Application_No": "APP-WF-003", "Annexure_ID": "5A27770527013277", "Name": "Name APP-WF-003"}])
        result = import_dataframe(self.db, ben, "DPR-4 Beneficiaries.xlsx")
        self.assertEqual(result["source_type"], "beneficiaries")
        row = build_application_workflow(self.db, "APP-WF-003").iloc[0]
        self.assertEqual(row["dpr_status"], "In DPR")
        self.assertEqual(row["dpr_list"], "4")
        self.assertEqual(row["application_geotag_status"], "Pending for Geotagging")

    def test_construction_stage_geo_tag_creates_payment_process_queue(self):
        self._verified("APP-WF-004")
        geo = pd.DataFrame([{
            "Application_No": "APP-WF-004", "Construction_Stage": "Foundation",
            "Latitude1": 21.145, "Longitude1": 79.088, "Flag": "Approved",
        }])
        import_dataframe(self.db, geo, "Construction Geo-tagging Report DPR-4.xlsx")
        row = build_application_workflow(self.db, "APP-WF-004").iloc[0]
        self.assertEqual(row["construction_stage_status"], "Construction Stage Geo-tagged")
        self.assertEqual(row["payment_process_status"], "Pending for Payment & Process")
        self.assertEqual(row["next_action"], "Pending for Payment & Process")

    def test_linked_successful_payment_removes_pending_payment_queue(self):
        self._verified("APP-WF-005")
        geo = pd.DataFrame([{
            "Application_No": "APP-WF-005", "Construction_Stage": "Foundation",
            "Latitude1": 21.145, "Longitude1": 79.088, "Flag": "Approved",
        }])
        import_dataframe(self.db, geo, "Construction Geo-tagging Report DPR-4.xlsx")
        payment = pd.DataFrame([{
            "Application_No": "APP-WF-005", "Installment": "1st", "Amount": "60000",
            "Payment_Status": "Paid", "Transaction_ID": "UTR-WF-005",
        }])
        import_dataframe(self.db, payment, "PMAY Application Payments.xlsx", "payments")
        row = build_application_workflow(self.db, "APP-WF-005").iloc[0]
        self.assertEqual(row["payment_process_status"], "Payment Success Recorded")
        self.assertNotEqual(row["payment_process_status"], "Pending for Payment & Process")

    def test_non_verified_application_is_not_put_in_verified_queue(self):
        import_dataframe(
            self.db,
            pd.DataFrame([{"Application_No": "APP-WF-006", "Applicant_Name": "Name APP-WF-006"}]),
            "Application_Received.xlsx",
            "received",
        )
        row = build_application_workflow(self.db, "APP-WF-006").iloc[0]
        self.assertEqual(row["citizen_status"], "Received")
        self.assertTrue(row["verification_dpr_status"].startswith("Outside Verified Workflow"))

    def test_rejected_and_withdrawn_are_excluded_from_operational_workflow_but_available_to_citizen_lookup(self):
        rejected = pd.DataFrame([{"Application_No": "APP-WF-REJECTED", "Applicant_Name": "Rejected Person"}])
        withdrawn = pd.DataFrame([{"Application_No": "APP-WF-WITHDRAWN", "Applicant_Name": "Withdrawn Person"}])
        import_dataframe(self.db, rejected, "Application_Rejected.xlsx", "rejected")
        import_dataframe(self.db, withdrawn, "Application_Withdrawn.xlsx", "withdrawn")

        operational = build_application_workflow(self.db)
        self.assertNotIn("APP-WF-REJECTED", set(operational["application_no"]))
        self.assertNotIn("APP-WF-WITHDRAWN", set(operational["application_no"]))

        citizen_rejected = build_application_workflow(
            self.db, "APP-WF-REJECTED", include_rejected_withdrawn=True
        )
        citizen_withdrawn = build_application_workflow(
            self.db, "APP-WF-WITHDRAWN", include_rejected_withdrawn=True
        )
        self.assertEqual(citizen_rejected.iloc[0]["citizen_status"], "Rejected")
        self.assertEqual(citizen_withdrawn.iloc[0]["citizen_status"], "Withdrawn")

    def test_workflow_display_excludes_mobile_and_aadhaar_fields(self):
        self._verified("APP-WF-007")
        view = workflow_display_frame(build_application_workflow(self.db, "APP-WF-007"))
        self.assertIn("Citizen Status", view.columns)
        self.assertIn("DPR Status", view.columns)
        self.assertNotIn("mobile_no", view.columns)
        self.assertNotIn("aadhaar", " ".join(view.columns).lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
