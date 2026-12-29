from __future__ import annotations

import sqlite3
import tempfile
from contextlib import closing
import unittest
from pathlib import Path

import pandas as pd

from pmay_engine import connect, import_dataframe, init_db
from noc_tracking import (
    init_noc_tracking, get_noc_records, update_noc_records,
    import_noc_status_dataframe, build_noc_summary, source_abstract_validation,
)


class NOCTrackingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pmay_noc_")
        self.root = Path(self.tmp.name)
        self.db = self.root / "pmay_integrated.db"
        init_db(self.db)
        import_dataframe(self.db, pd.DataFrame([
            {"Application_No": "APP-NOC-001", "Applicant_Name": "Applicant One"},
            {"Application_No": "APP-NOC-002", "Applicant_Name": "Applicant Two"},
        ]), "Application_Received.xlsx", "received")
        with connect(self.db) as conn:
            conn.execute("INSERT INTO beneficiaries(application_no,name,created_at,updated_at) VALUES(?,?,?,?)", ("APP-NOC-001", "Beneficiary One", "now", "now"))
            conn.execute("INSERT INTO beneficiary_dpr(application_no,dpr_no) VALUES(?,?)", ("APP-NOC-001", "2"))
        init_noc_tracking(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_one_row_per_application_and_default_pending(self):
        df = get_noc_records(self.db)
        self.assertEqual(df.application_no.nunique(), 2)
        self.assertEqual(len(df), 2)
        self.assertEqual(df.noc_status.value_counts().to_dict(), {"Pending": 2})
        first = df.set_index("application_no").loc["APP-NOC-001"]
        self.assertEqual(first.record_type, "Applicant + Beneficiary")
        self.assertEqual(first.dpr_list, "DPR-2")

    def test_mark_received_and_revert_pending_audits_both_changes(self):
        result = update_noc_records(self.db, [{"application_no": "APP-NOC-001", "noc_status": "Received", "gram_panchayat": "GP A", "reference_no": "NOC-01"}], "TEST OFFICER")
        self.assertEqual(result["changed"], 1)
        row = get_noc_records(self.db).set_index("application_no").loc["APP-NOC-001"]
        self.assertEqual(row.noc_status, "Received")
        self.assertTrue(row.received_date)
        update_noc_records(self.db, [{"application_no": "APP-NOC-001", "noc_status": "Pending"}], "TEST OFFICER")
        row = get_noc_records(self.db).set_index("application_no").loc["APP-NOC-001"]
        self.assertEqual(row.noc_status, "Pending")
        self.assertEqual(row.received_date, "")
        # sqlite3.Connection.__exit__ commits/rolls back but does NOT close the
        # underlying file handle. Close explicitly so Windows can remove the
        # TemporaryDirectory during tearDown (WinError 32 otherwise).
        with closing(sqlite3.connect(self.db)) as conn:
            with conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM noc_status_history WHERE application_no='APP-NOC-001'").fetchone()[0], 2)

    def test_rejected_and_withdrawn_are_hidden_from_noc_and_updates_are_blocked(self):
        with connect(self.db) as conn:
            conn.execute("UPDATE applications SET application_status_raw='Rejected' WHERE application_no='APP-NOC-001'")
            conn.execute("UPDATE applications SET application_status_raw='Withdrawn' WHERE application_no='APP-NOC-002'")
        records = get_noc_records(self.db)
        self.assertTrue(records.empty)
        result = update_noc_records(self.db, [
            {"application_no": "APP-NOC-001", "noc_status": "Received"},
            {"application_no": "APP-NOC-002", "noc_status": "Received"},
        ], "TEST OFFICER")
        self.assertEqual(result["changed"], 0)
        self.assertEqual(len(result["errors"]), 2)
        self.assertTrue(all(("excluded from NOC tracking" in error) for error in result["errors"]))

    def test_not_received_text_is_not_mistaken_for_received(self):
        frame = pd.DataFrame([{"Application Number": "APP-NOC-001", "NOC Status": "Not Received"}])
        result = import_noc_status_dataframe(self.db, frame, "IMPORTER")
        self.assertEqual(result["changed"], 0)
        self.assertEqual(result["unchanged"], 1)
        row = get_noc_records(self.db).set_index("application_no").loc["APP-NOC-001"]
        self.assertEqual(row.noc_status, "Pending")

    def test_bulk_import_requires_application_number_and_status(self):
        good = pd.DataFrame([{"Application Number": "APP-NOC-002", "NOC Status": "Received", "Gram Panchayat": "GP B"}])
        result = import_noc_status_dataframe(self.db, good, "IMPORTER")
        self.assertEqual(result["changed"], 1)
        row = get_noc_records(self.db).set_index("application_no").loc["APP-NOC-002"]
        self.assertEqual(row.noc_status, "Received")
        bad = import_noc_status_dataframe(self.db, pd.DataFrame([{"Name": "Applicant Two"}]))
        self.assertIn("Required columns", bad["errors"][0])

    def test_cross_source_location_disagreement_is_flagged_for_review(self):
        with connect(self.db) as conn:
            conn.execute(
                "UPDATE applications SET taluka='HINGNA', village='WAGDARA' WHERE application_no='APP-NOC-001'"
            )
            conn.execute(
                "UPDATE beneficiary_master SET taluka='MOUDA', village='PIMPALGAON' WHERE application_no='APP-NOC-001'"
            )
        row = get_noc_records(self.db).set_index("application_no").loc["APP-NOC-001"]
        self.assertEqual(str(row.taluka).casefold(), "multiple / review")
        self.assertEqual(str(row.village).casefold(), "multiple / review")
        self.assertEqual(str(row.location_source).casefold(), "multiple / review")
        self.assertIn("differ across source registers", row.location_conflict_reason)

    def test_explicit_manual_location_mapping_remains_authoritative(self):
        with connect(self.db) as conn:
            conn.execute("UPDATE applications SET taluka='HINGNA', village='WAGDARA' WHERE application_no='APP-NOC-001'")
            conn.execute(
                "UPDATE beneficiary_master SET taluka='MOUDA', village='PIMPALGAON' WHERE application_no='APP-NOC-001'"
            )
            conn.execute(
                "INSERT INTO application_location_mappings(application_no,taluka,village,gram_panchayat,source_file,updated_at) VALUES(?,?,?,?,?,?)",
                ("APP-NOC-001", "KAMPTEE", "KORADI", "KORADI GP", "OFFICER MANUAL", "now"),
            )
        row = get_noc_records(self.db).set_index("application_no").loc["APP-NOC-001"]
        self.assertEqual(row.taluka, "KAMPTEE")
        self.assertEqual(row.village, "KORADI")
        self.assertEqual(row.gram_panchayat, "KORADI GP")
        self.assertEqual(row.location_source, "Manual Location Mapping")

    def test_noc_update_is_persisted_and_visible_on_fresh_read_after_save(self):
        result = update_noc_records(self.db, [{
            "application_no": "APP-NOC-001", "noc_status": "Received",
            "received_date": "2026-12-23", "reference_no": "NOC-2026-01",
            "gram_panchayat": "GP A", "remarks": "Received at office",
        }], "TEST OFFICER")
        self.assertEqual(result["changed"], 1)
        fresh = get_noc_records(self.db).set_index("application_no").loc["APP-NOC-001"]
        self.assertEqual(fresh.noc_status, "Received")
        self.assertEqual(fresh.received_date, "2026-12-23")
        self.assertEqual(fresh.reference_no, "NOC-2026-01")
        self.assertEqual(fresh.updated_by, "TEST OFFICER")
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM noc_status_history WHERE application_no='APP-NOC-001' AND new_status='Received'").fetchone()[0], 1)

    def test_report_totals_match_unique_application_rows(self):
        df = get_noc_records(self.db)
        summary = build_noc_summary(df, "Taluka")
        self.assertEqual(int(summary["Total Records"].sum()), 2)

    def test_bulk_import_collapses_identical_duplicates_and_blocks_conflicting_duplicates(self):
        identical = pd.DataFrame([
            {"Application Number": "APP-NOC-002", "NOC Status": "Received"},
            {"Application Number": "APP-NOC-002", "NOC Status": "Received"},
        ])
        result = import_noc_status_dataframe(self.db, identical, "IMPORTER")
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["duplicates_collapsed"], 1)
        conflicting = pd.DataFrame([
            {"Application Number": "APP-NOC-001", "NOC Status": "Received"},
            {"Application Number": "APP-NOC-001", "NOC Status": "Pending"},
        ])
        result2 = import_noc_status_dataframe(self.db, conflicting, "IMPORTER")
        self.assertTrue(any("conflicting duplicate rows" in message for message in result2["errors"]))
        row = get_noc_records(self.db).set_index("application_no").loc["APP-NOC-001"]
        self.assertEqual(row.noc_status, "Pending")

    def test_village_report_keeps_same_named_villages_in_different_talukas_separate(self):
        frame = pd.DataFrame([
            {"application_no": "A1", "taluka": "HINGNA", "village": "RAM", "noc_status": "Pending"},
            {"application_no": "A2", "taluka": "KAMPTEE", "village": "RAM", "noc_status": "Received"},
        ])
        report = build_noc_summary(frame, "Village")
        self.assertEqual(len(report), 2)
        self.assertEqual(set(report["Taluka"]), {"HINGNA", "KAMPTEE"})

    def test_officer_gram_panchayat_value_overrides_source_register_label(self):
        sidecar = self.root / "taluka_village_beneficiary_register.db"
        # Always close the sidecar database handle; the built-in sqlite3
        # context manager does not close connections on Windows.
        with closing(sqlite3.connect(sidecar)) as conn:
            with conn:
                conn.execute("CREATE TABLE taluka_village_register_rows(application_no TEXT,taluka TEXT,village TEXT,gram_panchayat TEXT)")
                conn.execute("INSERT INTO taluka_village_register_rows VALUES(?,?,?,?)", ("APP-NOC-001", "HINGANA", "RAM", "SOURCE GP"))
        source_row = get_noc_records(self.db).set_index("application_no").loc["APP-NOC-001"]
        self.assertEqual(source_row.gram_panchayat, "SOURCE GP")
        update_noc_records(self.db, [{"application_no": "APP-NOC-001", "noc_status": "Received", "gram_panchayat": "OFFICER GP"}], "OFFICER")
        updated_row = get_noc_records(self.db).set_index("application_no").loc["APP-NOC-001"]
        self.assertEqual(updated_row.gram_panchayat, "OFFICER GP")

    def test_noc_page_is_dedicated_and_keeps_received_pending_controls(self):
        app_source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
        self.assertIn('"noc": ("NOC Tracking", "ना-हरकत प्रमाणपत्र नोंद")', app_source)
        self.assertIn('elif page == "NOC Tracking":', app_source)
        noc_page = app_source.split('elif page == "NOC Tracking":', 1)[1].split(
            'elif page == "Excel Auto Import":', 1
        )[0]
        self.assertIn("NOC Received", noc_page)
        self.assertIn("NOC Pending", noc_page)
        overview = app_source.split('if page == "Overview Dashboard":', 1)[1].split(
            'elif page == "Taluka-wise Progress":', 1
        )[0]
        self.assertNotIn("NOC Received", overview)
        self.assertNotIn("NOC Pending", overview)
        self.assertNotIn("NOC Applications / Beneficiaries", overview)

    def test_taluka_report_includes_each_official_taluka_even_when_zero(self):
        frame = pd.DataFrame([{"application_no": "A1", "taluka": "MOUDA", "noc_status": "Pending"}])
        report = build_noc_summary(frame, "Taluka")
        self.assertIn("KUHI", set(report["Taluka"]))
        self.assertEqual(int(report.loc[report["Taluka"].eq("KUHI"), "Total Records"].iloc[0]), 0)

    def test_source_pdf_abstract_omits_printed_grand_total_and_sums_taluka_rows(self):
        frame, checks = source_abstract_validation()
        self.assertEqual(len(frame), 10)  # nine talukas + computed sum row only
        self.assertNotIn("PDF GRAND TOTAL", set(frame["Taluka"]))
        self.assertEqual(int(frame.iloc[-1]["PDF Total Beneficiaries"]), 4461)
        self.assertEqual(int(frame.iloc[-1]["PDF NOC Received"]), 2904)
        self.assertEqual(int(frame.iloc[-1]["PDF NOC Pending"]), 1557)
        self.assertEqual(checks["taluka_received_plus_pending_gap"], 0)


if __name__ == "__main__":
    unittest.main()
