from pathlib import Path
import unittest
import pandas as pd

from operational_drilldown import append_operational_total_row


class TalukaOperationalUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
        cls.module = (Path(__file__).resolve().parents[1] / "operational_drilldown.py").read_text(encoding="utf-8")

    def test_operational_matrix_is_embedded_in_taluka_geo_and_financial_panels(self):
        self.assertIn('_render_taluka_operational_followup("all", "taluka_ops")', self.source)
        self.assertIn('_render_taluka_operational_followup("geo", "geo_ops")', self.source)
        self.assertIn('_render_taluka_operational_followup("payment", "payment_ops")', self.source)

    def test_click_counts_open_exact_application_lists(self):
        self.assertIn('st.session_state["ops_followup_filter"]', self.source)
        self.assertIn('tr("Open Application Number"', self.source)
        self.assertIn('st.dataframe(view[cols]', self.source)
        self.assertIn('view["application_no"].astype(str).tolist()', self.source)

    def test_operational_queues_keep_geo_and_payment_status_separate(self):
        self.assertIn('application_geo_pending', self.module)
        self.assertIn('Pending {stage}', self.module)
        self.assertIn('queue_status', self.module)
        self.assertIn('payment_process_status', self.module)

    def test_operational_reporting_does_not_expose_mobile_or_aadhaar(self):
        self.assertNotIn('mobile_no', self.module)
        self.assertNotIn('aadhaar', self.module.lower())

    def test_unique_application_and_installment_pair_is_counted_once(self):
        self.assertIn('drop_duplicates(["application_no", "installment_code"]', self.module)
        self.assertIn('drop_duplicates("application_no"', self.module)

    def test_main_mapping_matrix_has_geo_payment_and_noc_click_queues(self):
        for label in ('Geo-tag Pending', 'Payment Pending', 'NOC Pending'):
            self.assertIn(label, self.source)
        for kind in ('geo_pending_overall', 'payment_pending_overall', 'noc_pending'):
            self.assertIn(kind, self.source)

    def test_taluka_operational_pdf_is_available_from_report_panel(self):
        self.assertIn('build_taluka_operational_pdf(DB_PATH)', self.source)
        self.assertIn('Download Taluka Operational PDF Report', self.source)
        self.assertIn('from operational_report_pdf import build_taluka_operational_pdf', self.source)

    def test_verified_and_all_kpi_totals_are_present_and_clickable(self):
        self.assertIn('append_operational_total_row(summary)', self.source)
        self.assertIn('"kind": "verified"', self.source)
        for label in ("Verified", "Taluka Pending", "Village Pending", "DPR Pending",
                      "Location Mapped", "Geo-tag Pending", "Payment Pending", "NOC Pending"):
            self.assertIn(label, self.source)

    def test_total_row_sums_each_independent_kpi(self):
        source = pd.DataFrame([
            {"Taluka": "MOUDA", "Verified Applications": 100, "Taluka Mapping Pending": 5,
             "Village Mapping Pending": 7, "DPR Inclusion Pending": 10, "Location Mapped": 80,
             "Geo-tag Pending": 20, "Payment Pending": 12, "NOC Pending": 40},
            {"Taluka": "HINGNA", "Verified Applications": 200, "Taluka Mapping Pending": 9,
             "Village Mapping Pending": 11, "DPR Inclusion Pending": 15, "Location Mapped": 180,
             "Geo-tag Pending": 30, "Payment Pending": 18, "NOC Pending": 60},
        ])
        result = append_operational_total_row(source)
        total = result.iloc[-1]
        self.assertEqual(total["Taluka"], "TOTAL - ALL VERIFIED APPLICATIONS")
        self.assertEqual(int(total["Verified Applications"]), 300)
        self.assertEqual(int(total["Taluka Mapping Pending"]), 14)
        self.assertEqual(int(total["Location Mapped"]), 260)
        self.assertEqual(int(total["NOC Pending"]), 100)

    def test_app_uses_local_font_fallback_without_remote_google_font_request(self):
        self.assertNotIn("fonts.googleapis.com", self.source)
        self.assertIn("Nirmala UI", self.source)

    def test_safe_read_cache_skips_identity_and_pii_tables(self):
        self.assertIn("_cached_safe_read_df", self.source)
        self.assertIn("_SENSITIVE_READ_TABLES", self.source)
        self.assertIn("_SENSITIVE_READ_FIELDS", self.source)
        self.assertIn("touches_sensitive_table or touches_sensitive_field", self.source)

    def test_main_navigation_is_changed_only_before_widget_or_in_callback(self):
        assignments = [line.strip() for line in self.source.splitlines() if 'st.session_state["main_navigation"] =' in line]
        self.assertEqual(len(assignments), 2)
        self.assertIn('def _set_main_navigation(', self.source)
        self.assertIn('on_click=_set_main_navigation', self.source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
