from __future__ import annotations

import unittest
from unittest.mock import patch

import pandas as pd

from operational_drilldown import build_taluka_operational_data


class TalukaOperationalDrilldownTests(unittest.TestCase):
    def setUp(self):
        self.people = pd.DataFrame([
            {"application_no":"A1", "applicant_name":"One", "record_type":"Beneficiary", "taluka":"MOUDA", "village":"V1", "gram_panchayat":"GP1", "dpr_list":"DPR-1", "application_status":"Verified", "noc_status":"Pending"},
            {"application_no":"A2", "applicant_name":"Two", "record_type":"Applicant", "taluka":"MOUDA", "village":"", "gram_panchayat":"", "dpr_list":"Not in DPR", "application_status":"Verified", "noc_status":"Received"},
            {"application_no":"A3", "applicant_name":"Three", "record_type":"Applicant + Beneficiary", "taluka":"HINGANA", "village":"V2", "gram_panchayat":"GP2", "dpr_list":"DPR-2", "application_status":"Verified", "noc_status":"Received"},
            {"application_no":"A4", "applicant_name":"Four", "record_type":"Beneficiary", "taluka":"MOUDA", "village":"V3", "gram_panchayat":"GP3", "dpr_list":"DPR-1", "application_status":"Rejected", "noc_status":"Pending"},
        ])
        self.workflow = pd.DataFrame([
            {"application_no":"A1", "citizen_status":"Verified", "dpr_status":"In DPR", "application_geotag_status":"Pending for Geotagging", "construction_stage_status":"Construction Stage Geo-tagged", "payment_process_status":"Pending for Payment & Process", "stage_count":1, "stage_list":"Grounding"},
            {"application_no":"A2", "citizen_status":"Verified", "dpr_status":"Not in DPR", "application_geotag_status":"Coordinate Review Required", "construction_stage_status":"Pending for Construction Stage Geotagging", "payment_process_status":"Not Yet at Construction Payment Stage", "stage_count":0, "stage_list":""},
            {"application_no":"A3", "citizen_status":"Verified", "dpr_status":"In DPR", "application_geotag_status":"Application Geo-tagged", "construction_stage_status":"Construction Stage Geo-tagged", "payment_process_status":"Payment Success Recorded", "stage_count":2, "stage_list":"Grounding, Foundation"},
            {"application_no":"A4", "citizen_status":"Rejected", "dpr_status":"In DPR", "application_geotag_status":"Pending for Geotagging", "construction_stage_status":"Pending for Construction Stage Geotagging", "payment_process_status":"Not Yet at Construction Payment Stage", "stage_count":0, "stage_list":""},
        ])
        self.installments = pd.DataFrame([
            {"application_no":"A1", "beneficiary_name":"One", "taluka":"MOUDA", "village":"V1", "dpr":"DPR-1", "citizen_status":"Verified", "noc_status":"Pending", "installment_code":"I1", "installment":"First Installment", "queue_status":"Pending Verification", "payment_status":"PENDING", "expected_amount":100000.0, "paid_amount":0.0, "balance_due":100000.0, "verification_status":"PENDING", "stage_completed":"Grounding/Excavation + Foundation"},
            {"application_no":"A3", "beneficiary_name":"Three", "taluka":"HINGNA", "village":"V2", "dpr":"DPR-2", "citizen_status":"Verified", "noc_status":"Received", "installment_code":"I1", "installment":"First Installment", "queue_status":"Payment to Make", "payment_status":"PARTIAL", "expected_amount":100000.0, "paid_amount":60000.0, "balance_due":40000.0, "verification_status":"VERIFIED", "stage_completed":"Grounding/Excavation + Foundation"},
        ])

    def test_builds_verified_only_taluka_mapping_geo_and_payment_counts(self):
        stage_map = {"A1":{"Grounding/Excavation"}, "A3":{"Grounding/Excavation", "Foundation"}}
        with patch("operational_drilldown.get_noc_records", return_value=self.people), \
             patch("operational_drilldown.build_application_workflow", return_value=self.workflow), \
             patch("operational_drilldown._stage_map", return_value=stage_map), \
             patch("operational_drilldown.get_installment_records", return_value=self.installments):
            result = build_taluka_operational_data("unused.db")

        summary = result["summary"].set_index("Taluka")
        self.assertEqual(int(summary.loc["MOUDA", "Verified Applications"]), 2)
        self.assertEqual(int(summary.loc["MOUDA", "Taluka Mapping Pending"]), 0)
        self.assertEqual(int(summary.loc["MOUDA", "Village Mapping Pending"]), 1)
        self.assertEqual(int(summary.loc["MOUDA", "Location Mapped"]), 1)
        self.assertEqual(int(summary.loc["MOUDA", "DPR Inclusion Pending"]), 1)
        self.assertEqual(int(summary.loc["MOUDA", "Application Geo-tag Pending"]), 1)
        self.assertEqual(int(summary.loc["MOUDA", "Coordinate Review Required"]), 1)
        self.assertEqual(int(summary.loc["MOUDA", "DPR Beneficiaries"]), 1)
        self.assertEqual(int(summary.loc["MOUDA", "Grounding/Excavation Completed"]), 1)
        self.assertEqual(int(summary.loc["MOUDA", "Pending Foundation"]), 1)
        self.assertEqual(int(summary.loc["MOUDA", "I1 Pending Verification"]), 1)
        self.assertEqual(int(summary.loc["HINGNA", "I1 Payment to Make"]), 1)
        self.assertEqual(int(summary.loc["HINGNA", "I1 Partially Paid"]), 1)
        self.assertEqual(float(summary.loc["HINGNA", "I1 Payment to Make Amount (₹)"]), 40000.0)
        self.assertEqual(len(result["applications"]), 3, "Rejected rows must not appear in the verified action list")
        self.assertEqual(len(result["beneficiaries"]), 2)

    def test_stage_completion_does_not_change_installment_payment_status(self):
        stage_map = {"A1":{"Grounding/Excavation", "Foundation"}}
        installs = self.installments.iloc[[0]].copy()
        with patch("operational_drilldown.get_noc_records", return_value=self.people), \
             patch("operational_drilldown.build_application_workflow", return_value=self.workflow), \
             patch("operational_drilldown._stage_map", return_value=stage_map), \
             patch("operational_drilldown.get_installment_records", return_value=installs):
            result = build_taluka_operational_data("unused.db")
        summary = result["summary"].set_index("Taluka")
        self.assertEqual(int(summary.loc["MOUDA", "Grounding/Excavation Completed"]), 1)
        self.assertEqual(int(summary.loc["MOUDA", "Foundation Completed"]), 1)
        self.assertEqual(int(summary.loc["MOUDA", "I1 Pending Verification"]), 1)
        self.assertEqual(int(summary.loc["MOUDA", "I1 Paid"]), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
