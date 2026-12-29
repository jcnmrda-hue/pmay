from __future__ import annotations

import io
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import pandas as pd

from taluka_village_beneficiary_register import (
    build_register_dashboard,
    build_register_excel_report,
    ensure_register_schema,
    get_stored_register_rows,
    import_register_files,
    parse_taluka_village_workbook,
)


class TalukaVillageBeneficiaryRegisterTests(unittest.TestCase):
    def _make_pmay_db(self, path: Path) -> None:
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript("""
                CREATE TABLE applications (
                    application_no TEXT PRIMARY KEY,
                    application_status_raw TEXT,
                    in_received INTEGER DEFAULT 0,
                    in_verified INTEGER DEFAULT 0,
                    in_pending INTEGER DEFAULT 0,
                    in_rejected INTEGER DEFAULT 0,
                    in_withdrawn INTEGER DEFAULT 0
                );
                INSERT INTO applications(application_no,application_status_raw,in_verified) VALUES
                    ('A1','Verified',1),
                    ('A2','Rejected',0),
                    ('A3','Withdrawn',0),
                    ('A4','Pending',0),
                    ('A5','Not Verified',0),
                    ('A6','Verified',1),
                    ('A7','Verified',1);
            """)

    @staticmethod
    def _xlsx(sheets: dict[str, list[dict[str, str]]]) -> bytes:
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            for name, rows in sheets.items():
                pd.DataFrame(rows).to_excel(writer, sheet_name=name, index=False)
        return output.getvalue()

    def test_prefers_consolidated_sheet_and_avoids_village_tab_double_count(self):
        payload = self._xlsx({
            "Sheet1": [{"Application No": "A1", "Taluka": "Hingna", "Village Name": "Wagdara"}],
            "Wagdara": [{"Application No": "A1", "Taluka": "Hingna", "Village Name": "Wagdara"}],
        })
        rows, meta = parse_taluka_village_workbook(payload, "TalukaRegister.xlsx")
        self.assertEqual(len(rows), 1)
        self.assertEqual(meta["selected_sheets"], ["Sheet1"])
        self.assertEqual(rows[0]["application_no"], "A1")

    def test_all_village_tabs_are_read_when_no_consolidated_sheet_exists(self):
        payload = self._xlsx({
            "Wagdara": [{"Application No": "A1", "Taluka": "Hingna", "Village Name": "Wagdara"}],
            "Khapa": [{"Application No": "A2", "Taluka": "Kamptee", "Village Name": "Khapa"}],
        })
        rows, meta = parse_taluka_village_workbook(payload, "VillageTabs.xlsx")
        self.assertEqual({row["application_no"] for row in rows}, {"A1", "A2"})
        self.assertEqual(len(meta["selected_sheets"]), 2)

    def test_incremental_import_is_idempotent_and_counts_application_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            pmay_db = Path(tmp) / "pmay.db"
            register_db = Path(tmp) / "register.db"
            self._make_pmay_db(pmay_db)
            workbook1 = self._xlsx({"Sheet1": [
                {"Application No": "A1", "Taluka": "HINGANA", "Village Name": "Wagdara", "Gram Panchayat": "Wagdara"},
                {"Application No": "A2", "Taluka": "HINGNA", "Village Name": "Khairi", "Gram Panchayat": "Khairi"},
            ]})
            workbook2 = self._xlsx({"Sheet1": [
                {"Application No": "A1", "Taluka": "HINGNA", "Village Name": "Wagdara", "Gram Panchayat": "Wagdara"},
                {"Application No": "A6", "Taluka": "HINGNA", "Village Name": "Amgaon", "Gram Panchayat": "Amgaon"},
            ]})

            first = import_register_files(register_db, [("HINGNA.xlsx", workbook1), ("HINGNA_Updated.xlsx", workbook2)])
            self.assertEqual(first["inserted_files"], 2)
            self.assertEqual(first["inserted_rows"], 4)

            second = import_register_files(register_db, [("HINGNA.xlsx", workbook1), ("HINGNA_Updated.xlsx", workbook2)])
            self.assertEqual(second["inserted_files"], 0)
            self.assertEqual(len(second["skipped_files"]), 2)

            dashboard = build_register_dashboard(pmay_db, register_db)
            self.assertEqual(dashboard["metrics"]["unique_application_numbers"], 3)
            # A2 is Rejected; A1 and A6 are Verified and appear once each.
            self.assertEqual(dashboard["metrics"]["ready_for_taluka_village_report"], 2)
            self.assertEqual(int(dashboard["taluka"]["Verified Beneficiaries"].sum()), 2)
            self.assertEqual(int(dashboard["village"]["Verified Beneficiaries"].sum()), 2)

    def test_conflicting_taluka_village_pairs_are_reviewed_not_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            pmay_db = Path(tmp) / "pmay.db"
            register_db = Path(tmp) / "register.db"
            self._make_pmay_db(pmay_db)
            one = self._xlsx({"Sheet1": [{"Application No": "A1", "Taluka": "Hingna", "Village Name": "Wagdara"}]})
            two = self._xlsx({"Sheet1": [{"Application No": "A1", "Taluka": "Kamptee", "Village Name": "Khapa"}]})
            import_register_files(register_db, [("one.xlsx", one), ("two.xlsx", two)])
            dashboard = build_register_dashboard(pmay_db, register_db)
            self.assertEqual(dashboard["metrics"]["source_location_conflicts"], 1)
            self.assertEqual(dashboard["metrics"]["ready_for_taluka_village_report"], 0)
            self.assertEqual(dashboard["review"].iloc[0]["Mapping Result"], "SOURCE_LOCATION_CONFLICT")

    def test_only_currently_verified_applications_are_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            pmay_db = Path(tmp) / "pmay.db"
            register_db = Path(tmp) / "register.db"
            self._make_pmay_db(pmay_db)
            rows = [
                {"Application No": f"A{i}", "Taluka": "Hingna", "Village Name": f"Village {i}"}
                for i in range(1, 6)
            ]
            payload = self._xlsx({"Sheet1": rows})
            import_register_files(register_db, [("all.xlsx", payload)])
            dashboard = build_register_dashboard(pmay_db, register_db)
            self.assertEqual(dashboard["metrics"]["unique_application_numbers"], 5)
            self.assertEqual(dashboard["metrics"]["ready_for_taluka_village_report"], 1)
            self.assertEqual(set(dashboard["taluka"]["Verified Beneficiaries"].tolist()), {1})
            self.assertEqual(len(dashboard["review"]), 2)
            self.assertEqual(set(dashboard["review"]["Application Number"]), {"A4", "A5"})
            self.assertEqual(dashboard["metrics"].get("excluded_rejected_applications"), 1)
            self.assertEqual(dashboard["metrics"].get("excluded_withdrawn_applications"), 1)

    def test_gram_panchayat_conflict_does_not_inflate_village_beneficiary_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            pmay_db = Path(tmp) / "pmay.db"
            register_db = Path(tmp) / "register.db"
            self._make_pmay_db(pmay_db)
            one = self._xlsx({"Sheet1": [{"Application No": "A1", "Taluka": "Hingna", "Village Name": "Wagdara", "Gram Panchayat": "Wagdara GP"}]})
            two = self._xlsx({"Sheet1": [{"Application No": "A1", "Taluka": "Hingna", "Village Name": "Wagdara", "Gram Panchayat": "Another GP"}]})
            import_register_files(register_db, [("one.xlsx", one), ("two.xlsx", two)])
            dashboard = build_register_dashboard(pmay_db, register_db)
            self.assertEqual(dashboard["metrics"]["ready_for_taluka_village_report"], 1)
            self.assertEqual(int(dashboard["village"]["Verified Beneficiaries"].sum()), 1)
            self.assertEqual(dashboard["village"].iloc[0]["Gram Panchayat"], "Multiple / Review")
            self.assertEqual(dashboard["village"].iloc[0]["GP Review"], "Yes")

    def test_duplicate_flagged_application_is_not_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            pmay_db = Path(tmp) / "pmay.db"
            register_db = Path(tmp) / "register.db"
            self._make_pmay_db(pmay_db)
            payload = self._xlsx({"Sheet1": [
                {"Application No": "A1", "Taluka": "Hingna", "Village Name": "Wagdara", "Is Duplicate": "Yes"},
                {"Application No": "A6", "Taluka": "Hingna", "Village Name": "Khairi", "Is Duplicate": "No"},
            ]})
            import_register_files(register_db, [("dups.xlsx", payload)])
            dashboard = build_register_dashboard(pmay_db, register_db)
            self.assertEqual(dashboard["metrics"]["ready_for_taluka_village_report"], 1)
            self.assertEqual(dashboard["metrics"]["duplicate_flagged_applications"], 1)

    def test_register_uploader_and_reports_are_embedded_in_taluka_progress_page(self):
        app_text = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
        branch_start = app_text.index('elif page == "Taluka-wise Progress":')
        branch_end = app_text.index('elif page == "Excel Auto Import":', branch_start)
        branch = app_text[branch_start:branch_end]
        self.assertIn("render_taluka_village_beneficiary_upload(st, ROOT)", branch)
        self.assertIn("render_taluka_village_beneficiary_reports(st, ROOT)", branch)
        self.assertLess(branch.index("render_taluka_village_beneficiary_upload(st, ROOT)"), branch.index("Taluka-wise Progress — Verified Applications Only"))
        self.assertLess(branch.index("Taluka comparison overview"), branch.index("render_taluka_village_beneficiary_reports(st, ROOT)"))
        self.assertNotIn('st.expander(tr("3. Add Taluka-wise', branch)

    def test_removed_payment_register_note_is_not_emitted_in_officer_pdf(self):
        source = (Path(__file__).resolve().parents[1] / "report_builder.py").read_text(encoding="utf-8")
        self.assertNotIn("Payment Sheet register (not bank-credit proof)", source)
        self.assertNotIn("No usable payment date or UTR was supplied; this register is excluded from expenditure", source)

    def test_combined_report_excel_has_taluka_village_and_review_sheets(self):
        with tempfile.TemporaryDirectory() as tmp:
            pmay_db = Path(tmp) / "pmay.db"
            register_db = Path(tmp) / "register.db"
            self._make_pmay_db(pmay_db)
            payload = self._xlsx({"Sheet1": [{"Application No": "A1", "Taluka": "Hingna", "Village Name": "Wagdara"}]})
            import_register_files(register_db, [("one.xlsx", payload)])
            data = build_register_dashboard(pmay_db, register_db)
            report_bytes = build_register_excel_report(data)
            workbook = pd.ExcelFile(io.BytesIO(report_bytes))
            self.assertEqual(workbook.sheet_names, ["Taluka-wise", "Village-wise", "Review", "Upload History"])

    def test_register_database_stores_no_personal_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            register_db = Path(tmp) / "register.db"
            ensure_register_schema(register_db)
            with closing(sqlite3.connect(register_db)) as conn:
                columns = {row[1].casefold() for row in conn.execute("PRAGMA table_info(taluka_village_register_rows)")}
            self.assertTrue({"application_no", "taluka", "village", "gram_panchayat"}.issubset(columns))
            self.assertFalse(columns.intersection({"name", "mobile", "mobile_no", "aadhaar", "address", "father_name", "bank_account"}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
