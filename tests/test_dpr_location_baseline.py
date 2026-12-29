from __future__ import annotations

import csv
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import pandas as pd

from dpr_location_baseline import (
    apply_dpr_location_baseline,
    build_dpr_location_candidates,
    ensure_dpr_location_baseline_once,
    load_dpr_location_reference,
    sync_dpr_gram_panchayat_reference,
)


class DPRLocationBaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = Path(__file__).resolve().parents[1]
        cls.reference = cls.project / "data" / "reference" / "dpr_taluka_village_reference.csv"
        cls.review = cls.project / "data" / "reference" / "dpr_taluka_village_review_queue.csv"

    def _make_db(self, path: Path):
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript("""
                CREATE TABLE applications(
                    application_no TEXT PRIMARY KEY, taluka TEXT, village TEXT,
                    updated_at TEXT, applicant_name TEXT, payment_status TEXT,
                    application_status_raw TEXT
                );
                CREATE TABLE beneficiary_master(
                    master_id TEXT PRIMARY KEY, application_no TEXT, taluka TEXT,
                    village TEXT, updated_at TEXT, applicant_name TEXT
                );
                INSERT INTO applications VALUES
                    ('APP-READY','','','2026-01-01','Applicant A','Paid','Verified'),
                    ('APP-SAME','KAMPTEE','Pawangaon','2026-01-01','Applicant B','Paid','Verified'),
                    ('APP-CONFLICT','','','2026-01-01','Applicant C','Paid','Verified');
                INSERT INTO beneficiary_master VALUES
                    ('APP:APP-READY','APP-READY','','','2026-01-01','Applicant A'),
                    ('APP:APP-CONFLICT','APP-CONFLICT','HINGNA','Old Village','2026-01-01','Applicant C');
            """)
            conn.commit()

    def _make_reference(self, folder: Path):
        path = folder / "dpr_reference.csv"
        rows = [
            {"application_no": "APP-READY", "dpr_no": "6", "district": "Nagpur", "taluka": "Kamptee", "village": "Pawangaon", "gram_panchayat": "Pawangaon", "source_file": "DPR6.xlsx", "source_sheet": "Sheet1", "source_row": "2", "nmrda_691_village_exact": "1", "nmrda_691_gp_exact": "1"},
            {"application_no": "APP-SAME", "dpr_no": "5", "district": "Nagpur", "taluka": "KAMPTEE", "village": "Pawangaon", "gram_panchayat": "Pawangaon", "source_file": "DPR5.xlsx", "source_sheet": "Sheet1", "source_row": "3", "nmrda_691_village_exact": "1", "nmrda_691_gp_exact": "1"},
            {"application_no": "APP-CONFLICT", "dpr_no": "4", "district": "Nagpur", "taluka": "Mouda", "village": "Dahegaon", "gram_panchayat": "Dahegaon", "source_file": "DPR4.xlsx", "source_sheet": "Sheet1", "source_row": "4", "nmrda_691_village_exact": "1", "nmrda_691_gp_exact": "1"},
            {"application_no": "APP-NOT-IN-DB", "dpr_no": "3", "district": "Nagpur", "taluka": "Hingna", "village": "Wagdara", "gram_panchayat": "Wagdara", "source_file": "DPR3.xlsx", "source_sheet": "Sheet1", "source_row": "5", "nmrda_691_village_exact": "1", "nmrda_691_gp_exact": "1"},
        ]
        with path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        return path

    def test_bundled_reference_has_unique_application_numbers_and_review_queue(self):
        frame, meta = load_dpr_location_reference(self.reference)
        self.assertEqual(len(frame), 4396)
        self.assertEqual(frame["application_no"].nunique(), 4396)
        self.assertEqual(meta["reference_rows"], 4396)
        review = pd.read_csv(self.review, dtype=str, keep_default_na=False)
        self.assertEqual(review["application_no"].nunique(), 52)
        # The reference is deliberately limited to location/source fields, not applicant PII.
        forbidden = {"name", "applicant_name", "mobile", "mobile_no", "aadhaar", "father_name"}
        self.assertFalse(forbidden.intersection(set(frame.columns)))

    def test_candidate_builder_matches_only_exact_application_numbers(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            db = base / "test.db"
            self._make_db(db)
            ref = self._make_reference(base)
            candidates, metrics, metadata = build_dpr_location_candidates(db, ref)
            statuses = candidates.set_index("application_no")["mapping_status"].to_dict()
            self.assertEqual(statuses["APP-READY"], "READY_TO_UPDATE")
            self.assertEqual(statuses["APP-SAME"], "ALREADY_CURRENT")
            self.assertEqual(statuses["APP-CONFLICT"], "EXISTING_LOCATION_CONFLICT")
            self.assertEqual(statuses["APP-NOT-IN-DB"], "APPLICATION_NOT_IN_CURRENT_DATABASE")
            self.assertEqual(metrics["ready_to_update"], 1)
            self.assertEqual(metrics["already_current"], 1)
            self.assertEqual(metrics["existing_conflicts"], 1)
            self.assertEqual(metrics["missing_applications"], 1)

    def test_import_updates_only_location_fields_and_keeps_payment_and_applicant_data(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            db = base / "test.db"
            self._make_db(db)
            ref = self._make_reference(base)
            candidates, metrics, metadata = build_dpr_location_candidates(db, ref)
            result = apply_dpr_location_baseline(db, candidates, {**metadata, **metrics})
            self.assertEqual(result["updated_rows"], 1)
            self.assertEqual(result["unchanged_rows"], 1)
            self.assertEqual(result["conflict_rows"], 1)
            with closing(sqlite3.connect(db)) as conn:
                row = conn.execute("SELECT taluka,village,applicant_name,payment_status FROM applications WHERE application_no='APP-READY'").fetchone()
                self.assertEqual(row, ("Kamptee", "Pawangaon", "Applicant A", "Paid"))
                master = conn.execute("SELECT taluka,village,applicant_name FROM beneficiary_master WHERE master_id='APP:APP-READY'").fetchone()
                self.assertEqual(master, ("Kamptee", "Pawangaon", "Applicant A"))
                conflict = conn.execute("SELECT taluka,village FROM applications WHERE application_no='APP-CONFLICT'").fetchone()
                self.assertEqual(conflict, ("", ""))
                master_conflict = conn.execute("SELECT taluka,village FROM beneficiary_master WHERE master_id='APP:APP-CONFLICT'").fetchone()
                self.assertEqual(master_conflict, ("HINGNA", "Old Village"))
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM dpr_location_update_audit").fetchone()[0], 1)

    def test_status_change_after_preview_prevents_baseline_update(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            db = base / "test.db"
            self._make_db(db)
            ref = self._make_reference(base)
            candidates, metrics, metadata = build_dpr_location_candidates(db, ref)
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("UPDATE applications SET application_status_raw='Rejected' WHERE application_no='APP-READY'")
                conn.commit()
            result = apply_dpr_location_baseline(db, candidates, {**metadata, **metrics})
            self.assertEqual(result["updated_rows"], 0)
            self.assertGreaterEqual(result["skipped_rows"], 1)
            with closing(sqlite3.connect(db)) as conn:
                self.assertEqual(conn.execute("SELECT taluka,village FROM applications WHERE application_no='APP-READY'").fetchone(), ("", ""))

    def test_non_verified_application_is_excluded_from_dpr_preview(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            db = base / "test.db"
            self._make_db(db)
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("INSERT INTO applications VALUES ('APP-NONVERIFIED','','','2026-01-01','Applicant D','Paid','Pending')")
                conn.commit()
            ref = self._make_reference(base)
            frame = pd.read_csv(ref, dtype=str, keep_default_na=False)
            row = frame.iloc[[0]].copy()
            row.loc[:, "application_no"] = "APP-NONVERIFIED"
            frame = pd.concat([frame, row], ignore_index=True)
            frame.to_csv(ref, index=False)
            candidates, metrics, _ = build_dpr_location_candidates(db, ref)
            self.assertEqual(metrics["non_verified_applications"], 1)
            self.assertEqual(candidates.set_index("application_no").loc["APP-NONVERIFIED", "mapping_status"], "APPLICATION_NOT_VERIFIED")

    def test_rejected_and_withdrawn_applications_are_absent_from_mapping_preview(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            db = base / "test.db"
            self._make_db(db)
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("UPDATE applications SET application_status_raw='Rejected' WHERE application_no='APP-READY'")
                conn.execute("UPDATE applications SET application_status_raw='Withdrawn' WHERE application_no='APP-SAME'")
                conn.commit()
            ref = self._make_reference(base)
            candidates, metrics, _ = build_dpr_location_candidates(db, ref)
            self.assertNotIn("APP-READY", set(candidates["application_no"]))
            self.assertNotIn("APP-SAME", set(candidates["application_no"]))
            self.assertEqual(metrics["excluded_rejected_applications"], 1)
            self.assertEqual(metrics["excluded_withdrawn_applications"], 1)

    def test_same_source_hash_is_idempotent(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            db = base / "test.db"
            self._make_db(db)
            ref = self._make_reference(base)
            candidates, metrics, metadata = build_dpr_location_candidates(db, ref)
            first = apply_dpr_location_baseline(db, candidates, {**metadata, **metrics})
            second = apply_dpr_location_baseline(db, candidates, {**metadata, **metrics})
            self.assertFalse(first["already_imported"])
            self.assertTrue(second["already_imported"])
            with closing(sqlite3.connect(db)) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM dpr_location_update_batches").fetchone()[0], 1)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM dpr_location_update_audit").fetchone()[0], 1)


    def test_manual_application_location_mapping_conflict_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            data_dir = base / "data"
            data_dir.mkdir()
            db = data_dir / "pmay_integrated.db"
            self._make_db(db)
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("""CREATE TABLE application_location_mappings(
                    application_no TEXT PRIMARY KEY,taluka TEXT,village TEXT,source_file TEXT,updated_at TEXT
                )""")
                conn.execute("INSERT INTO application_location_mappings VALUES('APP-READY','MOUDA','Other Village','MANUAL','now')")
                conn.commit()
            ref = self._make_reference(data_dir)
            candidates, metrics, metadata = build_dpr_location_candidates(db, ref)
            status = candidates.set_index("application_no").loc["APP-READY", "mapping_status"]
            self.assertEqual(status, "EXISTING_LOCATION_CONFLICT")
            self.assertEqual(metrics["manual_locations_checked"], 1)
            result = apply_dpr_location_baseline(db, candidates, {**metadata, **metrics})
            self.assertEqual(result["updated_rows"], 0)
            with closing(sqlite3.connect(db)) as conn:
                self.assertEqual(conn.execute("SELECT taluka,village FROM applications WHERE application_no='APP-READY'").fetchone(), ("", ""))
                self.assertEqual(conn.execute("SELECT taluka,village FROM application_location_mappings WHERE application_no='APP-READY'").fetchone(), ("MOUDA", "Other Village"))

    def test_gp_register_conflict_is_held_for_review(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            data_dir = base / "data"
            data_dir.mkdir()
            db = data_dir / "pmay_integrated.db"
            self._make_db(db)
            sidecar = data_dir / "taluka_village_beneficiary_register.db"
            with closing(sqlite3.connect(sidecar)) as conn:
                conn.execute("""CREATE TABLE taluka_village_register_rows(
                    application_no TEXT,taluka TEXT,village TEXT,gram_panchayat TEXT,duplicate_flag TEXT
                )""")
                conn.execute("INSERT INTO taluka_village_register_rows VALUES('APP-READY','MOUDA','Another Village','GP','No')")
                conn.commit()
            ref = self._make_reference(data_dir)
            candidates, metrics, _metadata = build_dpr_location_candidates(db, ref)
            status = candidates.set_index("application_no").loc["APP-READY", "mapping_status"]
            self.assertEqual(status, "EXISTING_LOCATION_CONFLICT")
            self.assertEqual(metrics["gp_register_locations_checked"], 1)

    def test_automatic_baseline_takes_backup_and_runs_only_once(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            data_dir = base / "data"
            data_dir.mkdir()
            db = data_dir / "pmay_integrated.db"
            self._make_db(db)
            ref = self._make_reference(data_dir)
            first = ensure_dpr_location_baseline_once(db, ref)
            self.assertFalse(first["already_imported"])
            self.assertEqual(first["updated_rows"], 1)
            self.assertTrue(Path(first["backup_path"]).is_file())
            second = ensure_dpr_location_baseline_once(db, ref)
            self.assertTrue(second["already_imported"])
            self.assertEqual(second["updated_rows"], 1)


    def test_gp_reference_sync_is_exact_id_safe_and_idempotent(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            data_dir = base / "data"
            data_dir.mkdir()
            db = data_dir / "pmay_integrated.db"
            self._make_db(db)
            ref = self._make_reference(data_dir)
            first = sync_dpr_gram_panchayat_reference(db, ref)
            self.assertFalse(first["already_imported"])
            self.assertEqual(first["inserted_rows"], 2)
            with closing(sqlite3.connect(db)) as conn:
                rows = dict(conn.execute("SELECT application_no,gram_panchayat FROM dpr_location_gp_reference"))
                self.assertEqual(rows, {"APP-READY": "Pawangaon", "APP-SAME": "Pawangaon"})
            second = sync_dpr_gram_panchayat_reference(db, ref)
            self.assertTrue(second["already_imported"])
            with closing(sqlite3.connect(db)) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM dpr_location_gp_reference").fetchone()[0], 2)

    def test_duplicate_application_number_in_reference_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self._make_reference(Path(folder))
            frame = pd.read_csv(path, dtype=str, keep_default_na=False)
            frame = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)
            frame.to_csv(path, index=False)
            with self.assertRaisesRegex(ValueError, "one row per Application Number"):
                load_dpr_location_reference(path)

    def test_review_only_conflicts_are_not_in_the_import_reference(self):
        frame, _ = load_dpr_location_reference(self.reference)
        review = pd.read_csv(self.review, dtype=str, keep_default_na=False)
        safe_ids = set(frame["application_no"])
        review_ids = set(review["application_no"])
        self.assertEqual(len(safe_ids), 4396)
        self.assertEqual(len(review_ids), 52)
        self.assertFalse(safe_ids.intersection(review_ids))


if __name__ == "__main__":
    unittest.main(verbosity=2)
