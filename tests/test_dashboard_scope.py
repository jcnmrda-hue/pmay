from pathlib import Path
import unittest


class DashboardScopeTests(unittest.TestCase):
    def test_overview_dashboard_has_no_noc_metrics_or_shortcut(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        source = app_path.read_text(encoding="utf-8")
        overview = source.split('if page == "Overview Dashboard":', 1)[1].split(
            'elif page == "Taluka-wise Progress":', 1
        )[0]
        self.assertNotIn("noc_dashboard_counts", overview)
        self.assertNotIn("NOC Applications / Beneficiaries", overview)
        self.assertNotIn("NOC Completion", overview)
        self.assertNotIn("Open NOC Tracking", overview)

    def test_noc_tracking_remains_a_dedicated_sidebar_page(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        source = app_path.read_text(encoding="utf-8")
        self.assertIn('"noc": ("NOC Tracking", "ना-हरकत प्रमाणपत्र नोंद")', source)
        self.assertIn('"noc": "NOC Tracking"', source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
