from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from master_engine import rebuild_master
from pmay_engine import connect, get_current_status, init_db, _refresh_data_issues, import_dataframe
from report_builder import build_report_html
from status_rules import resolve_application_status, status_case_sql
from workflow_status import build_application_workflow
import pandas as pd


class ApplicationStatusResolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pmay_status_resolution_")
        self.root = Path(self.tmp.name)
        self.db = self.root / "pmay_test.db"
        init_db(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_precedence_is_exclusive_and_deterministic(self):
        cases = [
            ({"in_rejected": 1, "in_withdrawn": 1, "in_pending": 1, "in_verified": 1}, "Rejected"),
            ({"in_withdrawn": 1, "in_pending": 1, "in_verified": 1}, "Withdrawn"),
            ({"in_pending": 1, "in_verified": 1}, "Pending"),
            ({"in_verified": 1}, "Verified"),
            ({"in_received": 1, "application_status_raw": "Not- Verified"}, "Not Verified"),
            ({"in_received": 1}, "Received"),
            ({}, "Imported / Status not found"),
        ]
        for row, expected in cases:
            with self.subTest(row=row):
                self.assertEqual(resolve_application_status(row), expected)
                self.assertEqual(get_current_status(row), expected)

    def test_master_rebuild_uses_resolved_status_not_conflict_label(self):
        with connect(self.db) as conn:
            conn.execute(
                """INSERT INTO applications(application_no,in_received,in_verified,in_pending,in_rejected,in_withdrawn,created_at,updated_at)
                   VALUES('TEST-STATUS-001',1,1,1,1,1,'2026-12-14','2026-12-14')"""
            )
            rebuild_master(conn, self.db)
            row = conn.execute(
                "SELECT application_status FROM beneficiary_master WHERE application_no='TEST-STATUS-001'"
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], "Rejected")
            self.assertNotIn("Conflict", row[0])
            source_flags = conn.execute(
                "SELECT in_verified,in_pending,in_rejected,in_withdrawn FROM applications WHERE application_no='TEST-STATUS-001'"
            ).fetchone()
            self.assertEqual(tuple(source_flags), (1, 1, 1, 1), "Source memberships must remain auditable")

    def test_legacy_status_issue_queue_is_closed(self):
        with connect(self.db) as conn:
            conn.execute(
                "INSERT INTO data_issues(application_no,issue_type,description,first_seen,last_seen,resolved) VALUES(?,?,?,?,?,0)",
                ("TEST-STATUS-002", "STATUS_CONFLICT", "Legacy source overlap", "2026-12-14", "2026-12-14"),
            )
            _refresh_data_issues(conn)
            remaining = conn.execute(
                "SELECT COUNT(*) FROM data_issues WHERE issue_type='STATUS_CONFLICT' AND resolved=0"
            ).fetchone()[0]
            self.assertEqual(remaining, 0)


    def test_overlapping_status_imports_resolve_without_open_warning(self):
        verified = pd.DataFrame([{"Application_No": "TEST-STATUS-003", "Applicant_Name": "Test Person"}])
        rejected = pd.DataFrame([{"Application_No": "TEST-STATUS-003", "Applicant_Name": "Test Person"}])
        import_dataframe(self.db, verified, "Application_Verified.xls", "verified")
        import_dataframe(self.db, rejected, "Application_Rejected.xls", "rejected")
        with connect(self.db) as conn:
            row = conn.execute("SELECT * FROM applications WHERE application_no='TEST-STATUS-003'").fetchone()
            self.assertEqual(get_current_status(row), "Rejected")
            self.assertEqual((row["in_verified"], row["in_rejected"]), (1, 1))
            warning_count = conn.execute(
                "SELECT COUNT(*) FROM data_issues WHERE issue_type='STATUS_CONFLICT' AND resolved=0"
            ).fetchone()[0]
            self.assertEqual(warning_count, 0)

    def test_sql_and_python_resolvers_are_consistent(self):
        expression = status_case_sql("x")
        with connect(self.db) as conn:
            row = conn.execute(
                f"SELECT {expression} FROM (SELECT 1 AS in_rejected,1 AS in_withdrawn,1 AS in_pending,1 AS in_verified,1 AS in_received,'Received' AS application_status_raw) x"
            ).fetchone()
        self.assertEqual(row[0], "Rejected")
        self.assertEqual(resolve_application_status({
            "in_rejected":1,"in_withdrawn":1,"in_pending":1,"in_verified":1,"in_received":1,"application_status_raw":"Received"
        }), row[0])

    def test_sql_resolver_handles_text_flags_and_punctuated_not_verified(self):
        expression = status_case_sql("x")
        cases = [
            ({"in_rejected": "true", "application_status_raw": "Verified"}, "Rejected"),
            ({"in_withdrawn": "yes", "application_status_raw": "Verified"}, "Withdrawn"),
            ({"in_pending": "1", "application_status_raw": "Verified"}, "Pending"),
            ({"in_verified": "true", "application_status_raw": "Not- -Verified"}, "Verified"),
            ({"in_received": "yes", "application_status_raw": "Not---Verified"}, "Not Verified"),
        ]
        with connect(self.db) as conn:
            for flags, expected in cases:
                row = {"in_received": 0, "in_verified": 0, "in_pending": 0,
                       "in_rejected": 0, "in_withdrawn": 0,
                       "application_status_raw": ""}
                row.update(flags)
                columns = ",".join(f"? AS {key}" for key in row)
                result = conn.execute(
                    f"SELECT {expression} FROM (SELECT {columns}) x", tuple(row.values())
                ).fetchone()[0]
                self.assertEqual(result, expected)
                self.assertEqual(resolve_application_status(row), expected)

    def test_report_does_not_show_status_conflict_alert(self):
        report = build_report_html(self.db, self.root, "Executive Dashboard", language="English")
        self.assertNotIn("Unresolved status conflicts", report)
        self.assertNotIn("निराकरण न झालेल्या स्थिती विसंगती", report)


    def test_non_executive_reports_keep_four_operational_kpis(self):
        dpr_report = build_report_html(self.db, self.root, "DPR-wise Progress", language="English")
        self.assertIn('class="metrics four"', dpr_report)
        self.assertEqual(dpr_report.count('<div class="metric '), 4)
        self.assertNotIn('class="metric red"', dpr_report)
        self.assertNotIn('class="metric slate"', dpr_report)

    def test_rejected_and_withdrawn_are_in_executive_report_but_excluded_operationally(self):
        with connect(self.db) as conn:
            stamp = "2026-12-23T10:00:00"
            conn.executemany(
                """INSERT INTO applications(application_no,applicant_name,application_status_raw,
                   in_received,in_verified,in_pending,in_rejected,in_withdrawn,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                [
                    ("ACTIVE-001", "Active Beneficiary", "Verified", 1, 1, 0, 0, 0, stamp, stamp),
                    ("REJECTED-001", "Rejected Applicant", "Rejected", 1, 0, 0, 1, 0, stamp, stamp),
                    ("WITHDRAWN-001", "Withdrawn Applicant", "Withdrawn", 1, 0, 0, 0, 1, stamp, stamp),
                ],
            )
            conn.executemany(
                "INSERT INTO beneficiary_dpr(application_no,dpr_no,source_file) VALUES(?,?,?)",
                [(app, "DPR-1", "test") for app in ("ACTIVE-001", "REJECTED-001", "WITHDRAWN-001")],
            )
            conn.executemany(
                """INSERT INTO geo_tags(geo_id,application_no,dpr_no,construction_stage,flag,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?)""",
                [
                    ("G-ACTIVE", "ACTIVE-001", "DPR-1", "Grounding/Excavation", "Approved", stamp, stamp),
                    ("G-REJ", "REJECTED-001", "DPR-1", "Foundation", "Approved", stamp, stamp),
                    ("G-WD", "WITHDRAWN-001", "DPR-1", "Roof", "Approved", stamp, stamp),
                ],
            )
            # Source records remain intact for Citizen Status Lookup.
            retained = conn.execute(
                "SELECT COUNT(*) FROM applications WHERE application_no IN ('REJECTED-001','WITHDRAWN-001')"
            ).fetchone()[0]
            self.assertEqual(retained, 2)
            self.assertEqual(get_current_status(conn.execute("SELECT * FROM applications WHERE application_no='REJECTED-001'").fetchone()), "Rejected")
            self.assertEqual(get_current_status(conn.execute("SELECT * FROM applications WHERE application_no='WITHDRAWN-001'").fetchone()), "Withdrawn")

        executive = build_report_html(self.db, self.root, "Executive Dashboard", language="English")
        dpr_report = build_report_html(self.db, self.root, "DPR-wise Progress", language="English")
        geo_report = build_report_html(self.db, self.root, "Geo-tagging Progress", language="English")
        # Executive Dashboard (and the same HTML used by its Print/Save-as-PDF
        # action) includes aggregate Rejected/Withdrawn counts, but never exposes
        # rejected/withdrawn applicant names or their operational geo events.
        self.assertIn("Rejected applications", executive)
        self.assertIn("Withdrawn applications", executive)
        self.assertIn('class="metric red"', executive)
        self.assertIn('class="metric slate"', executive)
        self.assertEqual(executive.count('<div class="metric '), 6)
        self.assertNotIn("NOC", executive.upper(), "NOC metrics belong only on the dedicated NOC panel")
        self.assertIn("Print / Save as PDF", executive)
        self.assertNotIn("Rejected Applicant", executive)
        self.assertNotIn("Withdrawn Applicant", executive)
        self.assertNotIn("G-REJ", executive)
        self.assertNotIn("G-WD", executive)
        for report in (dpr_report, geo_report):
            self.assertNotIn("Rejected applications", report)
            self.assertNotIn("Withdrawn applications", report)
            self.assertNotIn("Rejected Applicant", report)
            self.assertNotIn("Withdrawn Applicant", report)
        self.assertNotIn("<th>Rejected</th>", dpr_report)
        # Only the verified application contributes to the officer-facing Geo-tag report.
        self.assertIn("Stage event records", geo_report)
        # Operational workflow excludes these citizen statuses by default;
        # the Citizen Status Lookup explicitly requests the selected record.
        operational = build_application_workflow(self.db)
        self.assertNotIn("REJECTED-001", set(operational["application_no"]))
        self.assertNotIn("WITHDRAWN-001", set(operational["application_no"]))
        citizen_rejected = build_application_workflow(self.db, "REJECTED-001", include_rejected_withdrawn=True)
        citizen_withdrawn = build_application_workflow(self.db, "WITHDRAWN-001", include_rejected_withdrawn=True)
        self.assertEqual(citizen_rejected.iloc[0]["citizen_status"], "Rejected")
        self.assertEqual(citizen_withdrawn.iloc[0]["citizen_status"], "Withdrawn")


if __name__ == "__main__":
    unittest.main(verbosity=2)
