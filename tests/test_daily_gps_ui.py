from pathlib import Path
import unittest


class GISDashboardGuidanceTests(unittest.TestCase):
    def test_there_is_no_separate_mapping_multipage_route(self):
        root = Path(__file__).resolve().parents[1]
        self.assertFalse((root / "pages").exists())
        for retired_module in (
            "address_pin_location_mapping.py", "gis_location_mapping.py",
            "gps_point_reference_mapping.py", "location_reference_mapping.py",
            "osm_location_mapping.py",
        ):
            self.assertFalse((root / retired_module).exists(), retired_module)

    def test_gps_and_one_time_dpr_uploaders_are_embedded_in_taluka_progress_panel(self):
        root = Path(__file__).resolve().parents[1]
        app = (root / "app.py").read_text(encoding="utf-8")
        branch_start = app.index('elif page == "Taluka-wise Progress":')
        branch_end = app.index('\nelif page == "Excel Auto Import":', branch_start)
        branch = app[branch_start:branch_end]
        self.assertIn("render_gps_daily_update_page(st, ROOT)", branch)
        self.assertIn("render_dpr_baseline_section(st, ROOT)", branch)
        self.assertLess(branch.index("render_dpr_baseline_section"), branch.index("render_gps_daily_update_page"))
        self.assertLess(branch.index("render_gps_daily_update_page"), branch.index("Taluka-wise Progress — Verified Applications Only"))
        self.assertNotIn("Upload_GPS_Village_Taluka_Reference", app)
        self.assertNotIn("Upload GPS Village Taluka Reference", app)

    def test_old_embedded_boundary_and_address_mapping_tools_are_removed_from_app(self):
        app = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("_render_gis_boundary_panel", app)
        self.assertNotIn("Fetch NIC Village Boundaries & Map GPS", app)
        self.assertNotIn("Address_PIN_Taluka_Village_Mapping", app)
        self.assertNotIn("OpenStreetMap_Taluka_Village_Mapping", app)

    def test_gps_conflict_approval_is_bound_to_each_uploaded_file_hash(self):
        root = Path(__file__).resolve().parents[1]
        module = (root / "gps_daily_taluka_update.py").read_text(encoding="utf-8")
        self.assertIn("preview_token = hashlib.sha256(preview_payload.encode(\"utf-8\")).hexdigest()[:10]", module)
        self.assertIn("batch_token = str(int(history.iloc[0][\"batch_id\"]))", module)
        self.assertIn("approval_key = f\"confirm_gps_location_conflict_override_{upload_token}\"", module)
        self.assertIn("apply_key = f\"apply_daily_gps_taluka_update_{upload_token}\"", module)

    def test_taluka_dashboard_explicitly_excludes_non_verified_statuses(self):
        root = Path(__file__).resolve().parents[1]
        app = (root / "app.py").read_text(encoding="utf-8")
        branch_start = app.index('elif page == "Taluka-wise Progress":')
        branch_end = app.index('\nelif page == "Excel Auto Import":', branch_start)
        branch = app[branch_start:branch_end]
        for status in ("Rejected", "Withdrawn", "Pending", "Not Verified"):
            self.assertIn(status, branch)
        self.assertIn("Verified Applications", branch)
        self.assertNotIn("excluded_non_verified_applications", branch)
        analytics = (root / "taluka_analytics.py").read_text(encoding="utf-8")
        self.assertIn('apps_all["current_status"].eq("Verified")', analytics)
        self.assertNotIn("gps_point_location_reference", analytics)
        self.assertNotIn("gis_location_matches", analytics)
        self.assertNotIn("dpr_location_reference", analytics)


if __name__ == "__main__":
    unittest.main(verbosity=2)
