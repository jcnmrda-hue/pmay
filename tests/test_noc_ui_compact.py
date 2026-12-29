from pathlib import Path
import unittest


class NOCCompactPanelUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
        start = cls.app_source.index("def _render_noc_application_drilldown(")
        end = cls.app_source.index("\ndef _render_installment_payment_workflow(", start)
        cls.drilldown_source = cls.app_source[start:end]
        noc_start = cls.app_source.index('elif page == "NOC Tracking":')
        excel_start = cls.app_source.index('elif page == "Excel Auto Import":', noc_start)
        cls.noc_source = cls.app_source[noc_start:excel_start]
        mark_start = cls.noc_source.index("    with tab_mark:")
        report_start = cls.noc_source.index("    with tab_reports:", mark_start)
        cls.mark_source = cls.noc_source[mark_start:report_start]

    def test_application_list_has_compact_height(self):
        self.assertIn("height=220", self.drilldown_source)

    def test_report_drilldown_is_view_only(self):
        self.assertIn("Selected application details", self.drilldown_source)
        self.assertIn("use the Mark Individual NOC tab", self.drilldown_source)
        self.assertNotIn("st.expander(", self.drilldown_source)
        self.assertNotIn("st.form(", self.drilldown_source)
        self.assertNotIn("Save This Application", self.drilldown_source)
        self.assertNotIn("update_noc_records(", self.drilldown_source)

    def test_mark_individual_noc_is_a_simple_single_application_entry(self):
        self.assertIn("Search Application Number / Applicant Name", self.mark_source)
        self.assertIn("Select Applicant / Beneficiary", self.mark_source)
        self.assertIn('st.radio(', self.mark_source)
        self.assertIn('"Pending", "Received"', self.mark_source)
        self.assertIn("Save NOC Entry", self.mark_source)
        self.assertIn("update_noc_records(", self.mark_source)
        self.assertNotIn("st.data_editor(", self.mark_source)
        self.assertIn("Additional filters (optional)", self.mark_source)
        self.assertIn("Optional details (reference, Gram Panchayat, remarks)", self.mark_source)

    def test_noc_save_invalidates_caches_and_reruns_after_database_readback(self):
        self.assertIn("saved_records = get_noc_records(DB_PATH)", self.mark_source)
        self.assertIn("cached_fn.clear()", self.mark_source)
        self.assertIn("st.rerun()", self.mark_source)
        self.assertIn("noc_simple_revision", self.mark_source)

    def test_persistent_opened_application_list_panel_is_removed_from_noc_kpis(self):
        self.assertNotIn('_render_noc_application_drilldown(noc_records, st.session_state.get("noc_kpi_click_filter")', self.noc_source)
        self.assertIn('st.session_state.pop("noc_kpi_click_filter", None)', self.noc_source)

    def test_noc_tabs_remove_pdf_abstract_and_keep_three_working_tabs(self):
        self.assertIn("tab_mark, tab_reports, tab_import = st.tabs([", self.noc_source)
        self.assertNotIn("PDF Taluka Rows", self.noc_source)
        self.assertNotIn("with tab_source:", self.noc_source)

    def test_report_drilldown_keeps_open_application_selection(self):
        self.assertIn('tr("Open Application Number"', self.drilldown_source)
        self.assertIn("st.selectbox(", self.drilldown_source)
        self.assertIn("st.dataframe(view[display_cols]", self.drilldown_source)


if __name__ == "__main__":
    unittest.main()
