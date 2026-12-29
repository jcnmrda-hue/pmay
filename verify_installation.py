"""Structural, privacy and data-integrity verification for the PMAY NMRDA dashboard.

Safe to run after new data imports. Prints aggregate counts only; it never prints
mobile or Aadhaar values. It validates the paired encryption key and all stored
Aadhaar ciphertexts, schema integrity, natural keys and coordinate flags.
"""
from pathlib import Path
import re
import sqlite3
from contextlib import closing
from master_engine import reveal_aadhaar
from taluka_analytics import build_taluka_dashboard
from status_rules import status_case_sql
from workflow_status import build_application_workflow

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "pmay_integrated.db"
KEY = ROOT / "data" / "security" / "pmay_pii.key"
TALUKA_REGISTER_DB = ROOT / "data" / "taluka_village_beneficiary_register.db"


def open_readonly(db_path: str | Path) -> sqlite3.Connection:
    """Open the database without enabling WAL or running migrations."""
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=15)


def main() -> int:
    # Startup/migrations are handled by the PMAY launcher; verification is read-only.
    failures = []
    with closing(open_readonly(DB)) as conn:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        print("SQLite integrity:", integrity)
        if integrity != "ok":
            failures.append("SQLite integrity check failed")
        required_tables = {
            "applications", "beneficiaries", "beneficiary_dpr", "geo_tags",
            "application_geo_tags", "source_reference_reports", "payments",
            "cpsms_payment_records", "payment_sheet_register", "fund_transactions",
            "import_batches", "audit_log", "beneficiary_master", "pii_access_log",
            "noc_tracking", "noc_status_history",
        }
        actual_tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = sorted(required_tables - actual_tables)
        print("Missing required tables:", missing or "None")
        if missing:
            failures.append("Required database tables are missing")

        for table in sorted(required_tables & actual_tables):
            count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            print(f"{table}: {count:,}")

        if {"applications", "beneficiaries", "noc_tracking", "noc_status_history"}.issubset(actual_tables):
            expected_noc = conn.execute("""SELECT COUNT(*) FROM (
                SELECT application_no FROM applications WHERE application_no IS NOT NULL AND TRIM(application_no)<>''
                UNION SELECT application_no FROM beneficiaries WHERE application_no IS NOT NULL AND TRIM(application_no)<>''
            )""").fetchone()[0]
            actual_noc = conn.execute("SELECT COUNT(*) FROM noc_tracking").fetchone()[0]
            invalid_noc = conn.execute("SELECT COUNT(*) FROM noc_tracking WHERE noc_status NOT IN ('Pending','Received')").fetchone()[0]
            orphan_noc = conn.execute("""SELECT COUNT(*) FROM noc_tracking n
                WHERE NOT EXISTS (SELECT 1 FROM applications a WHERE a.application_no=n.application_no)
                  AND NOT EXISTS (SELECT 1 FROM beneficiaries b WHERE b.application_no=n.application_no)""").fetchone()[0]
            print("NOC unique Application Number coverage:", f"{actual_noc:,}/{expected_noc:,}")
            print("Invalid NOC status / orphan NOC rows:", invalid_noc, orphan_noc)
            if actual_noc != expected_noc or invalid_noc or orphan_noc:
                failures.append("NOC register coverage or status validation failed")

        duplicate_geo_groups = conn.execute("""SELECT COUNT(*) FROM (
            SELECT application_no,COALESCE(construction_stage,''),COALESCE(geotagged_date,''),COALESCE(action_date,'')
            FROM geo_tags GROUP BY 1,2,3,4 HAVING COUNT(*)>1
        )""").fetchone()[0]
        duplicate_app_dpr = conn.execute("""SELECT COUNT(*) FROM (
            SELECT application_no,dpr_no FROM beneficiary_dpr GROUP BY 1,2 HAVING COUNT(*)>1
        )""").fetchone()[0]
        bad_coordinates = conn.execute("""SELECT COUNT(*) FROM application_geo_tags
            WHERE coordinate_status='VALID' AND (
                latitude IS NULL OR longitude IS NULL OR
                abs(CAST(latitude AS REAL))<0.000000001 OR
                abs(CAST(longitude AS REAL))<0.000000001 OR
                CAST(latitude AS REAL)<-90 OR CAST(latitude AS REAL)>90 OR
                CAST(longitude AS REAL)<-180 OR CAST(longitude AS REAL)>180
            )""").fetchone()[0]
        print("Duplicate geo natural-key groups:", duplicate_geo_groups)
        print("Duplicate Application + DPR links:", duplicate_app_dpr)
        print("Invalid coordinates marked VALID:", bad_coordinates)
        if duplicate_geo_groups or duplicate_app_dpr or bad_coordinates:
            failures.append("Duplicate links/events or invalid coordinate flags found")

        prohibited_columns = []
        for table in ("applications", "beneficiaries", "beneficiary_master", "cpsms_payment_records", "payment_sheet_register"):
            cols = [r[1].lower() for r in conn.execute(f'PRAGMA table_info("{table}")')]
            prohibited_columns.extend(f"{table}.{c}" for c in cols if any(
                term in c for term in ("account_number", "bank_account", "ifsc", "aadhaar_raw", "aadhaar_number")
            ))
        print("Prohibited plaintext Aadhaar / bank columns:", prohibited_columns or "None")
        if prohibited_columns:
            failures.append("Prohibited plaintext Aadhaar/bank column found")

        batch_errors = conn.execute("SELECT COALESCE(SUM(error_rows),0) FROM import_batches").fetchone()[0]
        open_issues = conn.execute("SELECT COUNT(*) FROM data_issues WHERE resolved=0").fetchone()[0]
        print("Recorded import row errors:", int(batch_errors or 0))
        print("Open data issues:", open_issues)
        if batch_errors:
            failures.append("One or more imported rows have errors; inspect Import History")

        app_total = conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
        mobile_total = conn.execute("SELECT COUNT(*) FROM applications WHERE COALESCE(TRIM(mobile_no),'')<>''").fetchone()[0]
        print(f"Applications with mobile source: {mobile_total:,}/{app_total:,}")

        if KEY.exists():
            ciphertexts = conn.execute("""SELECT aadhaar_ciphertext FROM beneficiary_master
                WHERE COALESCE(aadhaar_ciphertext,'')<>''""").fetchall()
            bad_aadhaar = 0
            for row in ciphertexts:
                value = reveal_aadhaar(DB, row[0])
                if len(re.sub(r"\D", "", value)) != 12:
                    bad_aadhaar += 1
            print("Decryptable 12-digit Aadhaar records:", f"{len(ciphertexts)-bad_aadhaar:,}/{len(ciphertexts):,}")
            if bad_aadhaar:
                failures.append("Some Aadhaar ciphertexts could not be decrypted as valid 12-digit values")
        else:
            print("Aadhaar encryption key: MISSING")
            failures.append("Aadhaar encryption key is missing")

    # Taluka aggregates intentionally include only applications whose resolved
    # current status is exactly Verified. Reconcile against the same verified
    # application population, not all rows in source registers.
    taluka_data = build_taluka_dashboard(DB)
    taluka = taluka_data["summary"]
    map_info = taluka_data["mapping"]
    verified_status_sql = status_case_sql("a")
    with closing(open_readonly(DB)) as conn:
        def verified_source_count(table: str, distinct_apps: bool = False) -> int:
            metric = "COUNT(DISTINCT TRIM(CAST(s.application_no AS TEXT)))" if distinct_apps else "COUNT(*)"
            return int(conn.execute(f"""
                SELECT {metric} FROM "{table}" s
                WHERE TRIM(COALESCE(CAST(s.application_no AS TEXT),'')) IN (
                    SELECT TRIM(COALESCE(CAST(a.application_no AS TEXT),''))
                    FROM applications a
                    WHERE {verified_status_sql}='Verified'
                      AND TRIM(COALESCE(CAST(a.application_no AS TEXT),''))<>''
                )
            """).fetchone()[0])

        source_verified_apps = int(conn.execute(f"""
            SELECT COUNT(DISTINCT TRIM(CAST(a.application_no AS TEXT)))
            FROM applications a WHERE {verified_status_sql}='Verified'
              AND TRIM(COALESCE(CAST(a.application_no AS TEXT),''))<>''
        """).fetchone()[0])
        source_dpr = verified_source_count("beneficiary_dpr", distinct_apps=True)
        source_geo_apps = verified_source_count("application_geo_tags", distinct_apps=True)
        source_geo_events = verified_source_count("geo_tags", distinct_apps=False)
        source_pay_rows = verified_source_count("payment_sheet_register", distinct_apps=False)
        source_pay_amount = float(conn.execute(f"""
            SELECT COALESCE(SUM(CAST(s.total_amount AS REAL)),0)
            FROM payment_sheet_register s
            WHERE TRIM(COALESCE(CAST(s.application_no AS TEXT),'')) IN (
                SELECT TRIM(COALESCE(CAST(a.application_no AS TEXT),''))
                FROM applications a WHERE {verified_status_sql}='Verified'
                  AND TRIM(COALESCE(CAST(a.application_no AS TEXT),''))<>''
            )
        """).fetchone()[0] or 0.0)
        source_cpsms = verified_source_count("cpsms_payment_records", distinct_apps=False)
        source_ledger_rows = verified_source_count("payments", distinct_apps=False)

    # Empty verified populations produce an empty summary by design.
    summary_total = int(taluka["Applications"].sum()) if not taluka.empty else 0
    summary_dpr = int(taluka["DPR Beneficiaries"].sum()) if not taluka.empty else 0
    summary_geo = int(taluka["Application Geo-tagged"].sum()) if not taluka.empty else 0
    summary_stage = int(taluka["Stage Events"].sum()) if not taluka.empty else 0
    summary_payment_rows = int(taluka["Payment Sheet Rows"].sum()) if not taluka.empty else 0
    summary_payment_amount = float(taluka["Payment Sheet Amount (₹)"].sum()) if not taluka.empty else 0.0
    cpsms_columns = [
        "CPSMS Process Completed", "CPSMS Transfer Rejected",
        "CPSMS Transfer Returned", "CPSMS Transfer Pending", "CPSMS No Status",
    ]
    summary_cpsms = int(taluka[cpsms_columns].sum().sum()) if not taluka.empty else 0
    summary_ledger_rows = int(taluka["Linked Ledger Rows"].sum()) if not taluka.empty else 0
    checks = {
        "Verified Applications only": summary_total == source_verified_apps == int(map_info["verified_applications"]),
        "DPR beneficiaries (Verified scope)": summary_dpr == source_dpr == int(map_info["dpr_records"]),
        "Application geo-tag register (Verified scope)": summary_geo == source_geo_apps == int(map_info["application_geo_records"]),
        "Construction-stage events (Verified scope)": summary_stage == source_geo_events == int(map_info["stage_events"]),
        "Payment Sheet rows (Verified scope)": summary_payment_rows == source_pay_rows == int(map_info["payment_sheet_rows"]),
        "Payment Sheet amount (Verified scope)": abs(summary_payment_amount - source_pay_amount) < 0.01 and abs(summary_payment_amount - float(map_info["payment_sheet_amount"])) < 0.01,
        "CPSMS rows (Verified scope)": summary_cpsms == source_cpsms == int(map_info["cpsms_records"]),
        "Payment ledger rows (Verified scope)": summary_ledger_rows == source_ledger_rows == int(map_info["linked_ledger_rows"]),
    }
    print("Taluka-wise Verified-only source reconciliation:", "PASSED" if all(checks.values()) else "FAILED")
    for label, passed in checks.items():
        print(f" - {label}:", "OK" if passed else "MISMATCH")
        if not passed:
            failures.append(f"Taluka-wise {label} does not reconcile to the verified source population")
    print(f"Taluka-assigned applications: {map_info['mapped_applications']:,}/{map_info['applications']:,}; not mapped: {map_info['unmapped_applications']:,}")
    print(f"Taluka labels in comparison: {len(taluka):,} (includes Not Mapped)")

    # The workflow register is a read-only derived view. It must reconcile to the
    # same exact Verified population and must not turn geo-tags into DPR membership.
    workflow = build_application_workflow(DB)
    verified_workflow = workflow[workflow["citizen_status"].eq("Verified")]
    verified_not_in_dpr = int(verified_workflow["dpr_status"].eq("Not in DPR").sum())
    pending_application_geo = int(verified_workflow["application_geotag_status"].ne("Application Geo-tagged").sum())
    geo_tagged_not_in_dpr = int((
        verified_workflow["dpr_status"].eq("Not in DPR")
        & verified_workflow["application_geotag_status"].eq("Application Geo-tagged")
    ).sum())
    pending_payment_process = int(verified_workflow["payment_process_status"].isin([
        "Pending for Payment & Process", "Payment Process Pending / In Process"
    ]).sum())
    print("Verified workflow population:", f"{len(verified_workflow):,}")
    print("Verified but Not in DPR:", f"{verified_not_in_dpr:,}")
    print("Verified Pending for Application Geotagging:", f"{pending_application_geo:,}")
    print("Geo-tagged but Not in DPR:", f"{geo_tagged_not_in_dpr:,}")
    print("Construction Geo-tagged; Pending Payment & Process:", f"{pending_payment_process:,}")
    if len(verified_workflow) != source_verified_apps:
        failures.append("Application workflow register does not reconcile to the Verified population")
    with closing(open_readonly(DB)) as conn:
        gps_count = conn.execute("""SELECT COUNT(*) FROM application_geo_tags
            WHERE coordinate_status='VALID'""").fetchone()[0]
        gps_batches_exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gps_taluka_update_batches'").fetchone()
        if gps_batches_exists:
            gps_history = conn.execute("SELECT COUNT(*), COALESCE(SUM(updated_rows),0) FROM gps_taluka_update_batches").fetchone()
            print(f"Daily GPS Excel upload batches / applications updated: {gps_history[0]:,} / {gps_history[1]:,}")
        else:
            print("Daily GPS Excel upload history: no upload applied yet")
    print(f"Valid application GPS coordinate records: {gps_count:,}")

    # Verify the separate Taluka/Village beneficiary source register read-only.
    # It stores only source IDs and location fields, not applicant PII.
    if TALUKA_REGISTER_DB.exists():
        with closing(open_readonly(TALUKA_REGISTER_DB)) as register_conn:
            register_integrity = register_conn.execute("PRAGMA integrity_check").fetchone()[0]
            print("Taluka/Village beneficiary register integrity:", register_integrity)
            if register_integrity != "ok":
                failures.append("Taluka/Village beneficiary register integrity check failed")
            expected_tables = {"taluka_village_register_batches", "taluka_village_register_rows"}
            actual_tables = {r[0] for r in register_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            missing_tables = sorted(expected_tables - actual_tables)
            if missing_tables:
                failures.append("Taluka/Village beneficiary register tables missing: " + ", ".join(missing_tables))
            else:
                file_count = int(register_conn.execute("SELECT COUNT(*) FROM taluka_village_register_batches").fetchone()[0])
                row_count = int(register_conn.execute("SELECT COUNT(*) FROM taluka_village_register_rows").fetchone()[0])
                app_count = int(register_conn.execute("SELECT COUNT(DISTINCT application_no) FROM taluka_village_register_rows").fetchone()[0])
                columns = {r[1].casefold() for r in register_conn.execute("PRAGMA table_info(taluka_village_register_rows)")}
                forbidden = columns.intersection({"name", "applicant_name", "father_name", "mobile", "mobile_no", "aadhaar", "aadhaar_number", "address", "property_address", "bank_account"})
                print(f"Taluka/Village source files / rows / unique applications: {file_count:,} / {row_count:,} / {app_count:,}")
                print("Taluka/Village register PII columns:", sorted(forbidden) or "None")
                if forbidden:
                    failures.append("Personal columns found in Taluka/Village beneficiary register")
    else:
        print("Taluka/Village beneficiary register: not yet created")

    print("Verification:", "PASSED" if not failures else "CHECK REQUIRED")
    if failures:
        for item in failures:
            print(" -", item)
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
