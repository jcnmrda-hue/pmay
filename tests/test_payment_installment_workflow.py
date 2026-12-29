from __future__ import annotations

import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from contextlib import closing
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook
from io import BytesIO

from pmay_engine import connect, init_db, import_dataframe
from noc_tracking import init_noc_tracking, get_noc_records
from payment_installment_workflow import (
    init_installment_workflow, sync_completed_payment_sheet_to_noc,
    get_installment_records, build_installment_summary, verify_installment,
    bulk_verify_installments, get_assistance_cap,
    record_installment_payment, build_geotag_taluka_summary,
)
from payment_generation_export import build_payment_generation_workbook, PAYMENT_HEADERS


class PaymentInstallmentWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pmay_installment_")
        self.root = Path(self.tmp.name)
        self.db = self.root / "pmay_integrated.db"
        init_db(self.db)
        import_dataframe(self.db, pd.DataFrame([
            {"Application_No": "APP-PAY-001", "Applicant_Name": "Applicant One", "Taluka": "MOUDA", "Village": "VILLAGE A"},
            {"Application_No": "APP-PAY-002", "Applicant_Name": "Applicant Two", "Taluka": "HINGNA", "Village": "VILLAGE B"},
        ]), "Application_Verified.xlsx", "verified")
        with connect(self.db) as conn:
            conn.execute("UPDATE applications SET taluka='MOUDA', village='VILLAGE A' WHERE application_no='APP-PAY-001'")
            conn.execute("UPDATE applications SET taluka='HINGNA', village='VILLAGE B' WHERE application_no='APP-PAY-002'")
            for app_no, name in [("APP-PAY-001", "Beneficiary One"), ("APP-PAY-002", "Beneficiary Two")]:
                conn.execute("INSERT INTO beneficiaries(application_no,name,created_at,updated_at) VALUES(?,?,?,?)", (app_no, name, "now", "now"))
                conn.execute("INSERT INTO beneficiary_dpr(application_no,dpr_no) VALUES(?,?)", (app_no, "1"))
            conn.execute("""CREATE TABLE IF NOT EXISTS payment_sheet_register(
                register_row_id TEXT PRIMARY KEY,cpsms_beneficiary_code TEXT,application_no TEXT,
                total_amount REAL,identity_review_status TEXT,source_file TEXT)""")
            conn.execute("""INSERT INTO payment_sheet_register(
                register_row_id,cpsms_beneficiary_code,application_no,total_amount,
                quality_status,identity_review_status,source_file,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                ("ROW1", "CODE1", "APP-PAY-001", 60000, "OK", "MATCHED_TO_MASTER",
                 "PAYMENT SHEET-2318(3).xls", "now", "now"))
            conn.execute("""INSERT INTO payment_sheet_register(
                register_row_id,cpsms_beneficiary_code,application_no,total_amount,
                quality_status,identity_review_status,source_file,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                ("ROW2", "CODE2", "APP-PAY-002", 100000, "REVIEW", "IDENTITY_MISMATCH_REVIEW",
                 "PAYMENT SHEET-2318(3).xls", "now", "now"))
            # I1 needs both Grounding and Foundation. I2 needs Lintel. IF needs Roof.
            stages = [
                ("APP-PAY-001", "Grounding/Excavation"),
                ("APP-PAY-001", "Foundation"),
                ("APP-PAY-001", "Lintel"),
                ("APP-PAY-002", "Roof"),
            ]
            for ix, (app_no, stage) in enumerate(stages, start=1):
                conn.execute("""INSERT INTO geo_tags(
                    geo_id,application_no,dpr_no,construction_stage,flag,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?)""", (f"G{ix}", app_no, "1", stage, "Approved", "now", "now"))
        init_noc_tracking(self.db)
        init_installment_workflow(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_payment_sheet_exact_match_marks_noc_and_first_installment_partial(self):
        result = sync_completed_payment_sheet_to_noc(self.db)
        self.assertEqual(result["exact_matched_applications"], 1)
        self.assertEqual(result["noc_marked_received"], 1)
        self.assertEqual(result["first_installment_partial"], 1)
        self.assertEqual(result["first_installment_unpaid"], 0)
        self.assertEqual(result["identity_review_rows"], 1)
        row = get_noc_records(self.db).set_index("application_no").loc["APP-PAY-001"]
        self.assertEqual(row.noc_status, "Received")
        self.assertTrue(pd.isna(row.received_date) or row.received_date == "")
        with closing(sqlite3.connect(self.db)) as conn:
            saved = conn.execute("SELECT paid_amount,payment_status FROM installment_workflow WHERE application_no='APP-PAY-001' AND installment_code='I1'").fetchone()
        self.assertEqual(saved, (60000.0, "PARTIAL"))

    def test_manual_noc_revert_to_pending_is_not_overwritten_by_next_startup_sync(self):
        sync_completed_payment_sheet_to_noc(self.db)
        from noc_tracking import update_noc_records
        update_noc_records(self.db, [{"application_no": "APP-PAY-001", "noc_status": "Pending", "remarks": "Officer review required"}], "OFFICER")
        second_sync = sync_completed_payment_sheet_to_noc(self.db)
        row = get_noc_records(self.db).set_index("application_no").loc["APP-PAY-001"]
        self.assertEqual(row.noc_status, "Pending")
        self.assertEqual(second_sync["exact_matched_applications"], 1)
        self.assertEqual(second_sync["noc_marked_received"], 0)

    def test_verify_then_payment_queue_then_paid(self):
        sync_completed_payment_sheet_to_noc(self.db)
        records = get_installment_records(self.db)
        first = records[(records.application_no == "APP-PAY-001") & (records.installment_code == "I1")].iloc[0]
        self.assertEqual(first.queue_status, "Pending Verification")
        self.assertEqual(first.balance_due, 40000)
        verify_installment(self.db, "APP-PAY-001", "I1", "OFFICER")
        records = get_installment_records(self.db)
        first = records[(records.application_no == "APP-PAY-001") & (records.installment_code == "I1")].iloc[0]
        self.assertEqual(first.queue_status, "Payment to Make")
        self.assertEqual(first.balance_due, 40000)
        paid = record_installment_payment(self.db, "APP-PAY-001", "I1", 40000, "2026-12-22", "UTR-1", "OFFICER")
        self.assertEqual(paid["payment_status"], "PAID")
        records = get_installment_records(self.db)
        first = records[(records.application_no == "APP-PAY-001") & (records.installment_code == "I1")].iloc[0]
        self.assertEqual(first.queue_status, "Payment Completed")

    def test_second_installment_lintel_and_final_roof_are_red_verify_queues(self):
        records = get_installment_records(self.db)
        second = records[(records.application_no == "APP-PAY-001") & (records.installment_code == "I2")].iloc[0]
        final = records[(records.application_no == "APP-PAY-002") & (records.installment_code == "IF")].iloc[0]
        self.assertEqual(second.queue_status, "Pending Verification")
        self.assertEqual(second.expected_amount, 100000)
        self.assertEqual(final.queue_status, "Pending Verification")
        self.assertTrue(pd.isna(final.expected_amount))
        verify_installment(self.db, "APP-PAY-002", "IF", "OFFICER", 50000)
        final2 = get_installment_records(self.db)
        final = final2[(final2.application_no == "APP-PAY-002") & (final2.installment_code == "IF")].iloc[0]
        self.assertEqual(final2[(final2.application_no == "APP-PAY-002") & (final2.installment_code == "IF")].iloc[0].queue_status, "Payment to Make")
        self.assertEqual(final2[(final2.application_no == "APP-PAY-002") & (final2.installment_code == "IF")].iloc[0].balance_due, 50000)

    def test_bulk_verify_all_eligible_records_for_selected_installment(self):
        sync_completed_payment_sheet_to_noc(self.db)
        result = bulk_verify_installments(self.db, "I1", "BULK OFFICER")
        self.assertEqual(result["verified"], 1)
        self.assertEqual(result["ceiling_review"], 0)
        row = get_installment_records(self.db)
        item = row[(row.application_no == "APP-PAY-001") & (row.installment_code == "I1")].iloc[0]
        self.assertEqual(item.queue_status, "Payment to Make")
        self.assertEqual(item.verified_by, "BULK OFFICER")

    def test_final_installment_bulk_amount_creates_final_payment_excel(self):
        sync_completed_payment_sheet_to_noc(self.db)
        with connect(self.db) as conn:
            conn.execute(
                "INSERT INTO geo_tags(geo_id,application_no,dpr_no,construction_stage,flag,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                ("G-ROOF-FINAL", "APP-PAY-001", "1", "Roof", "Approved", "now", "now"),
            )
            conn.execute("""CREATE TABLE IF NOT EXISTS beneficiary_bank_details(
                application_no TEXT PRIMARY KEY,bank_name TEXT,beneficiary_name_bank TEXT,
                account_number TEXT,ifsc_code TEXT)""")
            conn.execute("INSERT OR REPLACE INTO beneficiary_bank_details VALUES(?,?,?,?,?)",
                         ("APP-PAY-001", "Sample Bank", "Beneficiary One", "1234567890", "BANK0001234"))

        before = get_installment_records(self.db)
        final_before = before[(before.application_no == "APP-PAY-001") & (before.installment_code == "IF")].iloc[0]
        self.assertEqual(final_before.queue_status, "Pending Verification")
        self.assertTrue(pd.isna(final_before.expected_amount))

        result = bulk_verify_installments(
            self.db, "IF", "BULK OFFICER", final_sanction_amount=50000
        )
        self.assertGreaterEqual(result["verified"], 1)
        self.assertEqual(result["sanction_amount_missing"], 0)

        after = get_installment_records(self.db)
        final_after = after[(after.application_no == "APP-PAY-001") & (after.installment_code == "IF")].iloc[0]
        self.assertEqual(final_after.queue_status, "Payment to Make")
        self.assertEqual(final_after.expected_amount, 50000.0)

        template = self.root / "Final Payment Template.xlsx"
        template_wb = Workbook()
        template_wb.active.append(PAYMENT_HEADERS)
        template_wb.save(template)
        payload, stats = build_payment_generation_workbook(self.db, template, "IF")
        self.assertEqual(stats["exported_rows"], 1)
        self.assertEqual(stats["installment_code"], "IF")
        final_wb = load_workbook(BytesIO(payload), data_only=True)
        payment_ws = final_wb["Payment Generation"]
        self.assertEqual(payment_ws.cell(2, 2).value, "CODE1")
        self.assertEqual(float(payment_ws.cell(2, 21).value), 50000.0)

    def test_cumulative_assistance_ceiling_blocks_installment_over_limit(self):
        sync_completed_payment_sheet_to_noc(self.db)
        with connect(self.db) as conn:
            conn.execute("UPDATE fund_settings SET setting_value='150000' WHERE setting_key='assistance_per_beneficiary'")
        verify_installment(self.db, "APP-PAY-001", "I1", "OFFICER")
        records = get_installment_records(self.db)
        second = records[(records.application_no == "APP-PAY-001") & (records.installment_code == "I2")].iloc[0]
        self.assertEqual(second.queue_status, "Assistance Ceiling Review")
        self.assertEqual(get_assistance_cap(self.db), 150000.0)
        with self.assertRaisesRegex(ValueError, "[Cc]umulative assistance would exceed"):
            verify_installment(self.db, "APP-PAY-001", "I2", "OFFICER")

    def test_default_250000_ceiling_blocks_third_100000_installment(self):
        records = get_installment_records(self.db)
        verify_installment(self.db, "APP-PAY-001", "I2", "OFFICER")
        # I1 still eligible; I1 + I2 commitments reach ₹2 lakh.
        verify_installment(self.db, "APP-PAY-001", "I1", "OFFICER")
        # Add an approved final-stage event to the same beneficiary.
        with connect(self.db) as conn:
            conn.execute("INSERT INTO geo_tags(geo_id,application_no,dpr_no,construction_stage,flag,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                         ("G-ROOF-1", "APP-PAY-001", "1", "Roof", "Approved", "now", "now"))
        final_records = get_installment_records(self.db)
        final = final_records[(final_records.application_no == "APP-PAY-001") & (final_records.installment_code == "IF")].iloc[0]
        self.assertEqual(final.queue_status, "Pending Verification")  # individual sanction amount is not yet entered
        with self.assertRaisesRegex(ValueError, "[Cc]umulative assistance would exceed"):
            verify_installment(self.db, "APP-PAY-001", "IF", "OFFICER", 100000)

    def test_payment_export_reservation_blocks_duplicate_workbook_rows(self):
        sync_completed_payment_sheet_to_noc(self.db)
        verify_installment(self.db, "APP-PAY-001", "I1", "OFFICER")
        with connect(self.db) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS beneficiary_bank_details(
                application_no TEXT PRIMARY KEY,bank_name TEXT,beneficiary_name_bank TEXT,
                account_number TEXT,ifsc_code TEXT)""")
            conn.execute("INSERT OR REPLACE INTO beneficiary_bank_details VALUES(?,?,?,?,?)",
                         ("APP-PAY-001", "Sample Bank", "Beneficiary One", "1234567890", "BANK0001234"))
        template = self.root / "Reservation Template.xlsx"
        wb_template = Workbook(); ws_template = wb_template.active; ws_template.append(PAYMENT_HEADERS); wb_template.save(template)
        payload, stats = build_payment_generation_workbook(self.db, template, "I1")
        self.assertEqual(stats["exported_rows"], 1)
        queue = get_installment_records(self.db)
        row = queue[(queue.application_no == "APP-PAY-001") & (queue.installment_code == "I1")].iloc[0]
        self.assertEqual(row.queue_status, "Payment File Prepared")
        payload2, stats2 = build_payment_generation_workbook(self.db, template, "I1")
        self.assertEqual(stats2["exported_rows"], 0)
        self.assertEqual(stats2["review_rows"], 1)

    def test_cpsms_code_linked_to_another_application_globally_blocks_payment_export(self):
        sync_completed_payment_sheet_to_noc(self.db)
        verify_installment(self.db, "APP-PAY-001", "I1", "OFFICER")
        with connect(self.db) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS beneficiary_bank_details(
                application_no TEXT PRIMARY KEY,bank_name TEXT,beneficiary_name_bank TEXT,
                account_number TEXT,ifsc_code TEXT)""")
            conn.execute("INSERT OR REPLACE INTO beneficiary_bank_details VALUES(?,?,?,?,?)",
                         ("APP-PAY-001", "Sample Bank", "Beneficiary One", "1234567890", "BANK0001234"))
            # Reuse the exact same CPSMS code for a second Application Number in a
            # different source register. It must be blocked even if only APP-PAY-001
            # is in the current installment's payment queue.
            conn.execute("""INSERT INTO cpsms_payment_records(
                payment_record_id,cpsms_beneficiary_code,application_no,status_group,total_amount,
                identity_match_status,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?)""",
                ("DUP-CODE-ROW", "CODE1", "APP-PAY-002", "NO_STATUS", 0,
                 "LINKED_EXACT_NAME_FATHER_CATEGORY", "now", "now"))
        conflicted = get_installment_records(self.db)
        held = conflicted[(conflicted.application_no == "APP-PAY-001") & (conflicted.installment_code == "I1")].iloc[0]
        self.assertEqual(held.queue_status, "Mapping / Identity Review")
        self.assertIn("multiple Application Numbers", held.identity_review_reason)
        template = self.root / "Global Duplicate Template.xlsx"
        wb_template = Workbook(); ws_template = wb_template.active; ws_template.append(PAYMENT_HEADERS); wb_template.save(template)
        payload, stats = build_payment_generation_workbook(self.db, template, "I1")
        self.assertEqual(stats["exported_rows"], 0)
        self.assertEqual(stats["review_rows"], 1)
        self.assertGreaterEqual(stats["global_cpsms_code_conflicts"], 1)
        wb = load_workbook(BytesIO(payload), data_only=True)
        review = wb["Preflight Review"]
        self.assertIn("multiple Application Numbers", str(review.cell(2, 7).value))

    def test_record_payment_rechecks_assistance_ceiling_inside_write_transaction(self):
        sync_completed_payment_sheet_to_noc(self.db)
        verify_installment(self.db, "APP-PAY-001", "I1", "OFFICER")
        # The list is read when the ceiling is ₹2.5 lakh, then the configured
        # value changes before the account-posting transaction begins. The
        # transactional recheck must still stop the payment.
        with patch("payment_installment_workflow.get_assistance_cap", side_effect=[250000.0, 50000.0]):
            with self.assertRaisesRegex(ValueError, "already above the configured"):
                record_installment_payment(self.db, "APP-PAY-001", "I1", 10000, "2026-12-23", "UTR-CAP-1", "OFFICER")

    def test_repeated_payment_reference_cannot_double_count_partial_payment(self):
        sync_completed_payment_sheet_to_noc(self.db)
        verify_installment(self.db, "APP-PAY-001", "I1", "OFFICER")
        record_installment_payment(self.db, "APP-PAY-001", "I1", 10000, "2026-12-23", "UTR-DUP", "OFFICER")
        with self.assertRaisesRegex(ValueError, "already been recorded"):
            record_installment_payment(self.db, "APP-PAY-001", "I1", 10000, "2026-12-23", "UTR-DUP", "OFFICER")

    def test_taluka_geotag_summary_has_stage_columns_and_pending(self):
        people = get_noc_records(self.db)
        with closing(sqlite3.connect(self.db)) as conn:
            geo = pd.read_sql_query("SELECT * FROM geo_tags", conn)
        summary = build_geotag_taluka_summary(geo, people)
        mouda = summary[summary.Taluka.eq("MOUDA")].iloc[0]
        self.assertEqual(mouda["Grounding Completed"], 1)
        self.assertEqual(mouda["Foundation Completed"], 1)
        self.assertEqual(mouda["Lintel Completed"], 1)
        self.assertEqual(mouda["Pending Roof"], 1)

    def test_unmapped_beneficiary_is_held_for_mapping_review_not_payment(self):
        sync_completed_payment_sheet_to_noc(self.db)
        with connect(self.db) as conn:
            conn.execute("UPDATE applications SET taluka='Not Mapped', village='Not Mapped' WHERE application_no='APP-PAY-001'")
            conn.execute("UPDATE beneficiary_master SET taluka='Not Mapped', village='Not Mapped' WHERE application_no='APP-PAY-001'")
        records = get_installment_records(self.db)
        row = records[(records.application_no == "APP-PAY-001") & (records.installment_code == "I1")].iloc[0]
        self.assertEqual(row.mapping_status, "Mapping / Identity Review")
        self.assertEqual(row.queue_status, "Mapping / Identity Review")
        with self.assertRaisesRegex(ValueError, "mapping is missing or conflicting"):
            verify_installment(self.db, "APP-PAY-001", "I1", "OFFICER")

    def test_packaged_payment_generation_template_matches_approved_layout_and_has_no_sample_identity(self):
        project_root = Path(__file__).resolve().parents[1]
        template_path = project_root / "data" / "reference" / "payment_generation_template.xlsx"
        self.assertTrue(template_path.exists(), "Payment generation template must be included in the project.")
        wb = load_workbook(template_path, data_only=True)
        ws = wb.active
        headers = [ws.cell(1, col).value for col in range(1, len(PAYMENT_HEADERS) + 1)]
        self.assertEqual(headers, PAYMENT_HEADERS)
        self.assertTrue(all(ws.cell(2, col).value is None for col in range(1, len(PAYMENT_HEADERS) + 1)))
        wb.close()

    def test_payment_generation_excel_uses_only_payment_to_make_queue_and_uploaded_template(self):
        sync_completed_payment_sheet_to_noc(self.db)
        verify_installment(self.db, "APP-PAY-001", "I1", "OFFICER")
        with connect(self.db) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS beneficiary_bank_details(
                application_no TEXT PRIMARY KEY,bank_name TEXT,beneficiary_name_bank TEXT,
                account_number TEXT,ifsc_code TEXT)""")
            conn.execute("INSERT OR REPLACE INTO beneficiary_bank_details VALUES(?,?,?,?,?)",
                         ("APP-PAY-001", "Sample Bank", "Beneficiary One", "1234567890", "BANK0001234"))
        template = self.root / "Payment Template.xlsx"
        wb_template = Workbook()
        ws_template = wb_template.active
        ws_template.title = "Payment Generation"
        ws_template.append(PAYMENT_HEADERS)
        ws_template.append(["sample row to be cleared"] + [None] * (len(PAYMENT_HEADERS) - 1))
        wb_template.save(template)

        payload, stats = build_payment_generation_workbook(
            self.db, template, "I1", centre_share_percent=60.0, include_aadhaar=False
        )
        self.assertEqual(stats["eligible_payment_to_make"], 1)
        self.assertEqual(stats["exported_rows"], 1)
        self.assertEqual(stats["missing_bank_details_rows"], 0)
        wb = load_workbook(BytesIO(payload), data_only=True)
        ws = wb["Payment Generation"]
        self.assertEqual(ws.cell(2, 2).value, "CODE1")
        self.assertEqual(ws.cell(2, 10).value, None)  # Aadhaar hidden unless officer explicitly unlocks it.
        self.assertEqual(float(ws.cell(2, 19).value), 24000.0)
        self.assertEqual(float(ws.cell(2, 20).value), 16000.0)
        self.assertEqual(float(ws.cell(2, 21).value), 40000.0)
        self.assertIn("Preflight Review", wb.sheetnames)
        self.assertEqual(wb["Preflight Review"].max_row, 1)
        self.assertEqual(ws.cell(2, 9).value, "Sample Bank")
        self.assertEqual(ws.cell(2, 11).value, "1234567890")

    def test_unmapped_record_is_written_to_payment_preflight_review_not_generation_rows(self):
        sync_completed_payment_sheet_to_noc(self.db)
        with connect(self.db) as conn:
            conn.execute("UPDATE applications SET taluka='Not Mapped', village='Not Mapped' WHERE application_no='APP-PAY-001'")
            conn.execute("UPDATE beneficiary_master SET taluka='Not Mapped', village='Not Mapped' WHERE application_no='APP-PAY-001'")
        template = self.root / "Payment Template Unmapped.xlsx"
        wb_template = Workbook()
        ws_template = wb_template.active
        ws_template.append(PAYMENT_HEADERS)
        wb_template.save(template)
        payload, stats = build_payment_generation_workbook(self.db, template, "I1")
        self.assertEqual(stats["exported_rows"], 0)
        self.assertEqual(stats["mapping_review_rows"], 1)
        wb = load_workbook(BytesIO(payload), data_only=True)
        self.assertEqual(wb["Payment Generation"].max_row, 1)
        self.assertIn("mapping is missing or conflicting", str(wb["Preflight Review"].cell(2, 7).value))


if __name__ == "__main__":
    unittest.main()
