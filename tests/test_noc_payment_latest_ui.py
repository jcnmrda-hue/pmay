from pathlib import Path
import unittest


class NocPaymentLatestUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parents[1]
        cls.app = (cls.root / "app.py").read_text(encoding="utf-8")
        cls.payment_export = (cls.root / "payment_generation_export.py").read_text(encoding="utf-8")
        cls.payment_workflow = (cls.root / "payment_installment_workflow.py").read_text(encoding="utf-8")

    def test_noc_editor_reads_back_saved_status_invalidates_cache_and_remounts(self):
        noc = self.app.split('elif page == "NOC Tracking":', 1)[1].split(
            'elif page == "Excel Auto Import":', 1
        )[0]
        self.assertIn("update_noc_records(DB_PATH, payload, officer_name)", noc)
        self.assertIn("saved_records = get_noc_records(DB_PATH)", noc)
        self.assertIn("saved_row = saved_records.loc", noc)
        self.assertIn("persisted = (", noc)
        self.assertIn("Save NOC Entry", noc)
        self.assertIn("_cached_noc_records", noc)
        self.assertIn("cached_fn.clear()", noc)
        self.assertIn('st.session_state["noc_simple_revision"] = revision + 1', noc)
        self.assertIn("st.rerun()", noc)
        self.assertNotIn("_render_noc_application_drilldown(noc_records, st.session_state.get(\"noc_kpi_click_filter\")", noc)

    def test_one_click_buttons_verify_and_generate_for_each_installment(self):
        self.assertIn("bulk_verify_installments(DB_PATH, code, bulk_operator)", self.app)
        self.assertIn("build_payment_generation_workbook(", self.app)
        self.assertIn('for col, code, label in zip(bulk_cols, ["I1", "I2", "IF"]', self.app)
        self.assertIn("Verify All Eligible + Create", self.app)
        self.assertIn('"payload": payload', self.app)
        self.assertIn('"bulk_result": bulk_result', self.app)

    def test_final_bulk_export_exposes_explicit_shared_sanction_amount(self):
        self.assertIn("bulk_final_sanction_amount", self.app)
        self.assertIn("final_sanction_amount=final_bulk_amount or None", self.app)
        self.assertIn("Final Excel uses saved individual approved amounts", self.app)
        self.assertIn("final_sanction_amount: float | None = None", self.payment_workflow)

    def test_bulk_verification_only_verifies_the_selected_installments_pending_verification_queue(self):
        start = self.payment_workflow.index("def bulk_verify_installments(")
        end = self.payment_workflow.index("\ndef record_installment_payment(", start)
        source = self.payment_workflow[start:end]
        self.assertIn('selected_records["queue_status"] == "Pending Verification"', source)
        self.assertIn("_cumulative_assistance_usage(conn, app_no)", source)
        self.assertIn("already_reserved", source)
        self.assertIn("sanction_amount_missing", source)

    def test_export_rows_include_centre_and_state_share_values_and_apply_cap(self):
        self.assertIn("centre_amount = round(total_amount * share_fraction, 2)", self.payment_export)
        self.assertIn("state_amount = round(total_amount - centre_amount, 2)", self.payment_export)
        self.assertIn("projected_cumulative_assistance", self.payment_export)
        self.assertIn("assistance_cap", self.payment_export)
        self.assertIn("reserved_rows.append((app_no, total_amount))", self.payment_export)

    def test_active_reservation_prevents_duplicate_app_installment_exports(self):
        self.assertIn("CREATE UNIQUE INDEX IF NOT EXISTS idx_active_payment_reservation", self.payment_workflow)
        self.assertIn("ON payment_generation_reservations(application_no,installment_code)", self.payment_workflow)
        self.assertIn("WHERE status='ACTIVE'", self.payment_workflow)


if __name__ == "__main__":
    unittest.main()
