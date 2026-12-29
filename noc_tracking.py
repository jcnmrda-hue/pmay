"""Per-application NOC tracking for PMAY NMRDA v9.5.3.

The NOC state is independent of the PMAY application state. One row is held
per Application Number, so an applicant who is also a DPR beneficiary is never
double-counted. The table is seeded as Pending; only an explicit officer update
or an application-number based import can mark it Received.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

import pandas as pd

from pmay_engine import connect
from status_rules import status_case_sql, OPERATIONALLY_EXCLUDED_STATUSES
from taluka_analytics import canonical_taluka

NOC_STATUSES = ("Pending", "Received")
OFFICIAL_TALUKAS = ["MOUDA", "HINGNA", "NAGPUR RURAL", "KAMPTEE", "SAONER", "KALMESHWAR", "UMRED", "KUHI", "PARSEONI"]

# Transcribed from the Taluka-wise NOC Abstract dated 22-12-2026.
# Keep source totals separate from live application-level tracking: this abstract
# contains reconciliation differences and cannot safely identify individual IDs.
SOURCE_ABSTRACT = [
    {"Taluka": "MOUDA", "PDF Total Beneficiaries": 920, "PDF NOC Received": 572, "PDF NOC Pending": 348},
    {"Taluka": "HINGNA", "PDF Total Beneficiaries": 1251, "PDF NOC Received": 947, "PDF NOC Pending": 304},
    {"Taluka": "NAGPUR RURAL", "PDF Total Beneficiaries": 258, "PDF NOC Received": 89, "PDF NOC Pending": 169},
    {"Taluka": "KAMPTEE", "PDF Total Beneficiaries": 750, "PDF NOC Received": 441, "PDF NOC Pending": 309},
    {"Taluka": "SAONER", "PDF Total Beneficiaries": 322, "PDF NOC Received": 173, "PDF NOC Pending": 149},
    {"Taluka": "KALMESHWAR", "PDF Total Beneficiaries": 156, "PDF NOC Received": 119, "PDF NOC Pending": 37},
    {"Taluka": "UMRED", "PDF Total Beneficiaries": 229, "PDF NOC Received": 156, "PDF NOC Pending": 73},
    {"Taluka": "KUHI", "PDF Total Beneficiaries": 11, "PDF NOC Received": 0, "PDF NOC Pending": 11},
    {"Taluka": "PARSEONI", "PDF Total Beneficiaries": 564, "PDF NOC Received": 407, "PDF NOC Pending": 157},
]


def init_noc_tracking(db_path: str | Path) -> None:
    """Create non-destructive NOC tables and seed each application once as Pending."""
    with connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS noc_tracking (
                application_no TEXT PRIMARY KEY,
                noc_status TEXT NOT NULL DEFAULT 'Pending'
                    CHECK (noc_status IN ('Pending','Received')),
                received_date TEXT,
                gram_panchayat TEXT NOT NULL DEFAULT '',
                reference_no TEXT NOT NULL DEFAULT '',
                remarks TEXT NOT NULL DEFAULT '',
                updated_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_noc_tracking_status ON noc_tracking(noc_status);
            CREATE TABLE IF NOT EXISTS noc_status_history (
                history_id INTEGER PRIMARY KEY AUTOINCREMENT,
                application_no TEXT NOT NULL,
                old_status TEXT,
                new_status TEXT NOT NULL,
                received_date TEXT,
                gram_panchayat TEXT,
                reference_no TEXT,
                remarks TEXT,
                updated_by TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_noc_history_application ON noc_status_history(application_no, history_id);
            CREATE TABLE IF NOT EXISTS application_location_mappings (
                application_no TEXT PRIMARY KEY,
                taluka TEXT NOT NULL DEFAULT '',
                village TEXT NOT NULL DEFAULT '',
                source_file TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_noc_status_app ON noc_tracking(noc_status,application_no)")
        mapping_columns = {row[1] for row in conn.execute("PRAGMA table_info(application_location_mappings)")}
        if "gram_panchayat" not in mapping_columns:
            conn.execute("ALTER TABLE application_location_mappings ADD COLUMN gram_panchayat TEXT NOT NULL DEFAULT ''")
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        app_status_sql = status_case_sql("a")
        conn.execute(
            f"""INSERT OR IGNORE INTO noc_tracking(application_no,noc_status,created_at,updated_at)
               SELECT a.application_no,'Pending',?,? FROM applications a
               WHERE a.application_no IS NOT NULL AND TRIM(a.application_no)<>''
                 AND ({app_status_sql}) NOT IN ('Rejected','Withdrawn')""",
            (now, now),
        )
        # Keep support for beneficiary-only source rows; applications that are
        # Rejected/Withdrawn are intentionally not seeded into operational NOC.
        conn.execute(
            f"""INSERT OR IGNORE INTO noc_tracking(application_no,noc_status,created_at,updated_at)
               SELECT b.application_no,'Pending',?,? FROM beneficiaries b
               LEFT JOIN applications a ON a.application_no=b.application_no
               WHERE b.application_no IS NOT NULL AND TRIM(b.application_no)<>''
                 AND (a.application_no IS NULL OR ({app_status_sql}) NOT IN ('Rejected','Withdrawn'))""",
            (now, now),
        )


def _register_database_path(db_path: str | Path) -> Path:
    return Path(db_path).resolve().parent / "taluka_village_beneficiary_register.db"


def get_noc_records(db_path: str | Path) -> pd.DataFrame:
    """Return one row per distinct application number, joined to beneficiary/DPR/location data."""
    register_db = _register_database_path(db_path)
    conn = connect(db_path)
    try:
        app_location_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='application_location_mappings'"
        ).fetchone() is not None

        def norm_taluka_sql(column: str) -> str:
            raw = f"UPPER(TRIM(COALESCE({column},'')))"
            aliases = {
                "MAUDA": "MOUDA", "MOUD": "MOUDA",
                "HINGANA": "HINGNA",
                "KALMESHWER": "KALMESHWAR", "KALMESHEWAR": "KALMESHWAR", "KALMESHVAR": "KALMESHWAR",
                "SAVNER": "SAONER", "SAVNER/SAONER": "SAONER",
                "KAMTHI": "KAMPTEE", "KAMPTI": "KAMPTEE",
                "PARSHIONI": "PARSEONI", "PAERSEONI": "PARSEONI", "PARSIONI": "PARSEONI", "PARSHIVNI": "PARSEONI",
                "NAGPUR (RURAL)": "NAGPUR RURAL", "NAGPUR GRAMIN": "NAGPUR RURAL",
            }
            when = " ".join(f"WHEN '{key}' THEN '{value}'" for key, value in aliases.items())
            return f"CASE {raw} {when} ELSE {raw} END"

        def mapping_rollup(raw_name: str, raw_cte: str, source_table: str, taluka_col: str, village_col: str,
                           gp_col: str | None = None) -> str:
            taluka_expr = norm_taluka_sql(taluka_col)
            village_expr = f"UPPER(TRIM(COALESCE({village_col},'')))"
            gp_expr = f"UPPER(TRIM(COALESCE({gp_col},'')))" if gp_col else "''"
            gp_display = f"NULLIF(TRIM({gp_col}),'')" if gp_col else "''"
            return f"""{raw_cte} AS (
                SELECT application_no,
                       CASE WHEN {taluka_expr} IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE {taluka_expr} END AS taluka_norm,
                       CASE WHEN {village_expr} IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE {village_expr} END AS village_norm,
                       NULLIF(TRIM({village_col}),'') AS village_display,
                       CASE WHEN {gp_expr} IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE {gp_expr} END AS gp_norm,
                       {gp_display} AS gp_display
                FROM {source_table}
                WHERE application_no IS NOT NULL AND TRIM(application_no)<>''
            ),
            {raw_name} AS (
                SELECT application_no,
                       CASE WHEN COUNT(DISTINCT NULLIF(taluka_norm,''))=1 THEN MAX(NULLIF(taluka_norm,''))
                            WHEN COUNT(DISTINCT NULLIF(taluka_norm,''))>1 THEN 'Multiple / Review' ELSE '' END AS taluka,
                       CASE WHEN COUNT(DISTINCT NULLIF(village_norm,''))=1 THEN MAX(village_display)
                            WHEN COUNT(DISTINCT NULLIF(village_norm,''))>1 THEN 'Multiple / Review' ELSE '' END AS village,
                       CASE WHEN COUNT(DISTINCT NULLIF(gp_norm,''))=1 THEN MAX(gp_display)
                            WHEN COUNT(DISTINCT NULLIF(gp_norm,''))>1 THEN 'Multiple / Review' ELSE '' END AS gram_panchayat
                FROM {raw_cte} GROUP BY application_no
            )"""

        if app_location_exists:
            app_location_columns = {row[1] for row in conn.execute("PRAGMA table_info(application_location_mappings)")}
            app_gp_col = "gram_panchayat" if "gram_panchayat" in app_location_columns else None
            app_loc_ctes = mapping_rollup(
                "app_location", "app_location_raw", "application_location_mappings", "taluka", "village", app_gp_col
            )
        else:
            app_loc_ctes = "app_location AS (SELECT '' AS application_no, '' AS taluka, '' AS village, '' AS gram_panchayat WHERE 0)"

        if register_db.exists():
            conn.execute("ATTACH DATABASE ? AS tvreg", (str(register_db),))
            reg_ctes = mapping_rollup(
                "register_locations", "register_locations_raw", "tvreg.taluka_village_register_rows",
                "taluka", "village", "gram_panchayat"
            )
        else:
            reg_ctes = "register_locations AS (SELECT '' AS application_no, '' AS taluka, '' AS village, '' AS gram_panchayat WHERE 0)"

        dpr_gp_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dpr_location_gp_reference'"
        ).fetchone() is not None
        if dpr_gp_exists:
            dpr_gp_cte = """dpr_gp AS (
                SELECT application_no, MAX(gram_panchayat) AS gram_panchayat
                FROM dpr_location_gp_reference
                WHERE application_no IS NOT NULL AND TRIM(application_no)<>''
                GROUP BY application_no
            )"""
        else:
            dpr_gp_cte = "dpr_gp AS (SELECT '' AS application_no, '' AS gram_panchayat WHERE 0)"

        master_taluka_expr = norm_taluka_sql("taluka")
        master_village_expr = "UPPER(TRIM(COALESCE(village,'')))"
        master_ctes = f"""master_profile_raw AS (
                SELECT application_no,
                       MAX(NULLIF(TRIM(applicant_name),'')) AS applicant_name,
                       MAX(NULLIF(TRIM(father_name),'')) AS father_name,
                       CASE WHEN {master_taluka_expr} IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE {master_taluka_expr} END AS taluka_norm,
                       CASE WHEN {master_village_expr} IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE {master_village_expr} END AS village_norm,
                       NULLIF(TRIM(village),'') AS village_display
                FROM beneficiary_master
                WHERE application_no IS NOT NULL AND TRIM(application_no)<>''
                GROUP BY application_no, taluka, village
            ),
            master_profiles AS (
                SELECT application_no,
                       MAX(applicant_name) AS applicant_name,
                       MAX(father_name) AS father_name,
                       CASE WHEN COUNT(DISTINCT NULLIF(taluka_norm,''))=1 THEN MAX(NULLIF(taluka_norm,''))
                            WHEN COUNT(DISTINCT NULLIF(taluka_norm,''))>1 THEN 'Multiple / Review' ELSE '' END AS taluka,
                       CASE WHEN COUNT(DISTINCT NULLIF(village_norm,''))=1 THEN MAX(village_display)
                            WHEN COUNT(DISTINCT NULLIF(village_norm,''))>1 THEN 'Multiple / Review' ELSE '' END AS village
                FROM master_profile_raw GROUP BY application_no
            )"""
        location_conflict_cte = f"""location_candidates AS (
                SELECT application_no,
                       CASE WHEN {norm_taluka_sql('taluka')} IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE {norm_taluka_sql('taluka')} END AS taluka_norm,
                       CASE WHEN UPPER(TRIM(COALESCE(village,''))) IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE UPPER(TRIM(village)) END AS village_norm
                FROM applications
                UNION ALL SELECT application_no,
                       CASE WHEN UPPER(TRIM(COALESCE(taluka,''))) IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE UPPER(TRIM(taluka)) END,
                       CASE WHEN UPPER(TRIM(COALESCE(village,''))) IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE UPPER(TRIM(village)) END
                FROM app_location
                UNION ALL SELECT application_no,
                       CASE WHEN UPPER(TRIM(COALESCE(taluka,''))) IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE UPPER(TRIM(taluka)) END,
                       CASE WHEN UPPER(TRIM(COALESCE(village,''))) IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE UPPER(TRIM(village)) END
                FROM register_locations
                UNION ALL SELECT application_no,
                       CASE WHEN UPPER(TRIM(COALESCE(taluka,''))) IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE UPPER(TRIM(taluka)) END,
                       CASE WHEN UPPER(TRIM(COALESCE(village,''))) IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN '' ELSE UPPER(TRIM(village)) END
                FROM master_profiles
            ), location_conflicts AS (
                SELECT application_no,
                       MAX(CASE WHEN taluka_norm='MULTIPLE / REVIEW' THEN 1 ELSE 0 END) AS source_taluka_review,
                       MAX(CASE WHEN village_norm='MULTIPLE / REVIEW' THEN 1 ELSE 0 END) AS source_village_review,
                       CASE WHEN COUNT(DISTINCT NULLIF(taluka_norm,''))>1 THEN 1 ELSE 0 END AS taluka_conflict,
                       CASE WHEN COUNT(DISTINCT NULLIF(village_norm,''))>1 THEN 1 ELSE 0 END AS village_conflict
                FROM location_candidates
                GROUP BY application_no
            )"""
        query = f"""
            WITH
            all_ids AS (
                SELECT application_no FROM applications WHERE application_no IS NOT NULL AND TRIM(application_no)<>''
                UNION
                SELECT application_no FROM beneficiaries WHERE application_no IS NOT NULL AND TRIM(application_no)<>''
            ),
            dpr AS (
                SELECT application_no, GROUP_CONCAT(DISTINCT 'DPR-' || dpr_no) AS dpr_list
                FROM beneficiary_dpr GROUP BY application_no
            ),
            {app_loc_ctes},
            {reg_ctes},
            {master_ctes},
            {dpr_gp_cte},
            {location_conflict_cte}
            SELECT ids.application_no AS application_no,
                   COALESCE(NULLIF(TRIM(a.applicant_name),''),NULLIF(TRIM(b.name),''),NULLIF(TRIM(bm.applicant_name),''),'') AS applicant_name,
                   COALESCE(NULLIF(TRIM(a.father_name),''),NULLIF(TRIM(b.father_name),''),NULLIF(TRIM(bm.father_name),''),'') AS father_name,
                   CASE WHEN a.application_no IS NOT NULL AND b.application_no IS NOT NULL THEN 'Applicant + Beneficiary'
                        WHEN b.application_no IS NOT NULL THEN 'Beneficiary'
                        ELSE 'Applicant' END AS record_type,
                   CASE
                       WHEN NULLIF(TRIM(alm.taluka),'') IS NOT NULL THEN TRIM(alm.taluka)
                       WHEN COALESCE(lc.source_taluka_review,0)=1 OR COALESCE(lc.taluka_conflict,0)=1 THEN 'Multiple / Review'
                       ELSE COALESCE(
                           CASE WHEN UPPER(TRIM(COALESCE(a.taluka,''))) IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN NULL ELSE TRIM(a.taluka) END,
                           NULLIF(TRIM(rl.taluka),''),NULLIF(TRIM(bm.taluka),''),'Not Mapped')
                   END AS taluka,
                   CASE
                       WHEN NULLIF(TRIM(alm.village),'') IS NOT NULL THEN TRIM(alm.village)
                       WHEN COALESCE(lc.source_village_review,0)=1 OR COALESCE(lc.village_conflict,0)=1 THEN 'Multiple / Review'
                       ELSE COALESCE(
                           CASE WHEN UPPER(TRIM(COALESCE(a.village,''))) IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN NULL ELSE TRIM(a.village) END,
                           NULLIF(TRIM(rl.village),''),NULLIF(TRIM(bm.village),''),'Not Mapped')
                   END AS village,
                   COALESCE(NULLIF(TRIM(n.gram_panchayat),''),NULLIF(TRIM(alm.gram_panchayat),''),NULLIF(TRIM(rl.gram_panchayat),''),NULLIF(TRIM(dg.gram_panchayat),''),'') AS gram_panchayat,
                   CASE WHEN NULLIF(TRIM(alm.taluka),'') IS NOT NULL OR NULLIF(TRIM(alm.village),'') IS NOT NULL THEN 'Manual Location Mapping'
                        WHEN COALESCE(lc.source_taluka_review,0)=1 OR COALESCE(lc.source_village_review,0)=1 OR COALESCE(lc.taluka_conflict,0)=1 OR COALESCE(lc.village_conflict,0)=1 THEN 'Multiple / Review'
                        WHEN UPPER(TRIM(COALESCE(a.taluka,''))) NOT IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') OR UPPER(TRIM(COALESCE(a.village,''))) NOT IN ('','NOT MAPPED','NOT AVAILABLE','UNKNOWN') THEN 'Application Register'
                        WHEN NULLIF(TRIM(rl.taluka),'') IS NOT NULL OR NULLIF(TRIM(rl.village),'') IS NOT NULL THEN 'Gram Panchayat Beneficiary Register'
                        WHEN NULLIF(TRIM(bm.taluka),'') IS NOT NULL OR NULLIF(TRIM(bm.village),'') IS NOT NULL THEN 'Beneficiary Master'
                        ELSE 'Not Mapped' END AS location_source,
                   CASE WHEN COALESCE(lc.taluka_conflict,0)=1 AND COALESCE(lc.village_conflict,0)=1 THEN 'Taluka and Village differ across source registers'
                        WHEN COALESCE(lc.taluka_conflict,0)=1 OR COALESCE(lc.source_taluka_review,0)=1 THEN 'Taluka differs across source registers'
                        WHEN COALESCE(lc.village_conflict,0)=1 OR COALESCE(lc.source_village_review,0)=1 THEN 'Village differs across source registers'
                        ELSE '' END AS location_conflict_reason,
                   COALESCE(dpr.dpr_list,'Not in DPR') AS dpr_list,
                   {status_case_sql('a')} AS application_status,
                   COALESCE(n.noc_status,'Pending') AS noc_status,
                   COALESCE(n.received_date,'') AS received_date,
                   COALESCE(n.reference_no,'') AS reference_no,
                   COALESCE(n.remarks,'') AS remarks,
                   COALESCE(n.updated_by,'') AS updated_by,
                   COALESCE(n.updated_at,'') AS updated_at
            FROM all_ids ids
            LEFT JOIN applications a ON a.application_no=ids.application_no
            LEFT JOIN beneficiaries b ON b.application_no=ids.application_no
            LEFT JOIN app_location alm ON alm.application_no=ids.application_no
            LEFT JOIN dpr ON dpr.application_no=ids.application_no
            LEFT JOIN register_locations rl ON rl.application_no=ids.application_no
            LEFT JOIN master_profiles bm ON bm.application_no=ids.application_no
            LEFT JOIN dpr_gp dg ON dg.application_no=ids.application_no
            LEFT JOIN location_conflicts lc ON lc.application_no=ids.application_no
            LEFT JOIN noc_tracking n ON n.application_no=ids.application_no
            ORDER BY taluka, village, ids.application_no
        """
        result = pd.read_sql_query(query, conn)
        # Use the same canonical taluka vocabulary as the mapping and analytics panels.
        if not result.empty:
            # Rejected and Withdrawn remain available through Citizen Status Lookup
            # only. They must not appear in NOC, Taluka/Village or operational lists.
            result = result.loc[~result["application_status"].astype(str).isin(OPERATIONALLY_EXCLUDED_STATUSES)].copy()
            result["taluka"] = result["taluka"].map(canonical_taluka)
            result["location_source"] = result["location_source"].fillna("Not Mapped").astype(str)
        return result.reset_index(drop=True)
    finally:
        try:
            conn.execute("DETACH DATABASE tvreg")
        except sqlite3.Error:
            pass
        conn.close()


def _clean_text(value: object, limit: int = 1000) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.casefold() in {"nan", "none", "<na>"}:
        return ""
    return text[:limit]


def _normalise_status(value: object) -> str | None:
    text = _clean_text(value, 80).casefold()
    compact = "".join(ch for ch in text if ch.isalnum())
    # Negative phrases must be tested before the positive "received" token.
    if compact in {"pending", "nocpending", "notreceived", "nocnotreceived", "no", "प्रलंबित", "बाकी", "नाही", "0", ""} or "notreceived" in compact or "pending" in compact or "प्रलंबित" in compact or "बाकी" in compact:
        return "Pending"
    if compact in {"received", "nocreceived", "yes", "done", "complete", "completed", "प्राप्त", "मिळाले", "होय", "1"} or "received" in compact or "प्राप्त" in compact:
        return "Received"
    return None


def update_noc_records(
    db_path: str | Path,
    updates: Iterable[dict],
    updated_by: str = "OFFICER",
) -> dict:
    """Validate and persist NOC updates with an immutable transition history."""
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    officer = (updated_by or "OFFICER").strip()[:80] or "OFFICER"
    changed = 0
    unchanged = 0
    errors: list[str] = []
    with connect(db_path) as conn:
        for item in updates:
            app_no = str(item.get("application_no", "") or "").strip()
            status = _normalise_status(item.get("noc_status"))
            if not app_no:
                errors.append("Blank Application Number skipped")
                continue
            if status is None:
                errors.append(f"{app_no}: invalid NOC status")
                continue
            exists = conn.execute(
                "SELECT 1 FROM applications WHERE application_no=? UNION SELECT 1 FROM beneficiaries WHERE application_no=? LIMIT 1",
                (app_no, app_no),
            ).fetchone()
            if not exists:
                errors.append(f"{app_no}: Application Number not found")
                continue
            app_status_sql = status_case_sql("a")
            app_status_row = conn.execute(
                f"SELECT ({app_status_sql}) AS current_status FROM applications a WHERE a.application_no=?",
                (app_no,),
            ).fetchone()
            current_status = str(app_status_row["current_status"] or "") if app_status_row else ""
            if current_status in OPERATIONALLY_EXCLUDED_STATUSES:
                errors.append(f"{app_no}: {current_status} applications are excluded from NOC tracking; use Citizen Status Lookup.")
                continue
            old = conn.execute("SELECT * FROM noc_tracking WHERE application_no=?", (app_no,)).fetchone()
            old_status = old["noc_status"] if old else "Pending"
            received_date = _clean_text(item.get("received_date", ""), 40)
            if status == "Received" and not received_date:
                received_date = date.today().isoformat()
            if status == "Pending":
                received_date = ""
            gp = _clean_text(item.get("gram_panchayat", ""), 160)
            ref = _clean_text(item.get("reference_no", ""), 120)
            remarks = _clean_text(item.get("remarks", ""), 1000)
            prior = (
                old_status,
                (old["received_date"] or "") if old else "",
                (old["gram_panchayat"] or "") if old else "",
                (old["reference_no"] or "") if old else "",
                (old["remarks"] or "") if old else "",
            )
            current = (status, received_date, gp, ref, remarks)
            if prior == current:
                unchanged += 1
                continue
            conn.execute(
                """INSERT INTO noc_tracking(application_no,noc_status,received_date,gram_panchayat,reference_no,remarks,updated_by,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(application_no) DO UPDATE SET
                     noc_status=excluded.noc_status, received_date=excluded.received_date,
                     gram_panchayat=excluded.gram_panchayat, reference_no=excluded.reference_no,
                     remarks=excluded.remarks, updated_by=excluded.updated_by, updated_at=excluded.updated_at""",
                (app_no, status, received_date or None, gp, ref, remarks, officer, now, now),
            )
            conn.execute(
                """INSERT INTO noc_status_history(application_no,old_status,new_status,received_date,gram_panchayat,reference_no,remarks,updated_by,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (app_no, old_status, status, received_date or None, gp, ref, remarks, officer, now),
            )
            changed += 1
    return {"changed": changed, "unchanged": unchanged, "errors": errors}


def _column_lookup(df: pd.DataFrame) -> dict[str, str]:
    result = {}
    for col in df.columns:
        key = "".join(ch for ch in str(col).casefold() if ch.isalnum())
        result[key] = col
    return result


def import_noc_status_dataframe(db_path: str | Path, df: pd.DataFrame, updated_by: str = "OFFICER") -> dict:
    """Import individual NOC statuses by Application Number only, never from aggregates."""
    if df is None or df.empty:
        return {"changed": 0, "unchanged": 0, "errors": ["No rows found in uploaded file"], "unmatched": [], "duplicates_collapsed": 0}
    columns = _column_lookup(df)
    app_col = next((columns[k] for k in ("applicationno", "applicationnumber", "applicationid", "applicationnumberid", "अर्जक्रमांक") if k in columns), None)
    status_col = next((columns[k] for k in ("nocstatus", "status", "noc", "नाहरकतस्थिती", "प्रमाणपत्रस्थिती") if k in columns), None)
    if app_col is None or status_col is None:
        return {"changed": 0, "unchanged": 0, "errors": ["Required columns: Application Number and NOC Status"], "unmatched": [], "duplicates_collapsed": 0}
    def pick(*keys):
        return next((columns[k] for k in keys if k in columns), None)
    date_col = pick("receiveddate", "nocreceiveddate", "प्राप्तदिनांक")
    gp_col = pick("grampanchayat", "gpname", "ग्रामपंचायत")
    ref_col = pick("referenceno", "nocreferenceno", "पत्रक्रमांक")
    remarks_col = pick("remarks", "remark", "शेरा")
    known = set(get_noc_records(db_path)["application_no"].astype(str))
    by_app: dict[str, dict] = {}
    unmatched: list[str] = []
    errors: list[str] = []
    conflicts: set[str] = set()
    duplicates_collapsed = 0
    for _, row in df.iterrows():
        app_no = _clean_text(row.get(app_col, ""), 100)
        if not app_no:
            continue
        if app_no not in known:
            if app_no not in unmatched:
                unmatched.append(app_no)
            continue
        item = {
            "application_no": app_no,
            "noc_status": row.get(status_col),
            "received_date": row.get(date_col, "") if date_col else "",
            "gram_panchayat": row.get(gp_col, "") if gp_col else "",
            "reference_no": row.get(ref_col, "") if ref_col else "",
            "remarks": row.get(remarks_col, "") if remarks_col else "",
        }
        if app_no not in by_app:
            by_app[app_no] = item
        else:
            prior = by_app[app_no]
            prior_signature = (_normalise_status(prior["noc_status"]), _clean_text(prior["received_date"]), _clean_text(prior["gram_panchayat"]), _clean_text(prior["reference_no"]), _clean_text(prior["remarks"]))
            new_signature = (_normalise_status(item["noc_status"]), _clean_text(item["received_date"]), _clean_text(item["gram_panchayat"]), _clean_text(item["reference_no"]), _clean_text(item["remarks"]))
            if prior_signature == new_signature:
                duplicates_collapsed += 1
            else:
                conflicts.add(app_no)
    for app_no in sorted(conflicts):
        by_app.pop(app_no, None)
        errors.append(f"{app_no}: conflicting duplicate rows; no change applied for this Application Number")
    result = update_noc_records(db_path, by_app.values(), updated_by)
    result["errors"] = errors + result["errors"]
    result["unmatched"] = unmatched
    result["duplicates_collapsed"] = duplicates_collapsed
    return result


def build_noc_summary(records: pd.DataFrame, by: str) -> pd.DataFrame:
    """Build Received/Pending counts for Taluka, composite Taluka/Village, DPR or record type."""
    if records is None or records.empty:
        cols = ["Taluka", "Village", "Total Records", "NOC Received", "NOC Pending", "Received %"] if by == "Village" else [by, "Total Records", "NOC Received", "NOC Pending", "Received %"]
        return pd.DataFrame(columns=cols)
    work = records.copy()
    if "application_status" in work.columns:
        work = work.loc[~work["application_status"].astype(str).isin(OPERATIONALLY_EXCLUDED_STATUSES)].copy()
    if by == "DPR":
        work = work.assign(_group=work["dpr_list"].fillna("Not in DPR").str.split(", ")).explode("_group")
        group_cols = ["_group"]
        rename_cols = {"_group": "DPR"}
    elif by == "Village":
        group_cols = ["taluka", "village"]
        rename_cols = {"taluka": "Taluka", "village": "Village"}
    elif by == "Gram Panchayat":
        work["gram_panchayat"] = work["gram_panchayat"].fillna("").astype(str).replace("", "Not Mapped")
        group_cols = ["taluka", "village", "gram_panchayat"]
        rename_cols = {"taluka": "Taluka", "village": "Village", "gram_panchayat": "Gram Panchayat"}
    else:
        group_col = by.lower().replace(" ", "_") if by != "Record Type" else "record_type"
        if group_col not in work.columns:
            return pd.DataFrame(columns=[by, "Total Records", "NOC Received", "NOC Pending", "Received %"])
        group_cols = [group_col]
        rename_cols = {group_col: by}
    out = work.groupby(group_cols, dropna=False).agg(
        **{"Total Records": ("application_no", "nunique"),
           "NOC Received": ("noc_status", lambda s: int((s == "Received").sum())),
           "NOC Pending": ("noc_status", lambda s: int((s == "Pending").sum()))}
    ).reset_index().rename(columns=rename_cols)
    out["Received %"] = (out["NOC Received"] / out["Total Records"].replace(0, pd.NA) * 100).fillna(0).round(1)
    if by == "Taluka":
        present = set(out["Taluka"].astype(str))
        zero_rows = [{"Taluka": name, "Total Records": 0, "NOC Received": 0, "NOC Pending": 0, "Received %": 0.0}
                     for name in OFFICIAL_TALUKAS if name not in present]
        if zero_rows:
            out = pd.concat([out, pd.DataFrame(zero_rows)], ignore_index=True)
        out["_official_order"] = out["Taluka"].map({name: i for i, name in enumerate(OFFICIAL_TALUKAS)}).fillna(len(OFFICIAL_TALUKAS))
        return out.sort_values(["_official_order", "Taluka"], kind="stable").drop(columns="_official_order").reset_index(drop=True)
    sort_cols = [c for c in ("Taluka", "Village", "DPR", by) if c in out.columns]
    return out.sort_values(sort_cols, kind="stable").reset_index(drop=True)


def source_abstract_validation() -> tuple[pd.DataFrame, dict]:
    """Show only the nine taluka rows and their calculated sum; omit PDF GRAND TOTAL."""
    df = pd.DataFrame(SOURCE_ABSTRACT)
    sums = {key: int(df[key].sum()) for key in ("PDF Total Beneficiaries", "PDF NOC Received", "PDF NOC Pending")}
    df = pd.concat([df, pd.DataFrame([{"Taluka": "SUM OF TALUKA ROWS", **sums}])], ignore_index=True)
    checks = {
        "taluka_received_plus_pending_gap": sums["PDF Total Beneficiaries"] - sums["PDF NOC Received"] - sums["PDF NOC Pending"],
    }
    return df, checks


def make_noc_template(records: pd.DataFrame) -> pd.DataFrame:
    """Offline update template; all ID rows are present, status is editable."""
    cols = ["application_no", "applicant_name", "record_type", "taluka", "village", "gram_panchayat", "dpr_list", "noc_status", "received_date", "reference_no", "remarks"]
    out = records[[c for c in cols if c in records.columns]].copy()
    out = out.rename(columns={"application_no": "Application Number", "applicant_name": "Applicant / Beneficiary Name", "record_type": "Record Type", "taluka": "Taluka", "village": "Village", "gram_panchayat": "Gram Panchayat", "dpr_list": "DPR", "noc_status": "NOC Status", "received_date": "NOC Received Date", "reference_no": "NOC Reference Number", "remarks": "Remarks"})
    return out
