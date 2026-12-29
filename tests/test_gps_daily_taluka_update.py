from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import pandas as pd

from gps_daily_taluka_update import (
    apply_daily_gps_update,
    build_daily_update_candidates,
    load_gps_village_excel,
)


class GPSDailyTalukaUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = Path(__file__).resolve().parents[1]
        cls.master = cls.project / "data" / "reference" / "nmrda_691_village_master.csv"

    def _make_db(self, path: Path):
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript("""
                CREATE TABLE applications(
                    application_no TEXT PRIMARY KEY, taluka TEXT, village TEXT,
                    updated_at TEXT, applicant_name TEXT, application_status_raw TEXT
                );
                CREATE TABLE application_geo_tags(
                    application_no TEXT PRIMARY KEY, latitude TEXT, longitude TEXT, updated_at TEXT
                );
                CREATE TABLE beneficiaries(
                    application_no TEXT PRIMARY KEY, latitude TEXT, longitude TEXT, updated_at TEXT
                );
                CREATE TABLE beneficiary_dpr(application_no TEXT, dpr_no TEXT);
                CREATE TABLE beneficiary_master(
                    master_id TEXT PRIMARY KEY, application_no TEXT, taluka TEXT, village TEXT, updated_at TEXT
                );
                CREATE TABLE geo_tags(
                    application_no TEXT, latitude1 TEXT, longitude1 TEXT,
                    geotagged_date TEXT, action_date TEXT
                );
                INSERT INTO applications VALUES
                    ('APP-UPDATE','OLD-TALUKA','Old Village','2026-01-01','Test Person','Verified'),
                    ('APP-SAME','HINGNA','Pawangaon','2026-01-01','Test Person 2','Verified'),
                    ('APP-SAFE','', '', '2026-01-01','Test Person 5','Verified'),
                    ('APP-OUTSIDE','', '', '2026-01-01','Test Person 3','Pending'),
                    ('APP-NOMATCH','', '', '2026-01-01','Test Person 4','Rejected'),
                    ('APP-STAGE-ONLY','', '', '2026-01-01','Test Person 6','Verified');
                INSERT INTO beneficiary_master VALUES
                    ('APP:APP-UPDATE','APP-UPDATE','OLD-TALUKA','Old Village','2026-01-01'),
                    ('APP:APP-SAFE','APP-SAFE','','','2026-01-01');
                INSERT INTO application_geo_tags VALUES
                    ('APP-UPDATE','21.1719158','79.1768977','2026-12-15'),
                    ('APP-SAME','21.1719158','79.1768977','2026-12-15'),
                    ('APP-SAFE','21.1719158','79.1768977','2026-12-15'),
                    ('APP-OUTSIDE','21.1636177','79.5696507','2026-12-15'),
                    ('APP-NOMATCH','21.0000000','79.0000000','2026-12-15'),
                    ('APP-STAGE-ONLY','', '', '2026-12-15');
                INSERT INTO geo_tags VALUES ('APP-STAGE-ONLY','21.1719158','79.1768977','2026-12-15','2026-12-15');
            """)
            conn.commit()

    def _upload(self, records):
        frame = pd.DataFrame(records)
        with tempfile.SpooledTemporaryFile() as buffer:
            frame.to_excel(buffer, index=False, sheet_name="Mapped Points")
            buffer.seek(0)
            return load_gps_village_excel(buffer.read(), "daily_gps.xlsx")

    def test_excel_upload_reads_mapped_points_and_validates_rows(self):
        points, meta = self._upload([{
            "Latitude": 21.1719158, "Longitude": 79.1768977, "Village": "Pawangaon",
            "Taluka": "Kamthi", "District": "Nagpur",
        }, {
            "Latitude": 0, "Longitude": 0, "Village": "Not found",
            "Taluka": "Not found", "District": "Not found",
        }])
        self.assertEqual(meta["sheet_name"], "Mapped Points")
        self.assertEqual(meta["source_rows"], 2)
        self.assertEqual(meta["valid_source_points"], 1)

    def test_safe_update_only_updates_non_conflicting_verified_applications(self):
        points, meta = self._upload([{
            "Latitude": 21.1719158, "Longitude": 79.1768977, "Village": "Pawangaon",
            "Taluka": "Kamthi", "District": "Nagpur",
        }, {
            "Latitude": 21.1636177, "Longitude": 79.5696507, "Village": "Gopiwada",
            "Taluka": "Bhandara", "District": "Bhandara",
        }])
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "pmay.db"
            self._make_db(db)
            candidates, metrics = build_daily_update_candidates(db, points, self.master)
            status = candidates.set_index("application_no")["mapping_status"].to_dict()
            self.assertEqual(status["APP-UPDATE"], "LOCATION_CONFLICT_REQUIRES_APPROVAL")
            self.assertEqual(status["APP-SAME"], "LOCATION_CONFLICT_REQUIRES_APPROVAL")
            self.assertEqual(status["APP-SAFE"], "READY_TO_UPDATE")
            self.assertNotIn("APP-OUTSIDE", status)  # Pending is excluded from GPS mapping.
            self.assertNotIn("APP-NOMATCH", status)  # Rejected is excluded from GPS mapping.
            self.assertEqual(metrics["location_conflicts"], 2)
            self.assertEqual(metrics["will_update"], 1)
            applied = apply_daily_gps_update(db, candidates, {**meta, **metrics})
            self.assertEqual(applied["updated_rows"], 1)
            self.assertEqual(applied["conflict_rows"], 2)
            self.assertEqual(applied["overridden_rows"], 0)
            with closing(sqlite3.connect(db)) as conn:
                row = conn.execute(
                    "SELECT taluka,village,applicant_name,application_status_raw FROM applications WHERE application_no='APP-SAFE'"
                ).fetchone()
                self.assertEqual(row, ("Kamthi", "Pawangaon", "Test Person 5", "Verified"))
                master_row = conn.execute("SELECT taluka,village FROM beneficiary_master WHERE master_id='APP:APP-SAFE'").fetchone()
                self.assertEqual(master_row, ("Kamthi", "Pawangaon"))
                preserved = conn.execute("SELECT taluka,village FROM applications WHERE application_no='APP-UPDATE'").fetchone()
                self.assertEqual(preserved, ("OLD-TALUKA", "Old Village"))
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM gps_taluka_update_audit").fetchone()[0], 1)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM gps_taluka_update_batches").fetchone()[0], 1)

    def test_conflicting_locations_require_explicit_override_and_audit_both_registers(self):
        points, meta = self._upload([{
            "Latitude": 21.1719158, "Longitude": 79.1768977, "Village": "Pawangaon",
            "Taluka": "Kamthi", "District": "Nagpur",
        }])
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "pmay.db"
            self._make_db(db)
            candidates, metrics = build_daily_update_candidates(db, points, self.master)
            result = apply_daily_gps_update(db, candidates, {**meta, **metrics}, allow_existing_location_overwrite=True)
            self.assertEqual(result["updated_rows"], 3)
            self.assertEqual(result["overridden_rows"], 2)
            with closing(sqlite3.connect(db)) as conn:
                app = conn.execute("SELECT taluka,village FROM applications WHERE application_no='APP-UPDATE'").fetchone()
                self.assertEqual(app, ("Kamthi", "Pawangaon"))
                master = conn.execute("SELECT taluka,village FROM beneficiary_master WHERE master_id='APP:APP-UPDATE'").fetchone()
                self.assertEqual(master, ("Kamthi", "Pawangaon"))
                audit = conn.execute("SELECT old_taluka,old_village,old_master_taluka,old_master_village,action FROM gps_taluka_update_audit WHERE application_no='APP-UPDATE'").fetchone()
                self.assertEqual(audit, ("OLD-TALUKA", "Old Village", "OLD-TALUKA", "Old Village", "GPS_OVERRIDE_EXISTING_LOCATION"))

    def test_beneficiary_master_only_conflict_is_not_overwritten_silently(self):
        points, meta = self._upload([{
            "Latitude": 21.1719158, "Longitude": 79.1768977, "Village": "Pawangaon",
            "Taluka": "Kamthi", "District": "Nagpur",
        }])
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "pmay.db"
            self._make_db(db)
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("UPDATE applications SET taluka='',village='' WHERE application_no='APP-UPDATE'")
                conn.commit()
            candidates, metrics = build_daily_update_candidates(db, points, self.master)
            row = candidates.set_index("application_no").loc["APP-UPDATE"]
            self.assertEqual(row["mapping_status"], "LOCATION_CONFLICT_REQUIRES_APPROVAL")
            applied = apply_daily_gps_update(db, candidates, {**meta, **metrics})
            self.assertEqual(applied["updated_rows"], 1)  # Only APP-SAFE is updated.
            with closing(sqlite3.connect(db)) as conn:
                app = conn.execute("SELECT taluka,village FROM applications WHERE application_no='APP-UPDATE'").fetchone()
                master = conn.execute("SELECT taluka,village FROM beneficiary_master WHERE master_id='APP:APP-UPDATE'").fetchone()
                self.assertEqual(app, ("", ""))
                self.assertEqual(master, ("OLD-TALUKA", "Old Village"))

    def test_construction_stage_coordinates_are_not_used_as_application_site_fallback(self):
        points, _ = self._upload([{
            "Latitude": 21.1719158, "Longitude": 79.1768977, "Village": "Pawangaon",
            "Taluka": "Kamthi", "District": "Nagpur",
        }])
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "pmay.db"
            self._make_db(db)
            candidates, _ = build_daily_update_candidates(db, points, self.master)
            self.assertNotIn("APP-STAGE-ONLY", set(candidates["application_no"]))

    def test_current_rows_are_not_rewritten_on_daily_repeat_upload(self):
        points, meta = self._upload([{
            "Latitude": 21.1719158, "Longitude": 79.1768977, "Village": "Pawangaon",
            "Taluka": "Kamthi", "District": "Nagpur",
        }])
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "pmay.db"
            self._make_db(db)
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("UPDATE applications SET taluka='Kamthi',village='Pawangaon' WHERE application_no IN ('APP-UPDATE','APP-SAME','APP-SAFE')")
                conn.execute("UPDATE beneficiary_master SET taluka='Kamthi',village='Pawangaon' WHERE master_id IN ('APP:APP-UPDATE','APP:APP-SAFE')")
                conn.commit()
            candidates, metrics = build_daily_update_candidates(db, points, self.master)
            self.assertEqual(metrics["will_update"], 0)
            self.assertEqual(metrics["already_current"], 3)
            applied = apply_daily_gps_update(db, candidates, {**meta, **metrics})
            self.assertEqual(applied["updated_rows"], 0)
            self.assertEqual(applied["unchanged_rows"], 3)

    def test_ambiguous_same_coordinate_is_not_updated(self):
        points, meta = self._upload([{
            "Latitude": 21.1719158, "Longitude": 79.1768977, "Village": "Pawangaon",
            "Taluka": "Kamthi", "District": "Nagpur",
        }, {
            "Latitude": 21.1719158, "Longitude": 79.1768977, "Village": "Other Village",
            "Taluka": "Hingna", "District": "Nagpur",
        }])
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "pmay.db"
            self._make_db(db)
            candidates, metrics = build_daily_update_candidates(db, points, self.master)
            self.assertEqual(metrics["will_update"], 0)
            self.assertEqual(metrics["ambiguous_applications"], 3)

    def test_non_xlsx_upload_is_rejected(self):
        with self.assertRaises(ValueError):
            load_gps_village_excel(b"not excel", "daily_gps.csv")


if __name__ == "__main__":
    unittest.main(verbosity=2)
