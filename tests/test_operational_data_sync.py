from __future__ import annotations

import unittest
from pathlib import Path

from noc_tracking import get_noc_records
from operational_drilldown import build_taluka_operational_data
from taluka_analytics import build_taluka_dashboard


class OperationalDataSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = Path(__file__).resolve().parents[1] / "data" / "pmay_integrated.db"

    def test_taluka_dashboard_and_operational_matrix_share_same_verified_mapping_resolver(self):
        operational = build_taluka_operational_data(self.db)
        dashboard = build_taluka_dashboard(self.db)
        ops = operational["summary"].set_index("Taluka")
        dsh = dashboard["summary"].set_index("Taluka")
        self.assertEqual(int(ops["Verified Applications"].sum()), int(dsh["Applications"].sum()))
        self.assertEqual(int(ops["Location Mapped"].sum()), int(dsh["Complete Location Mapped"].sum()))
        self.assertEqual(int(dashboard["mapping"]["mapped_applications"]), int(ops["Location Mapped"].sum()))

    def test_geo_payment_and_noc_pending_counts_match_exact_application_lists(self):
        operational = build_taluka_operational_data(self.db)
        apps = operational["applications"]
        summary = operational["summary"]
        self.assertEqual(int(summary["Geo-tag Pending"].sum()), int(apps.loc[apps["geo_tag_pending"], "application_no"].nunique()))
        self.assertEqual(int(summary["Payment Pending"].sum()), int(apps.loc[apps["payment_pending"], "application_no"].nunique()))
        self.assertEqual(int(summary["NOC Pending"].sum()), int(apps.loc[apps["noc_pending"], "application_no"].nunique()))
        self.assertEqual(apps["application_no"].nunique(), len(apps))

    def test_location_conflicts_are_not_counted_as_fully_mapped(self):
        noc = get_noc_records(self.db)
        verified = noc[noc["application_status"].eq("Verified")]
        review = verified[(verified["taluka"].eq("Multiple / Review")) | (verified["village"].eq("Multiple / Review"))]
        operational = build_taluka_operational_data(self.db)
        mapped = int(operational["summary"]["Location Mapped"].sum())
        bad_taluka = {"Not Mapped", "Multiple / Review", "Unknown", ""}
        bad_village = bad_taluka | {"Not Available"}
        valid_taluka = ~verified["taluka"].fillna("").astype(str).str.strip().str.casefold().isin({v.casefold() for v in bad_taluka})
        valid_village = ~verified["village"].fillna("").astype(str).str.strip().str.casefold().isin({v.casefold() for v in bad_village})
        self.assertGreaterEqual(len(review), 1)
        self.assertEqual(mapped, int((valid_taluka & valid_village).sum()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
