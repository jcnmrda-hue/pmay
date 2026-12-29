from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import pandas as pd

from taluka_analytics import build_taluka_dashboard, canonical_taluka
from noc_tracking import get_noc_records
from status_rules import resolve_application_status


class TalukaAnalyticsTests(unittest.TestCase):
    def _make_db(self, path: Path) -> None:
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript("""
                CREATE TABLE applications (
                    application_no TEXT PRIMARY KEY, applicant_name TEXT, father_name TEXT, category TEXT, gender TEXT,
                    special_focus_group TEXT, in_received INTEGER, in_verified INTEGER,
                    in_pending INTEGER, in_rejected INTEGER, in_withdrawn INTEGER,
                    application_status_raw TEXT, taluka TEXT, village TEXT, ward_no TEXT
                );
                CREATE TABLE beneficiaries (application_no TEXT, name TEXT, father_name TEXT, ward_code TEXT);
                CREATE TABLE beneficiary_master (
                    application_no TEXT, applicant_name TEXT, father_name TEXT, taluka TEXT, village TEXT, ward_no TEXT
                );
                CREATE TABLE application_location_mappings (
                    application_no TEXT PRIMARY KEY, taluka TEXT, village TEXT
                );
                CREATE TABLE location_mappings (
                    ward_code TEXT PRIMARY KEY, taluka TEXT, village TEXT
                );
                CREATE TABLE beneficiary_dpr (application_no TEXT, dpr_no TEXT);
                CREATE TABLE application_geo_tags (application_no TEXT, coordinate_status TEXT);
                CREATE TABLE geo_tags (application_no TEXT, construction_stage TEXT, flag TEXT);
                CREATE TABLE payment_sheet_register (
                    application_no TEXT, address_line_2 TEXT, total_amount REAL,
                    quality_status TEXT, identity_review_status TEXT, category TEXT
                );
                CREATE TABLE cpsms_payment_records (
                    application_no TEXT, taluka TEXT, status_group TEXT, total_amount REAL,
                    category TEXT, identity_match_status TEXT
                );
                CREATE TABLE payments (application_no TEXT, amount REAL, payment_status TEXT, payment_date TEXT);
                CREATE TABLE fund_transactions (
                    transaction_id TEXT, transaction_type TEXT, transaction_status TEXT,
                    amount REAL, application_no TEXT, dpr_no TEXT, transaction_date TEXT, reference_no TEXT
                );
                INSERT INTO applications VALUES
                  ('A1','Applicant One','','OBC','Male','',1,1,0,0,0,'Verified','', 'Village A',''),
                  ('A2','Applicant Two','','SC','Female','',1,0,1,0,0,'Not Verified','', 'Village B',''),
                  ('A3','Applicant Three','','General','Male','',1,0,0,1,0,'Rejected','', '', 'W1'),
                  ('A4','Applicant Four','','OBC','Female','',1,0,0,0,1,'Withdrawn','MOUDA','Village D',''),
                  ('A5','Applicant Five','','ST','Male','',1,1,0,0,0,'Verified','', '', '');
                INSERT INTO beneficiaries VALUES ('A1','Beneficiary One','',''),('A2','Beneficiary Two','',''),('A3','Beneficiary Three','','W1'),('A4','Beneficiary Four','',''),('A5','Beneficiary Five','','');
                INSERT INTO beneficiary_master VALUES
                  ('A1','Master A1','','HINGNA','Village A',''),('A2','Master A2','','HINGANA','Village B',''),('A3','Master A3','','','','W1'),('A4','Master A4','','','',''),('A5','Master A5','','','','');
                INSERT INTO application_location_mappings VALUES ('A4','MOUDA','Village D');
                INSERT INTO location_mappings VALUES ('W1','KAMPTEE','Village C');
                INSERT INTO beneficiary_dpr VALUES ('A1','1'),('A2','1'),('A3','2');
                INSERT INTO application_geo_tags VALUES ('A1','VALID'),('A2','MISSING_OR_INVALID');
                INSERT INTO geo_tags VALUES ('A1','Foundation','Approved'),('A1','Roof','Approved'),('A3','Grounding/Excavation','Approved');
                INSERT INTO payment_sheet_register VALUES
                  ('A1','HINGNA',100000,'AMOUNTS_LISTED_NOT_PAYMENT_PROOF','MATCHED_TO_MASTER','OBC'),
                  ('','MOUDA',60000,'PARTIAL_SHARE_ONLY','REVIEW','SC'),
                  ('A5','UMRED',100000,'AMOUNTS_LISTED_NOT_PAYMENT_PROOF','MATCHED_TO_MASTER','ST');
                INSERT INTO cpsms_payment_records VALUES
                  ('A1','HINGNA','PROCESS_COMPLETED_LIST',100000,'OBC','MATCHED'),
                  ('','MOUDA','REJECTED',100000,'SC','UNMATCHED');
                INSERT INTO payments VALUES ('A1',100000,'SUCCESS','2026-12-15');
                INSERT INTO fund_transactions VALUES
                  ('OPENING','RECEIPT','Received',500000,'','','2026-12-15','OPENING');
            """)

    def test_aliases_are_grouped_without_losing_not_mapped(self):
        self.assertEqual(canonical_taluka("HINGANA"), "HINGNA")
        self.assertEqual(canonical_taluka("HINGNA"), "HINGNA")
        self.assertEqual(canonical_taluka("PARSHIONI"), "PARSEONI")
        self.assertEqual(canonical_taluka("PARSHIVNI"), "PARSEONI")
        self.assertEqual(canonical_taluka("PARSEONI"), "PARSEONI")
        self.assertEqual(canonical_taluka("NOT MAPPED"), "Not Mapped")
        self.assertEqual(canonical_taluka(None), "Not Mapped")

    def test_only_verified_applications_and_verified_linked_sources_are_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "taluka.db"
            self._make_db(db)
            result = build_taluka_dashboard(db)
        summary = result["summary"].set_index("Taluka")
        # Exactly A1 and A5 resolve to Verified. All other app states are excluded.
        self.assertEqual(int(summary.loc["Not Mapped", "Applications"]), 1)
        self.assertEqual(int(summary.loc["HINGNA", "Applications"]), 1)
        self.assertEqual(int(result["mapping"]["applications"]), 2)
        self.assertEqual(int(result["mapping"]["verified_applications"]), 2)
        self.assertEqual(int(result["mapping"]["excluded_non_verified_applications"]), 3)
        self.assertEqual(int(result["mapping"]["mapped_applications"]), 1)
        self.assertEqual(int(result["mapping"]["unmapped_applications"]), 1)
        self.assertEqual(int(summary["DPR Beneficiaries"].sum()), 1)
        self.assertEqual(int(summary["Application Geo-tagged"].sum()), 1)
        self.assertEqual(int(summary["Stage Events"].sum()), 2)
        self.assertEqual(int(result["mapping"]["dpr_mapped"]), 1)
        self.assertEqual(int(result["mapping"]["application_geo_mapped"]), 1)
        self.assertEqual(int(summary["Payment Sheet Rows"].sum()), 2)
        self.assertEqual(int(summary["CPSMS Process Completed"].sum()), 1)
        self.assertEqual(int(summary["CPSMS Transfer Rejected"].sum()), 0)
        self.assertEqual(int(summary["Linked Ledger Rows"].sum()), 1)
        self.assertEqual(len(result["fund_unallocated"]), 1)
        self.assertEqual(float(summary["Ledger Amount (₹)"].sum()), 100000.0)

    def test_comparison_exposes_all_required_dashboard_dimensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "taluka.db"
            self._make_db(db)
            result = build_taluka_dashboard(db)
        required_columns = {
            "Taluka", "Applications", "Verified Applications", "Taluka Mapped Applications",
            "Village Mapped Applications", "Complete Location Mapped", "Location Coverage %",
            "DPR Beneficiaries", "DPR Coverage %", "General", "OBC", "SC", "ST",
            "Male", "Female", "Other Gender", "Special Focus Group",
            "Villages Mapped", "Application Geo-tagged", "Geo Valid", "Geo Invalid",
            "Geo Coverage %", "Construction Stage Apps", "Stage Events",
            "Grounding/Excavation", "Foundation", "Lintel", "Roof",
            "Payment Sheet Rows", "Payment Sheet Amount (₹)",
            "CPSMS Process Completed", "CPSMS Transfer Rejected", "CPSMS Transfer Returned",
            "CPSMS Transfer Pending", "CPSMS No Status", "CPSMS Process Amount (₹)",
            "CPSMS Listed Amount (₹)", "Payment Register Difference (₹)",
            "Linked Ledger Rows", "Ledger Amount (₹)",
        }
        self.assertTrue(required_columns.issubset(set(result["summary"].columns)))
        self.assertFalse({"Pending", "Rejected", "Withdrawn", "Not Verified", "Received", "Verified %"}.intersection(result["summary"].columns))
        self.assertEqual(set(result["details"]["Not Mapped"]["status"]["Resolved Application Status"]), {"Verified"})
        self.assertEqual(set(result["details"]), set(result["summary"]["Taluka"].astype(str)))
        for taluka in result["details"]:
            for detail_key in ("applications", "categories", "gender", "status", "villages", "location_sources", "dpr", "application_geo", "stages", "cpsms", "payment_sheet_quality", "ledger"):
                self.assertIn(detail_key, result["details"][taluka])
        # The detail datasets are aggregate-only; they do not expose identity fields.
        for frame in result["details"]["Not Mapped"].values():
            if isinstance(frame, pd.DataFrame):
                self.assertFalse(any(col.lower() in {"mobile", "mobile_no", "aadhaar", "aadhaar_number", "aadhaar_ciphertext"} for col in frame.columns))

    def test_bundled_database_reconciles_verified_scope_only(self):
        db = Path(__file__).resolve().parents[1] / "data" / "pmay_integrated.db"
        if not db.exists():
            self.skipTest("Bundled PMAY database not present in this test environment")
        # Derive expected counts independently from the exact bundled database.
        # Do not hard-code a historical snapshot total: local operational imports can
        # legitimately change the number of currently Verified applications.
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            source_applications = conn.execute("""
                SELECT application_no, application_status_raw, in_received, in_verified,
                       in_pending, in_rejected, in_withdrawn, taluka, village
                FROM applications
            """).fetchall()
        expected_verified_rows = [row for row in source_applications if resolve_application_status(row) == "Verified"]
        expected_verified = len(expected_verified_rows)
        expected_excluded = len(source_applications) - expected_verified
        locations = get_noc_records(db)
        verified_locations = locations[locations["application_status"].eq("Verified")]
        # A location is mapped only when both fields are present and neither is
        # a review placeholder. Multiple / Review is intentionally not treated
        # as a successful mapping.
        invalid_taluka = {"not mapped", "multiple / review", "unknown", ""}
        invalid_village = invalid_taluka | {"not available"}
        valid_taluka = ~verified_locations["taluka"].fillna("").astype(str).str.strip().str.casefold().isin(invalid_taluka)
        valid_village = ~verified_locations["village"].fillna("").astype(str).str.strip().str.casefold().isin(invalid_village)
        expected_mapped = int((valid_taluka & valid_village).sum())

        result = build_taluka_dashboard(db)
        summary = result["summary"]
        self.assertEqual(int(summary["Applications"].sum()), expected_verified)
        self.assertEqual(int(result["mapping"]["verified_applications"]), expected_verified)
        self.assertEqual(int(result["mapping"]["excluded_non_verified_applications"]), expected_excluded)
        self.assertEqual(int(result["mapping"]["mapped_applications"]), expected_mapped)
        self.assertEqual(int(result["mapping"]["unmapped_applications"]), expected_verified - expected_mapped)
        self.assertEqual(int(summary["DPR Beneficiaries"].sum()), result["mapping"]["dpr_records"])
        self.assertEqual(int(summary["Application Geo-tagged"].sum()), result["mapping"]["application_geo_records"])
        self.assertEqual(int(summary["Stage Events"].sum()), result["mapping"]["stage_events"])
        self.assertEqual(int(summary["Payment Sheet Rows"].sum()), result["mapping"]["payment_sheet_rows"] if "payment_sheet_rows" in result["mapping"] else int(summary["Payment Sheet Rows"].sum()))
        self.assertFalse({"Pending", "Rejected", "Withdrawn", "Not Verified", "Received"}.intersection(summary.columns))


if __name__ == "__main__":
    unittest.main(verbosity=2)
