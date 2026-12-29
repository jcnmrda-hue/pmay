from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from master_engine import ensure_master_schema, prepare_cpsms_profile, rebuild_master, upsert_profile_row, build_application_identity_index, protect_aadhaar, sync_payment_sheet_aadhaar_to_master
from status_rules import resolve_application_status

ANNEXURE_DPR_MAP = {
    "5A27770527010645": "1",
    "5A27770527011120": "2",
    "5A27770527012616": "3",
    "5A27770527013277": "4",
    "5A27770527013893": "5",
    "5A27770527014293": "6",
    "5A27770527015416": "7",
    "5A27770527016633": "8",
}



APP_FIELDS = [
    "mission_component", "applicant_name", "father_name", "category", "gender",
    "religion", "marital_status", "household_income", "age", "mobile_no",
    "special_focus_group", "ward_no", "state_constituency",
    "parliamentary_constituency", "address", "application_status_raw",
    "submission_date", "verification_date", "rejected_date", "rejected_reason",
    "pwd_category", "vertical", "taluka", "village",
]

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS applications (
    application_no TEXT PRIMARY KEY,
    mission_component TEXT, applicant_name TEXT, father_name TEXT, category TEXT,
    gender TEXT, religion TEXT, marital_status TEXT, household_income TEXT, age TEXT,
    mobile_no TEXT, special_focus_group TEXT, ward_no TEXT,
    state_constituency TEXT, parliamentary_constituency TEXT, address TEXT,
    application_status_raw TEXT, submission_date TEXT, verification_date TEXT,
    rejected_date TEXT, rejected_reason TEXT, pwd_category TEXT, vertical TEXT,
    taluka TEXT, village TEXT,
    in_received INTEGER NOT NULL DEFAULT 0,
    in_verified INTEGER NOT NULL DEFAULT 0,
    in_pending INTEGER NOT NULL DEFAULT 0,
    in_rejected INTEGER NOT NULL DEFAULT 0,
    in_withdrawn INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS beneficiaries (
    application_no TEXT PRIMARY KEY,
    state_name TEXT, district_name TEXT, city_name TEXT, annexure_id TEXT,
    name TEXT, father_name TEXT, gender TEXT, category TEXT, marital_status TEXT,
    mobile_no TEXT, ward_code TEXT, ben_image TEXT, latitude TEXT, longitude TEXT,
    property_address TEXT, is_duplicate TEXT, created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS beneficiary_dpr (
    application_no TEXT NOT NULL, dpr_no TEXT NOT NULL, source_file TEXT,
    PRIMARY KEY(application_no, dpr_no)
);
CREATE TABLE IF NOT EXISTS geo_tags (
    geo_id TEXT PRIMARY KEY, application_no TEXT NOT NULL, dpr_no TEXT,
    name TEXT, father_name TEXT, construction_stage TEXT,
    construction_site_address TEXT, mobile_no TEXT,
    latitude1 TEXT, longitude1 TEXT, latitude2 TEXT, longitude2 TEXT,
    remarks TEXT, geo_tagger_name TEXT, geo_tagger_mobile_no TEXT,
    geotagged_date TEXT, action_date TEXT, action_by TEXT, flag TEXT,
    source_file TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
-- Application-level geotag list is separate from construction-stage event rows.
CREATE TABLE IF NOT EXISTS application_geo_tags (
    application_no TEXT PRIMARY KEY, city TEXT, applicant_name TEXT,
    mission_component TEXT, verified_by TEXT, verified_date TEXT,
    latitude TEXT, longitude TEXT, construction_site_address TEXT,
    coordinate_status TEXT NOT NULL DEFAULT 'MISSING_OR_INVALID',
    source_file TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
-- Aggregate portal summaries are stored as source snapshots for reconciliation,
-- never mixed into the beneficiary or payment transaction tables.
CREATE TABLE IF NOT EXISTS source_reference_reports (
    report_type TEXT NOT NULL, record_key TEXT NOT NULL, record_json TEXT NOT NULL,
    source_file TEXT NOT NULL, source_row INTEGER, imported_at TEXT NOT NULL,
    PRIMARY KEY(report_type, record_key)
);
CREATE TABLE IF NOT EXISTS pii_access_log (
    access_id INTEGER PRIMARY KEY AUTOINCREMENT,
    accessed_at TEXT NOT NULL,
    operator_label TEXT NOT NULL DEFAULT 'OFFICER',
    action TEXT NOT NULL,
    application_no TEXT,
    note TEXT
);
CREATE TABLE IF NOT EXISTS import_batches (
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name TEXT NOT NULL, source_type TEXT NOT NULL,
    imported_at TEXT NOT NULL, total_rows INTEGER NOT NULL DEFAULT 0,
    inserted_rows INTEGER NOT NULL DEFAULT 0, updated_rows INTEGER NOT NULL DEFAULT 0,
    unchanged_rows INTEGER NOT NULL DEFAULT 0, error_rows INTEGER NOT NULL DEFAULT 0,
    skipped_rows INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'Completed', notes TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL, application_no TEXT,
    table_name TEXT NOT NULL, action TEXT NOT NULL,
    change_json TEXT, created_at TEXT NOT NULL,
    FOREIGN KEY(batch_id) REFERENCES import_batches(batch_id)
);
CREATE TABLE IF NOT EXISTS data_issues (
    issue_id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_no TEXT NOT NULL, issue_type TEXT NOT NULL,
    description TEXT NOT NULL, first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL, resolved INTEGER NOT NULL DEFAULT 0,
    UNIQUE(application_no, issue_type)
);
CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY, application_no TEXT NOT NULL,
    installment TEXT, amount TEXT, payment_status TEXT, payment_date TEXT,
    transaction_id TEXT, bank_reference TEXT, remarks TEXT, source_file TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
-- CPSMS payment files supplied for BLC processing do not contain PMAY Application
-- Number, transaction date or UTR. Keep them in a separate table instead of
-- inventing an Application Number link. Aadhaar / bank-account fields are
-- intentionally not stored.
CREATE TABLE IF NOT EXISTS cpsms_payment_records (
    payment_record_id TEXT PRIMARY KEY,
    cpsms_beneficiary_code TEXT NOT NULL,
    application_no TEXT,
    dpr_no TEXT,
    payment_date TEXT,
    transaction_reference TEXT,
    scheme_specific_id TEXT,
    beneficiary_name TEXT,
    beneficiary_name_bank TEXT,
    father_husband_name TEXT,
    category TEXT,
    district TEXT,
    address_line_1 TEXT,
    address_line_2 TEXT,
    purpose TEXT,
    centre_share_amount REAL NOT NULL DEFAULT 0,
    state_share_amount REAL NOT NULL DEFAULT 0,
    total_amount REAL NOT NULL DEFAULT 0,
    component_code TEXT,
    beneficiary_type TEXT,
    status_group TEXT NOT NULL,
    payment_status_raw TEXT,
    source_file TEXT,
    source_sheet TEXT,
    source_row INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payment_sheet_register (
    register_row_id TEXT PRIMARY KEY,
    cpsms_beneficiary_code TEXT NOT NULL,
    application_no TEXT,
    dpr_no TEXT,
    scheme_specific_id TEXT,
    beneficiary_name TEXT,
    father_husband_name TEXT,
    category TEXT,
    district TEXT,
    address_line_1 TEXT,
    address_line_2 TEXT,
    address_line_3 TEXT,
    purpose TEXT,
    centre_share_amount REAL,
    state_share_amount REAL,
    total_amount REAL,
    payment_from_date TEXT,
    payment_to_date TEXT,
    component_code TEXT,
    beneficiary_type TEXT,
    quality_status TEXT NOT NULL,
    identity_review_status TEXT NOT NULL DEFAULT 'PENDING_CROSS_CHECK',
    aadhaar_ciphertext TEXT,
    aadhaar_last4 TEXT,
    aadhaar_fingerprint TEXT,
    aadhaar_conflict INTEGER NOT NULL DEFAULT 0,
    source_file TEXT,
    source_row INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_payment_sheet_code ON payment_sheet_register(cpsms_beneficiary_code);
CREATE INDEX IF NOT EXISTS idx_payment_sheet_app ON payment_sheet_register(application_no);
CREATE INDEX IF NOT EXISTS idx_payment_sheet_quality ON payment_sheet_register(quality_status);
CREATE INDEX IF NOT EXISTS idx_cpsms_code ON cpsms_payment_records(cpsms_beneficiary_code);
CREATE INDEX IF NOT EXISTS idx_cpsms_status ON cpsms_payment_records(status_group);
CREATE INDEX IF NOT EXISTS idx_cpsms_category ON cpsms_payment_records(category);
CREATE TABLE IF NOT EXISTS fund_transactions (
    transaction_id TEXT PRIMARY KEY,
    transaction_type TEXT NOT NULL CHECK(transaction_type IN ('RECEIPT','DISBURSEMENT')),
    transaction_date TEXT NOT NULL,
    amount REAL NOT NULL DEFAULT 0,
    application_no TEXT,
    dpr_no TEXT,
    installment TEXT,
    transaction_status TEXT NOT NULL,
    reference_no TEXT,
    funding_source TEXT,
    sanction_order TEXT,
    remarks TEXT,
    source_file TEXT,
    created_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fund_settings (
    setting_key TEXT PRIMARY KEY,
    setting_value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fund_type_date ON fund_transactions(transaction_type, transaction_date);
CREATE INDEX IF NOT EXISTS idx_fund_application ON fund_transactions(application_no);
CREATE INDEX IF NOT EXISTS idx_fund_dpr ON fund_transactions(dpr_no);
CREATE TABLE IF NOT EXISTS field_images (
    image_id TEXT PRIMARY KEY, application_no TEXT NOT NULL, dpr_no TEXT,
    construction_stage TEXT, caption TEXT, original_filename TEXT NOT NULL,
    stored_path TEXT NOT NULL, mime_type TEXT NOT NULL, file_size INTEGER NOT NULL,
    uploaded_by TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_field_images_app ON field_images(application_no);
CREATE INDEX IF NOT EXISTS idx_field_images_dpr ON field_images(dpr_no);
CREATE INDEX IF NOT EXISTS idx_apps_status ON applications(in_verified, in_pending, in_rejected, in_withdrawn);
CREATE INDEX IF NOT EXISTS idx_apps_name ON applications(applicant_name);
CREATE INDEX IF NOT EXISTS idx_ben_dpr ON beneficiary_dpr(dpr_no);
CREATE INDEX IF NOT EXISTS idx_geo_app ON geo_tags(application_no);
CREATE INDEX IF NOT EXISTS idx_geo_dpr ON geo_tags(dpr_no);
CREATE INDEX IF NOT EXISTS idx_app_geo_status ON application_geo_tags(coordinate_status);
"""


def now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class _ClosingSQLiteConnection(sqlite3.Connection):
    """Commit/rollback on context exit and always release the file handle."""
    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=30, factory=_ClosingSQLiteConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: str | Path) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)
        ensure_master_schema(conn)
        # Safe forward migrations for an existing local prototype database.
        existing = {row[1] for row in conn.execute("PRAGMA table_info(cpsms_payment_records)").fetchall()}
        for column, definition in {
            "application_no": "TEXT", "dpr_no": "TEXT", "payment_date": "TEXT", "transaction_reference": "TEXT",
        }.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE cpsms_payment_records ADD COLUMN {column} {definition}")
        payment_sheet_columns = {row[1] for row in conn.execute("PRAGMA table_info(payment_sheet_register)").fetchall()}
        if "identity_review_status" not in payment_sheet_columns:
            conn.execute("ALTER TABLE payment_sheet_register ADD COLUMN identity_review_status TEXT NOT NULL DEFAULT 'PENDING_CROSS_CHECK'")
        for column, definition in {
            "aadhaar_ciphertext": "TEXT", "aadhaar_last4": "TEXT",
            "aadhaar_fingerprint": "TEXT", "aadhaar_conflict": "INTEGER NOT NULL DEFAULT 0",
        }.items():
            if column not in payment_sheet_columns:
                conn.execute(f"ALTER TABLE payment_sheet_register ADD COLUMN {column} {definition}")
        # One-time safe cleanup for duplicate construction-stage events. Once the
        # unique natural-key index exists, do not rescan/rewrite the full Geo-tag
        # register on every Streamlit rerun or every server restart.
        has_geo_identity_index = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='index' AND name='ux_geo_natural_event'"
        ).fetchone()
        if not has_geo_identity_index:
            _deduplicate_geo_tags(conn)
            conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS ux_geo_natural_event
                ON geo_tags(application_no, COALESCE(construction_stage,''),
                            COALESCE(geotagged_date,''), COALESCE(action_date,''))""")

        # Read-path indexes for the high-frequency joined status / operational
        # dashboards. These are created once and avoid repeated full scans during
        # application drill-down, NOC, DPR, Geo-tag and payment summaries.
        conn.executescript("""
            CREATE INDEX IF NOT EXISTS idx_ben_dpr_app_dpr ON beneficiary_dpr(application_no,dpr_no);
            CREATE INDEX IF NOT EXISTS idx_app_geo_app_status ON application_geo_tags(application_no,coordinate_status);
            CREATE INDEX IF NOT EXISTS idx_geo_app_flag_stage ON geo_tags(application_no,flag,construction_stage);
            CREATE INDEX IF NOT EXISTS idx_payments_app_status ON payments(application_no,payment_status);
            CREATE INDEX IF NOT EXISTS idx_cpsms_app_status ON cpsms_payment_records(application_no,status_group);
            CREATE INDEX IF NOT EXISTS idx_payment_sheet_app_identity ON payment_sheet_register(application_no,identity_review_status);
        """)
        import_batch_columns = {row[1] for row in conn.execute("PRAGMA table_info(import_batches)").fetchall()}
        if "skipped_rows" not in import_batch_columns:
            conn.execute("ALTER TABLE import_batches ADD COLUMN skipped_rows INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            "INSERT INTO fund_settings(setting_key,setting_value,updated_at) VALUES('assistance_per_beneficiary','250000',?) ON CONFLICT(setting_key) DO NOTHING",
            (now_text(),),
        )
        # User-confirmed cumulative fund receipt opening entry. A fixed ID allows
        # the dashboard form to UPDATE this single cumulative figure instead of
        # adding the same ₹35.91 Cr amount repeatedly as new receipts.
        ts = now_text()
        conn.execute(
            """INSERT OR IGNORE INTO fund_transactions(
                transaction_id,transaction_type,transaction_date,amount,application_no,dpr_no,installment,
                transaction_status,reference_no,funding_source,sanction_order,remarks,source_file,created_by,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                'MANUAL-CUMULATIVE-RECEIPT','RECEIPT',datetime.now().date().isoformat(),359100000.0,'','','',
                'Received','MANUAL-CUMULATIVE-RECEIPT','Manual aggregate entry (user confirmed)','',
                'Cumulative government fund received amount of ₹35.91 Crore as informed by the NMRDA operator. '
                'This is an opening cumulative figure; update this same record when the cumulative total changes. '
                'Do not enter the same cumulative amount again as a separate receipt.',
                'Manual Opening Fund Receipt','Manual Entry',ts,ts
            )
        )
        # Importers rebuild Master after each successful source import. At startup,
        # rebuild only when Master is absent/incomplete; rebuilding 9k+ profiles on
        # every Streamlit script rerun was a major source of UI latency.
        master_missing = int(conn.execute("""
            SELECT COUNT(*)
            FROM applications a
            LEFT JOIN beneficiary_master m ON m.master_id=('APP:' || a.application_no)
            WHERE m.master_id IS NULL
        """).fetchone()[0])
        master_total = int(conn.execute("SELECT COUNT(*) FROM beneficiary_master").fetchone()[0])
        if master_total == 0 or master_missing:
            rebuild_master(conn, db_path)
        # Legacy v9.4/v9.5 overlap flags are resolved into one canonical status.
        # Keep the original source flags and audit history; close the old warning queue.
        conn.execute(
            "UPDATE data_issues SET resolved=1, last_seen=? WHERE issue_type='STATUS_CONFLICT' AND resolved=0",
            (now_text(),),
        )


def _deduplicate_geo_tags(conn: sqlite3.Connection) -> int:
    """Merge legacy duplicate stage events without losing nonblank source fields."""
    rows = conn.execute("SELECT * FROM geo_tags ORDER BY updated_at DESC, created_at DESC").fetchall()
    groups: dict[tuple[str, str, str, str], list[sqlite3.Row]] = {}
    for row in rows:
        key = (clean(row["application_no"]), clean(row["construction_stage"]),
               clean(row["geotagged_date"]), clean(row["action_date"]))
        groups.setdefault(key, []).append(row)
    removed = 0
    merge_fields = [
        "dpr_no", "name", "father_name", "construction_site_address", "mobile_no",
        "latitude1", "longitude1", "latitude2", "longitude2", "remarks",
        "geo_tagger_name", "geo_tagger_mobile_no", "action_by", "flag", "source_file",
    ]
    for group in groups.values():
        if len(group) < 2:
            continue
        def score(r: sqlite3.Row) -> tuple[int, str, str]:
            completeness = sum(1 for field in merge_fields if clean(r[field]))
            return completeness, clean(r["updated_at"]), clean(r["created_at"])
        canonical = max(group, key=score)
        merged = {field: clean(canonical[field]) for field in merge_fields}
        for other in sorted(group, key=score, reverse=True):
            for field in merge_fields:
                if not merged[field] and clean(other[field]):
                    merged[field] = clean(other[field])
        assignments = ",".join(f"{field}=?" for field in merge_fields)
        conn.execute(f"UPDATE geo_tags SET {assignments},updated_at=? WHERE geo_id=?",
                     [merged[f] for f in merge_fields] + [now_text(), canonical["geo_id"]])
        duplicate_ids = [r["geo_id"] for r in group if r["geo_id"] != canonical["geo_id"]]
        if duplicate_ids:
            marks = ",".join("?" for _ in duplicate_ids)
            conn.execute(f"DELETE FROM geo_tags WHERE geo_id IN ({marks})", duplicate_ids)
            removed += len(duplicate_ids)
    return removed


def norm_key(value: Any) -> str:
    return "".join(ch for ch in str(value or "").strip().casefold() if ch.isalnum() or unicodedata.category(ch).startswith("M"))


def clean(value: Any) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass
    s = str(value).strip()
    if s.lower() in {"nan", "none", "nat", "<na>"}:
        return ""
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    return s


def col_map(df: pd.DataFrame) -> dict[str, str]:
    return {norm_key(c): str(c) for c in df.columns}


def getv(row: pd.Series, cmap: dict[str, str], *aliases: str) -> str:
    for alias in aliases:
        col = cmap.get(norm_key(alias))
        if col is not None:
            val = clean(row.get(col, ""))
            if val:
                return val
    return ""


def infer_dpr(file_name: str, sheet_name: str = "") -> str:
    text = f"{file_name} {sheet_name}"
    m = re.search(r"\bDPR\s*[-_ ]?\s*(\d+)\b", text, flags=re.I)
    return m.group(1) if m else ""


def infer_row_dpr(row: pd.Series, cmap: dict[str, str], fallback: str = "") -> str:
    annexure = getv(row, cmap, "Annexure ID", "Annexure_Id", "AnnexureId").strip()
    return ANNEXURE_DPR_MAP.get(annexure, fallback)


def _source_row_number(row: pd.Series, cmap: dict[str, str]) -> int | None:
    raw = getv(row, cmap, "S.No.", "S No", "SrNo", "Sr. No.", "Serial No", "Serial Number", "Row No")
    if raw:
        try:
            return int(float(raw))
        except (TypeError, ValueError):
            pass
    try:
        return int(row.name) + 2
    except Exception:
        return None


def classify_dataframe(df: pd.DataFrame, file_name: str = "", sheet_name: str = "") -> str:
    """Classify PMAY exports by source-specific structure before generic profile columns.

    PMAY status exports often include mobile/address fields; those must remain status
    exports, not be mistaken for optional beneficiary-profile workbooks.
    Geo-tag reports may contain the words Approved/Rejected/Pending in their title,
    so the explicit Geo-tag marker takes precedence over those status words.
    """
    keys = set(norm_key(c) for c in df.columns)
    low = f"{file_name} {sheet_name}".casefold()

    if "project summary" in low or ("annexureid" in keys and "totaldus" in keys and "centralassistance" in keys):
        return "project_summary"
    if "annexure_generated" in low or "annexure generated" in low or "totalannexureattached" in keys:
        return "annexure_summary"
    if "special focus" in low or "special_focus" in low or ("totalapplication" in keys and "pmsvanidhi" in keys):
        return "special_focus_summary"

    has_app_id = bool(keys & {
        "applicationno", "applicationnumber", "beneficiaryapplicationno",
        "beneficiaryapplicationnumber", "pmayapplicationno", "applicationid",
        "अर्जक्रमांक", "अर्जनंबर"
    })
    has_aadhaar = bool(keys & {
        "aadhaarnumber", "aadharnumber", "aadhaarno", "aadharno", "uidnumber", "uid",
        "आधारक्रमांक", "आधारनंबर", "आधारनं", "आधार"
    })
    has_mobile = bool(keys & {
        "mobileno", "mobilenumber", "mobile", "phonenumber", "मोबाईलक्रमांक",
        "मोबाईलनं", "दूरध्वनीक्रमांक"
    })
    has_village = bool(keys & {"village", "villagename", "गाव", "गावाचेनाव", "ग्रामगाव"})
    has_taluka = bool(keys & {"taluka", "talukaname", "tehsil", "block", "तालुका"})
    is_beneficiary_export = bool(keys & {"annexureid", "wardcode", "benimage"})

    # 1) CPSMS payment sources. The generic PAYMENT SHEET is an amount register,
    # not a category-wise completed-payment list: it contains no payment status,
    # UTR or transaction date and must never be counted as confirmed expenditure.
    if "cpsmsbeneficiarycode" in keys and ("totalamount" in keys or "centresharepaymentamount" in keys):
        if "payment sheet" in low or "payment_sheet" in low:
            return "payment_sheet_register"
        return "cpsms_payments"
    if "cpsmsbeneficiarycode" in keys and has_app_id:
        return "cpsms_payment_mapping"

    # 2) Geo-tag exports must be recognised before a filename's embedded
    #    Approved_Rejected_Pending wording is considered.
    app_geo_marker = any(token in low for token in (
        "applications_geo_tagged", "application_geo_tagged", "application geotag",
        "application_geotag", "application geo tag", "geotagging register",
        "geotagging excel", "geotagging data", "geo_tagged"
    )) or ("geotagging" in low and "construction" not in low)
    app_geo_fields = bool(keys & {"latitude", "lat", "longitude", "long"}) and not bool(
        keys & {"constructionstage", "geotaggeddate", "latitude1", "longitude1"}
    )
    if has_app_id and app_geo_fields and (app_geo_marker or ("verifiedby" in keys and "verifieddate" in keys)):
        return "application_geo_tagged"

    geo_marker = "geo-tag" in low or "geotag" in low or "geo_tagged" in low or "जिओटॅग" in low
    has_geo_fields = bool(keys & {
        "constructionstage", "geotaggeddate", "latitude1", "longitude1",
        "geotaggername", "geotaggermobileno"
    })
    if has_geo_fields and (has_app_id or geo_marker):
        return "geo_tagging"
    if geo_marker and bool(keys & {"flag", "status", "applicationno", "applicationnumber"}):
        return "geo_tagging"

    # 3) Explicit PMAY status exports. This check deliberately precedes the
    #    generic beneficiary-profile check (status files also carry mobile/address).
    if has_app_id:
        if "withdrawn" in low or "withdrawal" in low:
            return "withdrawn"
        if "rejected" in low or "नामंजूर" in low:
            return "rejected"
        if "pending" in low or "प्रलंबित" in low:
            return "pending"
        if "verified" in low or "verification" in low or "पडताळणी" in low:
            return "verified"
        if "received" in low or "application received" in low:
            return "received"
        if "rejectedreason" in keys or "rejecteddate" in keys:
            return "rejected"
        if "verificationdate" in keys:
            return "verified"

    # 5) A true profile workbook has a reliable PMAY application key and at least
    #    one profile-only field (Aadhaar, mobile, village/taluka/district/address).
    profile_fields = has_aadhaar or has_mobile or has_village or has_taluka or bool(keys & {
        "district", "districtname", "state", "statename", "address", "fulladdress",
        "constructionsiteaddress", "wardno", "wardcode"
    })
    if has_app_id and profile_fields and not is_beneficiary_export:
        return "beneficiary_profile"

    # 6) DPR beneficiary master, instalment payments and remaining status layouts.
    if has_app_id and is_beneficiary_export:
        return "beneficiaries"
    if has_app_id and ("paymentstatus" in keys or "transactionid" in keys or "installment" in keys or "installmentno" in keys or ("payment" in low and "amount" in keys)):
        return "payments"
    if has_app_id and ("applicationstatus" in keys or "applicantname" in keys or "name" in keys):
        return "received"
    if has_app_id and ("name" in keys or "fathername" in keys):
        return "application_status_unknown"
    return "unknown"


def read_upload(filename: str, payload: bytes) -> list[tuple[str, pd.DataFrame]]:
    """Read PMAY HTML-exported .xls, native Excel .xls, and .xlsx files."""
    if not payload:
        raise ValueError("The uploaded file is empty.")
    # PMAY exports observed in the supplied sample are HTML tables saved with .xls extension.
    head = payload[:4096].lower()
    if b"<table" in head or b"<html" in head or b"<!doctype html" in head:
        text = payload.decode("utf-8", errors="replace")
        tables = pd.read_html(io.StringIO(text), keep_default_na=False)
        if not tables:
            raise ValueError("No HTML table was found in this file.")
        # Choose the largest data table; portal exports often have a one-row title table first.
        df = max(tables, key=lambda x: (len(x), len(x.columns))).copy()
        df.columns = [str(c).strip() for c in df.columns]
        return [("Table1", df)]
    # Some PMAY portal exports use tab-delimited text with an .xls extension.
    # Parse these as text rather than passing them to xlrd (which expects BIFF).
    # This includes the current PAYMENT SHEET-2318 export and protects future
    # tab-separated status/beneficiary files with the same portal convention.
    if Path(filename).suffix.lower() == ".xls":
        first_line = payload.splitlines()[0] if payload.splitlines() else b""
        if b"\t" in first_line and len(first_line.split(b"\t")) >= 3:
            df = pd.read_csv(io.BytesIO(payload), sep="\t", dtype=str, keep_default_na=False, encoding="utf-8-sig")
            df.columns = [str(c).strip() for c in df.columns]
            return [("TabDelimited", df)]
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        df = pd.read_csv(io.BytesIO(payload), dtype=str, keep_default_na=False)
        return [("CSV", df)]
    try:
        if suffix == ".xls":
            # Native BIFF .xls needs xlrd; it is included in requirements.txt.
            df = pd.read_excel(io.BytesIO(payload), dtype=str, keep_default_na=False, engine="xlrd")
            return [("Sheet1", df)]
        sheets = pd.read_excel(io.BytesIO(payload), sheet_name=None, dtype=str, keep_default_na=False)
        return [(str(name), df) for name, df in sheets.items()]
    except Exception as exc:
        raise ValueError(f"Could not read {filename}: {exc}") from exc


SNAPSHOT_SOURCE_TYPES = {
    "received", "verified", "pending", "rejected", "withdrawn",
    "payment_sheet_register", "project_summary", "annexure_summary", "special_focus_summary",
}


def preflight_uploads(upload_files: list[tuple[str, bytes]]) -> dict[str, Any]:
    """Deduplicate identical payloads and detect competing status snapshots before import."""
    accepted: list[tuple[str, bytes, str]] = []
    duplicates: list[dict[str, str]] = []
    read_errors: list[dict[str, str]] = []
    status_files: dict[str, dict[str, str]] = {}
    seen_payloads: dict[str, str] = {}
    for filename, payload in upload_files:
        digest = hashlib.sha256(payload).hexdigest()
        if digest in seen_payloads:
            duplicates.append({"file_name": filename, "duplicate_of": seen_payloads[digest]})
            continue
        seen_payloads[digest] = filename
        accepted.append((filename, payload, digest))
        try:
            frames = read_upload(filename, payload)
            for sheet_name, frame in frames:
                source = classify_dataframe(frame, filename, sheet_name)
                if source == "application_status_unknown":
                    source = "pending"
                if source in SNAPSHOT_SOURCE_TYPES:
                    status_files.setdefault(source, {})[digest] = filename
        except Exception as exc:
            # The normal importer will display the detailed read error; no source
            # classification is possible during preflight.
            read_errors.append({"file_name": filename, "error": str(exc)})
    conflicts = {
        source: sorted(names.values())
        for source, names in status_files.items() if len(names) > 1
    }
    return {"files": accepted, "duplicates": duplicates, "conflicts": conflicts, "read_errors": read_errors}


def resolve_preflight_files(preflight: dict[str, Any], selected_snapshots: dict[str, str]) -> list[tuple[str, bytes, str]]:
    """Keep all non-conflicting files and exactly one user-selected snapshot per conflict group."""
    excluded: set[str] = set()
    for source, names in (preflight.get("conflicts") or {}).items():
        chosen = selected_snapshots.get(source, "")
        if chosen not in names:
            raise ValueError(f"Select exactly one {source} snapshot before importing.")
        excluded.update(name for name in names if name != chosen)
    return [item for item in preflight.get("files", []) if item[0] not in excluded]


def _insert_batch(conn: sqlite3.Connection, file_name: str, source_type: str, total: int) -> int:
    cur = conn.execute(
        "INSERT INTO import_batches(file_name,source_type,imported_at,total_rows,status) VALUES(?,?,?,?,?)",
        (file_name, source_type, now_text(), total, "Processing"),
    )
    return int(cur.lastrowid)


def _audit(conn: sqlite3.Connection, batch_id: int, app_no: str, table: str,
           action: str, changes: dict[str, Any] | None) -> None:
    conn.execute(
        "INSERT INTO audit_log(batch_id,application_no,table_name,action,change_json,created_at) VALUES(?,?,?,?,?,?)",
        (batch_id, app_no, table, action, json.dumps(changes or {}, ensure_ascii=False), now_text()),
    )


def _ensure_app(conn: sqlite3.Connection, app_no: str, batch_id: int) -> bool:
    cur = conn.execute("SELECT application_no FROM applications WHERE application_no=?", (app_no,))
    if cur.fetchone():
        return False
    ts = now_text()
    conn.execute("INSERT INTO applications(application_no,created_at,updated_at) VALUES(?,?,?)", (app_no, ts, ts))
    _audit(conn, batch_id, app_no, "applications", "INSERT_PLACEHOLDER", {})
    return True


def _upsert_application(conn: sqlite3.Connection, row: pd.Series, cmap: dict[str, str],
                        source_type: str, batch_id: int) -> str:
    app_no = getv(row, cmap, "Application_No", "Application No", "Application Number", "अर्ज क्रमांक", "अर्ज नंबर")
    if not app_no:
        return "skipped"
    fields = {
        "mission_component": getv(row, cmap, "Mission_Component", "Mission Component"),
        "applicant_name": getv(row, cmap, "Applicant_Name", "Applicant Name", "Name", "अर्जदाराचे नाव", "लाभार्थ्याचे नाव", "नाव"),
        "father_name": getv(row, cmap, "Father_Name", "Father Name", "FatherName", "वडिलांचे नाव", "पतीचे नाव"),
        "category": getv(row, cmap, "Category", "प्रवर्ग", "जात प्रवर्ग"),
        "gender": getv(row, cmap, "Gender", "लिंग"),
        "religion": getv(row, cmap, "Religion", "धर्म"),
        "marital_status": getv(row, cmap, "Marital_Status", "Marital Status", "वैवाहिक स्थिती"),
        "household_income": getv(row, cmap, "Household_Income", "Household Income", "कुटुंबाचे उत्पन्न"),
        "age": getv(row, cmap, "Age", "वय"),
        "mobile_no": getv(row, cmap, "Mobile_No", "Mobile No", "MobileNo", "Mobile Number", "मोबाईल क्रमांक", "मोबाईल नं", "दूरध्वनी क्रमांक"),
        "special_focus_group": getv(row, cmap, "Special_Focus_Group", "Special Focus Group"),
        "ward_no": getv(row, cmap, "Ward_No", "Ward No", "Ward_Code", "Ward Code", "वॉर्ड क्रमांक", "प्रभाग क्रमांक"),
        "state_constituency": getv(row, cmap, "State_Constituency", "State Constituency"),
        "parliamentary_constituency": getv(row, cmap, "Parliamentary_Constituency", "Parliamentary Constituency"),
        "address": getv(row, cmap, "Address", "Construction_Site_Address", "Construction Site Address", "Property Address", "पत्ता", "मालमत्तेचा पत्ता"),
        "application_status_raw": getv(row, cmap, "Application_Status", "Application Status", "अर्ज स्थिती"),
        "submission_date": getv(row, cmap, "Application_Submission_Date", "Application Submission Date", "अर्ज दिनांक", "अर्ज सादर दिनांक"),
        "verification_date": getv(row, cmap, "Verification_Date", "Verification Date", "पडताळणी दिनांक"),
        "rejected_date": getv(row, cmap, "Rejected_Date", "Rejected Date"),
        "rejected_reason": getv(row, cmap, "Rejected_Reason", "Rejected Reason", "नामंजूर कारण"),
        "pwd_category": getv(row, cmap, "Pwd_Category", "PWD Category"),
        "vertical": getv(row, cmap, "Vertical"),
    }
    cur = conn.execute("SELECT * FROM applications WHERE application_no=?", (app_no,))
    existing = cur.fetchone()
    is_new = existing is None
    ts = now_text()
    changes: dict[str, dict[str, str]] = {}
    if is_new:
        conn.execute("INSERT INTO applications(application_no,created_at,updated_at) VALUES(?,?,?)", (app_no, ts, ts))
        existing_values = {}
    else:
        existing_values = dict(existing)
    # Received export is the preferred base profile source. Once it exists, later
    # status-only exports must not replace richer profile values (e.g. full
    # "Beneficiary Led Construction" with "BLC", or "Male" with "Male/Marathi").
    profile_fields = {
        "mission_component", "applicant_name", "father_name", "category", "gender",
        "religion", "marital_status", "household_income", "age", "mobile_no",
        "special_focus_group", "address", "submission_date",
    }
    received_already_imported = bool(existing_values.get("in_received", 0)) if not is_new else False
    for field, new_value in fields.items():
        if not new_value:
            continue  # Do not erase good existing data with blank export cells.
        old_value = clean(existing_values.get(field, ""))
        if source_type != "received" and received_already_imported and field in profile_fields:
            continue
        if old_value != new_value:
            changes[field] = {"old": old_value, "new": new_value}
            conn.execute(f"UPDATE applications SET {field}=? WHERE application_no=?", (new_value, app_no))
    flag_field = {
        "received": "in_received", "verified": "in_verified", "pending": "in_pending",
        "rejected": "in_rejected", "withdrawn": "in_withdrawn",
    }.get(source_type)
    if flag_field:
        old_flag = int(existing_values.get(flag_field, 0) or 0) if not is_new else 0
        if old_flag != 1:
            conn.execute(f"UPDATE applications SET {flag_field}=1 WHERE application_no=?", (app_no,))
            changes[flag_field] = {"old": str(old_flag), "new": "1"}
    conn.execute("UPDATE applications SET updated_at=? WHERE application_no=?", (ts, app_no))
    if is_new:
        _audit(conn, batch_id, app_no, "applications", "INSERT", changes)
        return "inserted"
    if changes:
        _audit(conn, batch_id, app_no, "applications", "UPDATE", changes)
        return "updated"
    return "unchanged"


def _upsert_beneficiary(conn: sqlite3.Connection, row: pd.Series, cmap: dict[str, str],
                        dpr_no: str, file_name: str, batch_id: int) -> str:
    app_no = getv(row, cmap, "Application No", "Application_No", "Application Number", "अर्ज क्रमांक", "अर्ज नंबर")
    if not app_no:
        return "skipped"
    _ensure_app(conn, app_no, batch_id)
    row_dpr_no = infer_row_dpr(row, cmap, dpr_no)
    data = {
        "state_name": getv(row, cmap, "State Name"),
        "district_name": getv(row, cmap, "District Name"),
        "city_name": getv(row, cmap, "City Name"),
        "annexure_id": getv(row, cmap, "Annexure ID"),
        "name": getv(row, cmap, "Name", "Applicant Name", "अर्जदाराचे नाव", "लाभार्थ्याचे नाव", "नाव"),
        "father_name": getv(row, cmap, "Father Name", "FatherName", "वडिलांचे नाव", "पतीचे नाव"),
        "gender": getv(row, cmap, "Gender", "लिंग"),
        "category": getv(row, cmap, "Category", "प्रवर्ग", "जात प्रवर्ग"),
        "marital_status": getv(row, cmap, "Marital Status"),
        "mobile_no": getv(row, cmap, "Mobile No", "Mobile_No", "MobileNo", "Mobile Number", "मोबाईल क्रमांक", "मोबाईल नं"),
        "ward_code": getv(row, cmap, "Ward_Code", "Ward Code", "Ward No"),
        "ben_image": getv(row, cmap, "Ben_image", "Ben Image"),
        "latitude": getv(row, cmap, "lat", "Latitude"),
        "longitude": getv(row, cmap, "long", "Longitude"),
        "property_address": getv(row, cmap, "Property Address", "Address"),
        "is_duplicate": getv(row, cmap, "Is Duplicate"),
    }
    cur = conn.execute("SELECT * FROM beneficiaries WHERE application_no=?", (app_no,))
    existing = cur.fetchone()
    is_new = existing is None
    ts = now_text()
    changes = {}
    if is_new:
        conn.execute("INSERT INTO beneficiaries(application_no,created_at,updated_at) VALUES(?,?,?)", (app_no, ts, ts))
        existing_values = {}
    else:
        existing_values = dict(existing)
    for field, new_value in data.items():
        if not new_value:
            continue
        old_value = clean(existing_values.get(field, ""))
        if old_value != new_value:
            changes[field] = {"old": old_value, "new": new_value}
            conn.execute(f"UPDATE beneficiaries SET {field}=? WHERE application_no=?", (new_value, app_no))
    dpr_link_added = False
    if row_dpr_no:
        link_cur = conn.execute("INSERT OR IGNORE INTO beneficiary_dpr(application_no,dpr_no,source_file) VALUES(?,?,?)", (app_no, row_dpr_no, file_name))
        dpr_link_added = link_cur.rowcount > 0
    if not is_new and (changes or dpr_link_added):
        conn.execute("UPDATE beneficiaries SET updated_at=? WHERE application_no=?", (ts, app_no))
    if is_new:
        _audit(conn, batch_id, app_no, "beneficiaries", "INSERT", changes)
        return "inserted"
    if changes or dpr_link_added:
        _audit(conn, batch_id, app_no, "beneficiaries", "UPDATE", {**changes, "dpr_no": row_dpr_no} if dpr_link_added else changes)
        return "updated"
    return "unchanged"


def _upsert_application_geo_tag(conn: sqlite3.Connection, row: pd.Series, cmap: dict[str, str],
                                 file_name: str, batch_id: int) -> str:
    app_no = getv(row, cmap, "Application_ID", "Application ID", "Application_No", "Application Number", "अर्ज क्रमांक")
    if not app_no:
        return "skipped"
    _ensure_app(conn, app_no, batch_id)
    latitude = getv(row, cmap, "Latitude", "Lat", "Latitude (Decimal)")
    longitude = getv(row, cmap, "Longitude", "Long", "Longitude (Decimal)")
    try:
        lat = float(latitude)
        lon = float(longitude)
        valid = (-90 <= lat <= 90 and -180 <= lon <= 180 and abs(lat) > 1e-9 and abs(lon) > 1e-9)
    except (TypeError, ValueError):
        valid = False
    data = {
        "application_no": app_no,
        "city": getv(row, cmap, "City"),
        "applicant_name": getv(row, cmap, "Applicant_Name", "Applicant Name", "Name"),
        "mission_component": getv(row, cmap, "Mission_Component", "Mission Component"),
        "verified_by": getv(row, cmap, "Verified_By", "Verified By"),
        "verified_date": getv(row, cmap, "Verified_Date", "Verified Date"),
        "latitude": latitude,
        "longitude": longitude,
        "construction_site_address": getv(row, cmap, "Construction_Site_Address", "Construction Site Address"),
        "coordinate_status": "VALID" if valid else "MISSING_OR_INVALID",
        "source_file": file_name,
    }
    old = conn.execute("SELECT * FROM application_geo_tags WHERE application_no=?", (app_no,)).fetchone()
    ts = now_text()
    if old is None:
        data.update(created_at=ts, updated_at=ts)
        fields = list(data)
        conn.execute(f"INSERT INTO application_geo_tags({','.join(fields)}) VALUES({','.join('?' for _ in fields)})", [data[k] for k in fields])
        _audit(conn, batch_id, app_no, "application_geo_tags", "INSERT", {"coordinate_status": data["coordinate_status"]})
        return "inserted"
    changes = {}
    for field, value in data.items():
        if field in {"application_no", "source_file"} or value == "":
            continue
        old_value = clean(old[field])
        if old_value != str(value):
            changes[field] = {"old": old_value, "new": value}
            conn.execute(f"UPDATE application_geo_tags SET {field}=? WHERE application_no=?", (value, app_no))
    if changes:
        conn.execute("UPDATE application_geo_tags SET source_file=?,updated_at=? WHERE application_no=?", (file_name, ts, app_no))
        _audit(conn, batch_id, app_no, "application_geo_tags", "UPDATE", changes)
        return "updated"
    return "unchanged"


def _upsert_beneficiary_profile(conn: sqlite3.Connection, row: pd.Series, cmap: dict[str, str],
                                file_name: str, db_path: str | Path, batch_id: int) -> str:
    app_no = getv(row, cmap, "Application Number", "Application No", "Application_No", "PMAY Application No", "Beneficiary Application No", "Application ID", "अर्ज क्रमांक", "अर्ज नंबर")
    # Rows in the consolidated master without an Application Number are typically
    # unresolved CPSMS-only profiles. Keep those in their existing CPSMS register;
    # do not turn them into false beneficiaries or import errors.
    if not app_no:
        return "skipped"
    exists = conn.execute(
        "SELECT 1 FROM applications WHERE application_no=? UNION SELECT 1 FROM beneficiaries WHERE application_no=? LIMIT 1",
        (app_no, app_no),
    ).fetchone()
    created_placeholder = False
    if not exists:
        ts = now_text()
        conn.execute("INSERT OR IGNORE INTO applications(application_no,created_at,updated_at) VALUES(?,?,?)", (app_no, ts, ts))
        _audit(conn, batch_id, app_no, "applications", "INSERT_PROFILE_PLACEHOLDER", {
            "source_file": file_name, "reason": "Profile Excel contained a reliable Application Number not yet in the register."
        })
        created_placeholder = True
    data = {
        "application_no": app_no,
        "applicant_name": getv(row, cmap, "Applicant Name", "Beneficiary Name", "Name", "अर्जदाराचे नाव", "लाभार्थ्याचे नाव"),
        "father_name": getv(row, cmap, "Father Name", "Father/Husband Name", "FatherName", "वडिलांचे नाव", "पतीचे नाव"),
        "gender": getv(row, cmap, "Gender", "लिंग"),
        "category": getv(row, cmap, "Category", "Caste Category", "प्रवर्ग"),
        "marital_status": getv(row, cmap, "Marital Status"),
        "religion": getv(row, cmap, "Religion", "धर्म"),
        "age": getv(row, cmap, "Age", "वय"),
        "household_income": getv(row, cmap, "Household Income", "Annual Income"),
        "special_focus_group": getv(row, cmap, "Special Focus Group", "Special Category"),
        "mobile_no": getv(row, cmap, "Mobile Number", "Mobile No", "Mobile_No", "Mobile", "Phone Number", "मोबाईल क्रमांक", "मोबाईल नं", "दूरध्वनी क्रमांक"),
        "district": getv(row, cmap, "District", "District Name", "जिल्हा"),
        "taluka": getv(row, cmap, "Taluka", "Taluka Name", "Tehsil", "Block", "तालुका"),
        "village": getv(row, cmap, "Village", "Village Name", "Gram Panchayat", "Gram Village", "गाव", "गावाचे नाव", "ग्रामपंचायत"),
        "ward_no": getv(row, cmap, "Ward No", "Ward Code", "Ward_Code", "वॉर्ड क्रमांक"),
        "address": getv(row, cmap, "Address", "Full Address", "Property Address", "Construction Site Address", "पत्ता", "मालमत्तेचा पत्ता"),
        "aadhaar_raw": getv(row, cmap, "Aadhaar Number", "Aadhaar No", "Aadhar Number", "Aadhar No", "UID Number", "UID", "आधार क्रमांक", "आधार नं", "आधार"),
    }
    action = upsert_profile_row(conn, data, db_path, file_name)
    if created_placeholder:
        return "inserted"
    return action


def _upsert_geo(conn: sqlite3.Connection, row: pd.Series, cmap: dict[str, str],
                dpr_no: str, file_name: str, batch_id: int) -> str:
    app_no = getv(row, cmap, "Application_No", "Application No", "Application Number", "अर्ज क्रमांक", "अर्ज नंबर")
    if not app_no:
        return "skipped"
    _ensure_app(conn, app_no, batch_id)
    vals = {
        "application_no": app_no, "dpr_no": dpr_no,
        "name": getv(row, cmap, "Name"),
        "father_name": getv(row, cmap, "FatherName", "Father Name"),
        "construction_stage": getv(row, cmap, "Construction_Stage", "Construction Stage", "बांधकाम टप्पा"),
        "construction_site_address": getv(row, cmap, "Construction_Site_Address", "Construction Site Address"),
        "mobile_no": getv(row, cmap, "MobileNo", "Mobile No"),
        "latitude1": getv(row, cmap, "Latitude1"),
        "longitude1": getv(row, cmap, "Longitude1"),
        "latitude2": getv(row, cmap, "Latitude2"),
        "longitude2": getv(row, cmap, "Longitude2"),
        "remarks": getv(row, cmap, "Remarks"),
        "geo_tagger_name": getv(row, cmap, "Geo_Tagger_Name", "Geo Tagger Name"),
        "geo_tagger_mobile_no": getv(row, cmap, "Geo_Tagger_Mobile_No", "Geo Tagger Mobile No"),
        "geotagged_date": getv(row, cmap, "Geotagged_Date", "Geo-tagged Date"),
        "action_date": getv(row, cmap, "Action_Date", "Action Date"),
        "action_by": getv(row, cmap, "Action_by", "Action By"),
        "flag": getv(row, cmap, "Flag"),
        "source_file": file_name,
    }
    # DPR is enrichment, not part of event identity. A Geo-tag report may be
    # uploaded before its DPR file; adding DPR later must not create a second row.
    if not dpr_no:
        matched_dprs = [str(r[0]) for r in conn.execute(
            "SELECT DISTINCT dpr_no FROM beneficiary_dpr WHERE application_no=? AND COALESCE(dpr_no,'')<>''", (app_no,)
        ).fetchall()]
        if len(matched_dprs) == 1:
            vals["dpr_no"] = matched_dprs[0]
    key_parts = [app_no, vals["construction_stage"], vals["geotagged_date"], vals["action_date"]]
    geo_id = hashlib.sha256("|".join(key_parts).encode("utf-8")).hexdigest()
    # Natural-key lookup also recognises rows created by the prior v9.5 key,
    # which included dpr_no. This prevents re-upload duplication after upgrade.
    cur = conn.execute(
        """SELECT * FROM geo_tags WHERE application_no=?
           AND COALESCE(construction_stage,'')=?
           AND COALESCE(geotagged_date,'')=?
           AND COALESCE(action_date,'')=?
           ORDER BY created_at LIMIT 1""",
        (app_no, vals["construction_stage"], vals["geotagged_date"], vals["action_date"]),
    )
    existing = cur.fetchone()
    is_new = existing is None
    ts = now_text()
    changes = {}
    if is_new:
        vals.update(geo_id=geo_id, created_at=ts, updated_at=ts)
        fields = list(vals.keys())
        conn.execute(f"INSERT INTO geo_tags({','.join(fields)}) VALUES({','.join('?' for _ in fields)})", [vals[x] for x in fields])
    else:
        old = dict(existing)
        for field, new_value in vals.items():
            if field in {"application_no", "dpr_no", "source_file"} or not new_value:
                continue
            old_value = clean(old.get(field, ""))
            if old_value != new_value:
                changes[field] = {"old": old_value, "new": new_value}
                # Use the ID returned by the natural-key lookup. Older v9.5
                # rows may have a legacy geo_id that included the DPR number.
                conn.execute(f"UPDATE geo_tags SET {field}=? WHERE geo_id=?", (new_value, old["geo_id"]))
        if changes:
            conn.execute("UPDATE geo_tags SET updated_at=?,source_file=? WHERE geo_id=?", (ts, file_name, old["geo_id"]))
    if is_new:
        _audit(conn, batch_id, app_no, "geo_tags", "INSERT", {"stage": vals["construction_stage"], "dpr": dpr_no})
        return "inserted"
    if changes:
        _audit(conn, batch_id, app_no, "geo_tags", "UPDATE", changes)
        return "updated"
    return "unchanged"


def _refresh_geo_dpr_links(conn: sqlite3.Connection) -> int:
    """Fill a Geo-tag DPR only when the application has exactly one DPR link."""
    changed = 0
    rows = conn.execute("SELECT geo_id,application_no,dpr_no FROM geo_tags").fetchall()
    for row in rows:
        dprs = [str(x[0]) for x in conn.execute(
            "SELECT DISTINCT dpr_no FROM beneficiary_dpr WHERE application_no=? AND COALESCE(dpr_no,'')<>''",
            (row["application_no"],),
        ).fetchall()]
        if len(dprs) == 1 and str(row["dpr_no"] or "") != dprs[0]:
            conn.execute("UPDATE geo_tags SET dpr_no=?,updated_at=? WHERE geo_id=?", (dprs[0], now_text(), row["geo_id"]))
            changed += 1
    return changed


def _payment_identity_key(value: Any) -> str:
    """Normalise human identity fields for strict, non-fuzzy cross-checking."""
    return norm_key(clean(value))


def _payment_row_matches_master(row: sqlite3.Row, application: sqlite3.Row | None,
                                beneficiary: sqlite3.Row | None) -> bool:
    """Return True only when the uploaded identity is consistent with the exact Application ID.

    Category must agree when available. Name must agree, or (where names are
    differently rendered) father/husband name must agree. This is deliberately
    not fuzzy matching: doubtful rows remain unlinked for manual review.
    """
    if application is None and beneficiary is None:
        return False

    payment_name = _payment_identity_key(row["beneficiary_name"])
    payment_father = _payment_identity_key(row["father_husband_name"])
    payment_category = _payment_identity_key(_normalise_register_category(row["category"] or ""))

    canonical_names = set()
    canonical_fathers = set()
    canonical_categories = set()
    if application is not None:
        canonical_names.add(_payment_identity_key(application["applicant_name"]))
        canonical_fathers.add(_payment_identity_key(application["father_name"]))
        canonical_categories.add(_payment_identity_key(_normalise_register_category(application["category"] or "")))
    if beneficiary is not None:
        canonical_names.add(_payment_identity_key(beneficiary["name"]))
        canonical_fathers.add(_payment_identity_key(beneficiary["father_name"]))
        canonical_categories.add(_payment_identity_key(_normalise_register_category(beneficiary["category"] or "")))
    canonical_names.discard("")
    canonical_fathers.discard("")
    canonical_categories.discard("")

    # Require at least two independent identity fields to agree. For this
    # source that normally means Category + Beneficiary Name, or Category +
    # Father/Husband Name. A CPSMS code alone is never sufficient to link.
    checks: list[bool] = []
    if payment_category and canonical_categories:
        checks.append(payment_category in canonical_categories)
    if payment_name and canonical_names:
        checks.append(payment_name in canonical_names)
    if payment_father and canonical_fathers:
        checks.append(payment_father in canonical_fathers)
    return len(checks) >= 2 and all(checks)


def _refresh_payment_sheet_application_links(conn: sqlite3.Connection) -> int:
    """Link only exact CPSMS/Application matches with a consistent beneficiary identity.

    Reused CPSMS codes are cross-checked against the canonical Application Master.
    If exactly one row matches the master, only that row is linked; conflicting
    rows stay unlinked and visible for review. No bank/Aadhaar data is persisted.
    """
    changed = 0
    rows = conn.execute(
        "SELECT register_row_id,cpsms_beneficiary_code,beneficiary_name,father_husband_name,category,application_no,dpr_no,identity_review_status "
        "FROM payment_sheet_register ORDER BY cpsms_beneficiary_code,source_row"
    ).fetchall()
    groups: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        code = clean(row["cpsms_beneficiary_code"]).upper()
        if code:
            groups.setdefault(code, []).append(row)

    for code, group_rows in groups.items():
        application = conn.execute(
            "SELECT applicant_name,father_name,category FROM applications WHERE application_no=?", (code,)
        ).fetchone()
        beneficiary = conn.execute(
            "SELECT name,father_name,category FROM beneficiaries WHERE application_no=?", (code,)
        ).fetchone()
        if application is None and beneficiary is None:
            for row in group_rows:
                values = ("", "", "APPLICATION_NOT_FOUND", row["register_row_id"])
                old = (row["application_no"] or "", row["dpr_no"] or "", row["identity_review_status"] or "")
                if old != values[:3]:
                    conn.execute(
                        "UPDATE payment_sheet_register SET application_no=?,dpr_no=?,identity_review_status=?,updated_at=? WHERE register_row_id=?",
                        (values[0], values[1], values[2], now_text(), values[3]),
                    )
                    changed += 1
            continue

        matching_rows = [row for row in group_rows if _payment_row_matches_master(row, application, beneficiary)]
        # A single unambiguous identity match can be linked even when another
        # row has reused the same code for a different person/category.
        linkable_row_id = matching_rows[0]["register_row_id"] if len(matching_rows) == 1 else ""
        for row in group_rows:
            if linkable_row_id and row["register_row_id"] == linkable_row_id:
                app_no = code
                dprs = [str(x[0]) for x in conn.execute(
                    "SELECT DISTINCT dpr_no FROM beneficiary_dpr WHERE application_no=? AND COALESCE(dpr_no,'')<>''",
                    (app_no,),
                ).fetchall()]
                dpr_no = dprs[0] if len(dprs) == 1 else ""
                review = "MASTER_MATCH_IN_REUSED_CODE_GROUP" if len(group_rows) > 1 else "MATCHED_TO_MASTER"
            else:
                app_no = ""
                dpr_no = ""
                if len(matching_rows) > 1:
                    review = "DUPLICATE_CODE_REVIEW"
                elif len(group_rows) > 1:
                    review = "IDENTITY_MISMATCH_REVIEW"
                else:
                    review = "IDENTITY_MISMATCH_REVIEW"
            new_values = (app_no, dpr_no, review)
            old_values = (row["application_no"] or "", row["dpr_no"] or "", row["identity_review_status"] or "")
            if new_values != old_values:
                conn.execute(
                    "UPDATE payment_sheet_register SET application_no=?,dpr_no=?,identity_review_status=?,updated_at=? WHERE register_row_id=?",
                    (*new_values, now_text(), row["register_row_id"]),
                )
                changed += 1
    return changed

def _normalise_register_category(value: str) -> str:
    value = clean(value).strip().upper()
    return "GENERAL" if value in {"GENERAL", "GEN"} else value


def _parse_optional_amount(value: str) -> float | None:
    if not clean(value):
        return None
    return _parse_amount(value)


def _upsert_payment_sheet_register(conn: sqlite3.Connection, row: pd.Series, cmap: dict[str, str],
                                   file_name: str, batch_id: int, db_path: str | Path) -> str:
    """Import a payment amount register without asserting that amounts were credited."""
    code = getv(row, cmap, "CPSMS Beneficiary Code", "CPSMS Beneficiary ID")
    if not code:
        return "skipped"
    category = _normalise_register_category(getv(row, cmap, "Category", "प्रवर्ग", "जात प्रवर्ग"))
    beneficiary_name = getv(row, cmap, "Beneficiary Name")
    father_name = getv(row, cmap, "Father/Husband Name", "Father Name")
    purpose = getv(row, cmap, "Purpose")
    component = getv(row, cmap, "Component code", "Component Code")
    beneficiary_type = getv(row, cmap, "Beneficiary type", "Beneficiary Type")
    aadhaar_raw = getv(row, cmap, "Aadhaar Number", "Aadhaar No", "Aadhar Number", "Aadhar No", "UID Number", "UID", "आधार क्रमांक", "आधार नं", "आधार")
    aadhaar_packed = protect_aadhaar(db_path, aadhaar_raw) if aadhaar_raw else None
    centre_raw = getv(row, cmap, "Centre Share Payment Amount")
    state_raw = getv(row, cmap, "State Share Payment Amount")
    total_raw = getv(row, cmap, "Total Amount", "Payment Amount")
    centre = _parse_optional_amount(centre_raw)
    state = _parse_optional_amount(state_raw)
    total = _parse_optional_amount(total_raw)
    # The 14-Dec source contains one row shifted by a missing cell. Do not guess
    # the intended column values or include that row in the amount total.
    purpose_is_number = bool(re.fullmatch(r"\s*\d+(?:\.\d+)?\s*", purpose or ""))
    shifted_pattern = purpose_is_number and component.casefold() == "labour" and not beneficiary_type
    if shifted_pattern or (total is None and centre is not None and state is not None):
        quality = "ROW_ALIGNMENT_REVIEW"
    elif centre is None and state is None and total is None:
        quality = "AMOUNT_NOT_PROVIDED"
    elif total is not None and centre is not None and state is None and abs(centre-total) <= 0.01:
        quality = "PARTIAL_SHARE_ONLY"
    elif total is not None and centre is not None and state is not None and abs((centre+state)-total) > 0.01:
        quality = "SHARE_TOTAL_MISMATCH"
    else:
        quality = "AMOUNTS_LISTED_NOT_PAYMENT_PROOF"

    source_row = _source_row_number(row, cmap)
    if source_row is None:
        # Last-resort deterministic key for programmatic dataframes without a serial column.
        source_row = 2
    # One source row = one register record. Amount/name corrections on that row
    # update the existing record instead of leaving a stale amount as a second row.
    register_row_id = hashlib.sha256(f"payment_sheet_row|{source_row}".encode("utf-8")).hexdigest()
    data = {
        "register_row_id": register_row_id, "cpsms_beneficiary_code": code.strip(),
        "application_no": "", "dpr_no": "",
        "scheme_specific_id": getv(row, cmap, "Scheme Specific Id", "Scheme Specific ID"),
        "beneficiary_name": beneficiary_name, "father_husband_name": father_name,
        "category": category, "district": getv(row, cmap, "District"),
        "address_line_1": getv(row, cmap, "Address Line 1"),
        "address_line_2": getv(row, cmap, "Address Line2", "Address Line 2"),
        "address_line_3": getv(row, cmap, "Address Line3", "Address Line 3"),
        "purpose": purpose, "centre_share_amount": centre, "state_share_amount": state,
        "total_amount": total,
        "payment_from_date": getv(row, cmap, "Payment From Date"),
        "payment_to_date": getv(row, cmap, "Payment To Date"),
        "component_code": component, "beneficiary_type": beneficiary_type,
        "quality_status": quality, "identity_review_status": "PENDING_CROSS_CHECK",
        "aadhaar_ciphertext": aadhaar_packed[0] if aadhaar_packed else "",
        "aadhaar_last4": aadhaar_packed[1] if aadhaar_packed else "",
        "aadhaar_fingerprint": aadhaar_packed[2] if aadhaar_packed else "",
        "aadhaar_conflict": 0,
        "source_file": file_name, "source_row": source_row,
        "created_at": now_text(), "updated_at": now_text(),
    }
    # Application/DPR linkage is assigned after the whole upload is imported.
    # This allows the importer to detect reused CPSMS codes and cross-check
    # each row's beneficiary identity against the canonical Application Master.
    old = conn.execute("SELECT * FROM payment_sheet_register WHERE register_row_id=?", (register_row_id,)).fetchone()
    if old is None:
        # Migrate a legacy row with the same source serial to the stable ID.
        legacy = conn.execute("SELECT * FROM payment_sheet_register WHERE source_row=? ORDER BY updated_at DESC LIMIT 1", (source_row,)).fetchone()
        if legacy is not None:
            old = legacy
            legacy_id = legacy["register_row_id"]
            conn.execute("UPDATE payment_sheet_register SET register_row_id=? WHERE register_row_id=?", (register_row_id, legacy_id))
            old = conn.execute("SELECT * FROM payment_sheet_register WHERE register_row_id=?", (register_row_id,)).fetchone()
    if old is None:
        # Migrate a legacy row with the same source serial to the stable ID.
        legacy = conn.execute("SELECT * FROM payment_sheet_register WHERE source_row=? ORDER BY updated_at DESC LIMIT 1", (source_row,)).fetchone()
        if legacy is not None:
            old = legacy
            legacy_id = legacy["register_row_id"]
            conn.execute("UPDATE payment_sheet_register SET register_row_id=? WHERE register_row_id=?", (register_row_id, legacy_id))
            old = conn.execute("SELECT * FROM payment_sheet_register WHERE register_row_id=?", (register_row_id,)).fetchone()
    if old is None:
        fields = list(data.keys())
        conn.execute(
            f"INSERT INTO payment_sheet_register({','.join(fields)}) VALUES({','.join('?' for _ in fields)})",
            [data[x] for x in fields],
        )
        _audit(conn, batch_id, data["application_no"], "payment_sheet_register", "INSERT",
               {"quality": quality, "amount": total, "source_row": source_row})
        return "inserted"
    old_map = dict(old)
    changes = {}
    nullable_amount_fields = {"centre_share_amount", "state_share_amount", "total_amount"}
    for field, value in data.items():
        if field in {"register_row_id", "created_at", "updated_at", "application_no", "dpr_no", "identity_review_status", "aadhaar_conflict"}:
            continue
        # A blank in a refreshed full Payment Sheet is a real blank, not a request
        # to keep an old amount from an earlier version of the row.
        if value is None and field not in nullable_amount_fields:
            continue
        if field in {"aadhaar_ciphertext", "aadhaar_last4", "aadhaar_fingerprint"}:
            old_fp = str(old_map.get("aadhaar_fingerprint") or "")
            new_fp = str(data.get("aadhaar_fingerprint") or "")
            if not new_fp:
                continue
            if old_fp and new_fp != old_fp:
                conn.execute("UPDATE payment_sheet_register SET aadhaar_conflict=1 WHERE register_row_id=?", (register_row_id,))
                continue
            if old_fp and new_fp == old_fp:
                continue
        old_value = old_map.get(field)
        if (old_value is None and value is None) or str(old_value if old_value is not None else "") == str(value if value is not None else ""):
            continue
        changes[field] = {"old": old_value, "new": value}
        conn.execute(f"UPDATE payment_sheet_register SET {field}=? WHERE register_row_id=?", (value, register_row_id))
    if changes:
        conn.execute("UPDATE payment_sheet_register SET updated_at=? WHERE register_row_id=?", (now_text(), register_row_id))
        audit_changes = {
            field: ({"old": "encrypted value present" if item.get("old") else "not present",
                     "new": "encrypted value present" if item.get("new") else "not present"}
                    if field in {"aadhaar_ciphertext", "aadhaar_fingerprint"}
                    else item)
            for field, item in changes.items()
        }
        _audit(conn, batch_id, data["application_no"], "payment_sheet_register", "UPDATE", audit_changes)
        return "updated"
    return "unchanged"


def _normalise_fund_type(value: str) -> str:
    v = norm_key(value)
    if v in {"receipt", "fundreceipt", "fundreceived", "grantreceipt", "fundin", "received", "fundrelease", "fundreleased"}:
        return "RECEIPT"
    if v in {"disbursement", "beneficiarytransfer", "payment", "expenditure", "fundout", "transfer", "beneficiarypayment"}:
        return "DISBURSEMENT"
    raise ValueError("Transaction Type must be RECEIPT or DISBURSEMENT")


def _upsert_fund_transaction(conn: sqlite3.Connection, row: pd.Series, cmap: dict[str, str],
                              file_name: str, batch_id: int, *, forced_type: str | None = None,
                              created_by: str = "Excel Import") -> str:
    raw_type = forced_type or getv(row, cmap, "Transaction Type", "Fund Transaction Type", "Transaction Category", "Type")
    tx_type = _normalise_fund_type(raw_type)
    app_no = getv(row, cmap, "Application Number", "Application No", "Application_No", "Beneficiary Application Number", "अर्ज क्रमांक", "अर्ज नंबर")
    dpr_no = getv(row, cmap, "DPR No", "DPR", "DPR Number")
    tx_date = getv(row, cmap, "Transaction Date", "Date", "Payment Date", "Receipt Date")
    amount_text = getv(row, cmap, "Amount", "Transaction Amount", "Fund Amount", "Payment Amount")
    amount = _parse_amount(amount_text)
    if amount <= 0:
        raise ValueError("Amount must be greater than zero")
    if not tx_date:
        raise ValueError("Transaction Date is required")
    if tx_type == "DISBURSEMENT" and not app_no:
        raise ValueError("Application Number is required for a beneficiary transfer")
    installment = getv(row, cmap, "Installment", "Installment No", "Payment Stage")
    status = getv(row, cmap, "Transaction Status", "Payment Status", "Status") or ("Received" if tx_type == "RECEIPT" else "Paid")
    reference = getv(row, cmap, "Transaction ID", "UTR No", "UTR Number", "Bank Reference", "Reference No", "Receipt No", "Voucher No")
    funding_source = getv(row, cmap, "Funding Source", "Source of Fund", "Department", "Fund Head")
    sanction = getv(row, cmap, "Sanction Order", "Sanction No", "GR No", "Release Order")
    remarks = getv(row, cmap, "Remarks", "Narration", "Failure Reason")
    identity = reference or "|".join([tx_type, tx_date, app_no, dpr_no, installment, f"{amount:.2f}", file_name])
    tx_id = hashlib.sha256(identity.casefold().encode("utf-8")).hexdigest()
    ts = now_text()
    data = {
        "transaction_id": tx_id, "transaction_type": tx_type, "transaction_date": tx_date,
        "amount": amount, "application_no": app_no, "dpr_no": dpr_no,
        "installment": installment, "transaction_status": status, "reference_no": reference,
        "funding_source": funding_source, "sanction_order": sanction, "remarks": remarks,
        "source_file": file_name, "created_by": created_by,
    }
    old = conn.execute("SELECT * FROM fund_transactions WHERE transaction_id=?", (tx_id,)).fetchone()
    if old is None:
        data.update(created_at=ts, updated_at=ts)
        fields = list(data.keys())
        conn.execute(f"INSERT INTO fund_transactions({','.join(fields)}) VALUES({','.join('?' for _ in fields)})", [data[x] for x in fields])
        _audit(conn, batch_id, app_no, "fund_transactions", "INSERT", {
            "type": tx_type, "date": tx_date, "amount": amount, "status": status, "reference": reference
        })
        return "inserted"
    old = dict(old)
    changes = {}
    for field, value in data.items():
        if field in {"transaction_id", "source_file", "created_by"} or value in (None, ""):
            continue
        old_value = old.get(field)
        if str(old_value if old_value is not None else "") != str(value):
            changes[field] = {"old": old_value, "new": value}
            conn.execute(f"UPDATE fund_transactions SET {field}=? WHERE transaction_id=?", (value, tx_id))
    if changes:
        conn.execute("UPDATE fund_transactions SET source_file=?,updated_at=? WHERE transaction_id=?", (file_name, ts, tx_id))
        _audit(conn, batch_id, app_no, "fund_transactions", "UPDATE", changes)
        return "updated"
    return "unchanged"


def _parse_amount(value: Any) -> float:
    text = re.sub(r"[^0-9.\-]", "", str(value or ""))
    try:
        return float(text) if text else 0.0
    except ValueError:
        return 0.0


def _payment_status_group(raw_status: str, file_name: str) -> str:
    raw = norm_key(raw_status)
    if raw in {"rejected", "reject", "failed", "failure"} or "reject" in raw or "fail" in raw:
        return "REJECTED"
    if raw in {"return", "returned", "reversed"} or "return" in raw:
        return "RETURNED"
    if raw in {"success", "successful", "paid", "credited", "completed"} or any(x in raw for x in ("success", "credited", "paid", "completed")):
        return "SUCCESS_CONFIRMED"
    if raw in {"pending", "inprocess", "processing", "initiated", "underprocess"} or any(x in raw for x in ("pending", "process", "initiated")):
        return "PENDING"
    low = file_name.casefold()
    is_category_payment_file = any(token in low for token in (
        "pmay st pay", "pmay sc pay", "pmay obc and general", "pmay obc_general", "pmay obc-general"
    ))
    if is_category_payment_file and "failed" not in low:
        # The operator confirmed these category-wise PAY workbooks represent
        # payment process completed lists. The source has no UTR/date/status.
        return "PROCESS_COMPLETED_LIST"
    return "NO_STATUS"


def _upsert_cpsms_payment(conn: sqlite3.Connection, row: pd.Series, cmap: dict[str, str],
                          file_name: str, sheet_name: str, batch_id: int, db_path: str | Path,
                          identity_index: dict[str, dict[tuple[str, ...], list[str]]] | None = None) -> str:
    cpsms = getv(row, cmap, "CPSMS Beneficiary Code", "CPSMS Beneficiary ID")
    if not cpsms:
        return "skipped"
    category = getv(row, cmap, "Category", "प्रवर्ग", "जात प्रवर्ग").strip().upper()
    category = "GENERAL" if category in {"GENERAL", "GEN"} else category
    component = getv(row, cmap, "Component code", "Component Code")
    beneficiary_type = getv(row, cmap, "Beneficiary type", "Beneficiary Type")
    purpose = getv(row, cmap, "Purpose")
    # Include category in identity to retain and flag source-code reuse across
    # category rows instead of silently dropping one of the records.
    identity = "|".join([cpsms.strip().upper(), category, component, beneficiary_type, purpose])
    record_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    raw_status = getv(row, cmap, "SNAP Payment Status", "Payment Status", "Transaction Status")
    status_group = _payment_status_group(raw_status, file_name)
    try:
        source_row = int(row.name) + 2
    except Exception:
        source_row = None
    data = {
        "payment_record_id": record_id,
        "cpsms_beneficiary_code": cpsms.strip(),
        "application_no": getv(row, cmap, "Application Number", "Application No", "Application_No"),
        "dpr_no": getv(row, cmap, "DPR No", "DPR Number", "DPR"),
        "payment_date": getv(row, cmap, "Payment Date", "Transaction Date", "Date"),
        "transaction_reference": getv(row, cmap, "Transaction ID", "UTR No", "UTR Number", "Bank Reference"),
        "scheme_specific_id": getv(row, cmap, "Scheme Specific Id", "Scheme Specific ID"),
        "beneficiary_name": getv(row, cmap, "Beneficiary Name"),
        "beneficiary_name_bank": getv(row, cmap, "Beneficiary Name as per Bank"),
        "father_husband_name": getv(row, cmap, "Father/Husband Name"),
        "category": category,
        "district": getv(row, cmap, "District"),
        "address_line_1": getv(row, cmap, "Address Line 1"),
        "address_line_2": getv(row, cmap, "Address Line2", "Address Line 2"),
        "address_line_3": getv(row, cmap, "Address Line3", "Address Line 3"),
        "purpose": purpose,
        "centre_share_amount": _parse_amount(getv(row, cmap, "Centre Share Payment Amount")),
        "state_share_amount": _parse_amount(getv(row, cmap, "State Share Payment Amount")),
        "total_amount": _parse_amount(getv(row, cmap, "Total Amount", "Payment Amount")),
        "component_code": component,
        "beneficiary_type": beneficiary_type,
        "status_group": status_group,
        "payment_status_raw": raw_status,
        "source_file": file_name,
        "source_sheet": sheet_name,
        "source_row": source_row,
        "aadhaar_raw": getv(row, cmap, "Aadhaar Number", "Aadhaar No", "Aadhar Number", "Aadhar No", "UID Number", "UID", "आधार क्रमांक", "आधार नं", "आधार"),
    }
    data = prepare_cpsms_profile(conn, data, file_name, db_path, identity_index)
    if data["total_amount"] <= 0:
        raise ValueError("Total Amount must be greater than zero")
    if abs((data["centre_share_amount"] + data["state_share_amount"]) - data["total_amount"]) > 0.01:
        # Retain the row, but the data issue is captured through audit remarks.
        pass
    old = conn.execute("SELECT * FROM cpsms_payment_records WHERE payment_record_id=?", (record_id,)).fetchone()
    ts = now_text()
    if old is None:
        data.update(created_at=ts, updated_at=ts)
        fields = list(data.keys())
        conn.execute(f"INSERT INTO cpsms_payment_records({','.join(fields)}) VALUES({','.join('?' for _ in fields)})", [data[x] for x in fields])
        _audit(conn, batch_id, "", "cpsms_payment_records", "INSERT", {
            "status": status_group, "category": category, "amount": data["total_amount"],
            "component": component, "source_file": file_name,
        })
        return "inserted"

    old = dict(old)
    changes = {}
    # A later status-specific file may upgrade a process-list/no-status row.
    priority = {"NO_STATUS": 0, "PROCESS_COMPLETED_LIST": 1, "PENDING": 2, "REJECTED": 2, "RETURNED": 2, "SUCCESS_CONFIRMED": 3}
    for field, value in data.items():
        if field in {"payment_record_id", "source_file", "source_sheet", "source_row", "aadhaar_ciphertext", "aadhaar_last4", "aadhaar_fingerprint", "aadhaar_raw"} or value in (None, ""):
            continue
        if field == "status_group" and priority.get(str(value), 0) < priority.get(str(old.get(field) or "NO_STATUS"), 0):
            continue
        if field in {"centre_share_amount", "state_share_amount", "total_amount"} and float(value or 0) == 0:
            continue
        old_value = old.get(field)
        if str(old_value if old_value is not None else "") != str(value):
            changes[field] = {"old": old_value, "new": value}
            conn.execute(f"UPDATE cpsms_payment_records SET {field}=? WHERE payment_record_id=?", (value, record_id))
    old_fp = str(old.get("aadhaar_fingerprint") or "")
    new_fp = str(data.get("aadhaar_fingerprint") or "")
    pii_conflict = int(old.get("aadhaar_conflict") or 0)
    if new_fp and not old_fp:
        for field in ("aadhaar_ciphertext", "aadhaar_last4", "aadhaar_fingerprint"):
            conn.execute(f"UPDATE cpsms_payment_records SET {field}=? WHERE payment_record_id=?", (data.get(field), record_id))
        changes["aadhaar_present"] = {"old": "No", "new": "Yes (encrypted)"}
    elif new_fp and old_fp and new_fp != old_fp:
        conn.execute("UPDATE cpsms_payment_records SET aadhaar_conflict=1 WHERE payment_record_id=?", (record_id,))
        if not pii_conflict:
            changes["aadhaar_conflict"] = {"old": "No", "new": "Yes – review required"}
    if changes:
        conn.execute("UPDATE cpsms_payment_records SET source_file=?,source_sheet=?,source_row=?,updated_at=? WHERE payment_record_id=?",
                     (file_name, sheet_name, source_row, ts, record_id))
        _audit(conn, batch_id, "", "cpsms_payment_records", "UPDATE", changes)
        return "updated"
    return "unchanged"


def _upsert_cpsms_mapping(conn: sqlite3.Connection, row: pd.Series, cmap: dict[str, str],
                          file_name: str, batch_id: int) -> str:
    cpsms = getv(row, cmap, "CPSMS Beneficiary Code", "CPSMS Beneficiary ID")
    app_no = getv(row, cmap, "Application Number", "Application No", "Application_No")
    dpr_no = getv(row, cmap, "DPR No", "DPR Number", "DPR")
    if not cpsms or not app_no:
        return "skipped"
    app_exists = conn.execute("SELECT 1 FROM applications WHERE application_no=? UNION SELECT 1 FROM beneficiaries WHERE application_no=? LIMIT 1", (app_no, app_no)).fetchone()
    if not app_exists:
        raise ValueError("Application Number was not found in the imported PMAY master / beneficiary database")
    matches = conn.execute("SELECT payment_record_id FROM cpsms_payment_records WHERE cpsms_beneficiary_code=?", (cpsms,)).fetchall()
    if len(matches) != 1:
        raise ValueError("CPSMS code is missing or reused across multiple payment rows; resolve the code conflict before mapping")
    payment_record_id = matches[0][0]
    if dpr_no:
        dpr_match = conn.execute("SELECT 1 FROM beneficiary_dpr WHERE application_no=? AND dpr_no=?", (app_no, dpr_no)).fetchone()
        if not dpr_match:
            raise ValueError("The supplied DPR No does not match this Application Number in the DPR master")
    values = {
        "application_no": app_no,
        "dpr_no": dpr_no,
        "payment_date": getv(row, cmap, "Payment Date", "Transaction Date", "Date"),
        "transaction_reference": getv(row, cmap, "Transaction ID", "UTR No", "UTR Number", "Bank Reference"),
    }
    old = conn.execute("SELECT application_no,dpr_no,payment_date,transaction_reference FROM cpsms_payment_records WHERE payment_record_id=?", (payment_record_id,)).fetchone()
    old_map = dict(old)
    changes = {}
    for field, value in values.items():
        if value and str(old_map.get(field) or "") != str(value):
            changes[field] = {"old": old_map.get(field), "new": value}
            conn.execute(f"UPDATE cpsms_payment_records SET {field}=? WHERE payment_record_id=?", (value, payment_record_id))
    if changes:
        conn.execute("UPDATE cpsms_payment_records SET updated_at=? WHERE payment_record_id=?", (now_text(), payment_record_id))
        _audit(conn, batch_id, app_no, "cpsms_payment_records", "APPLICATION_MAPPING", changes)
        return "updated"
    return "unchanged"


def _upsert_payment(conn: sqlite3.Connection, row: pd.Series, cmap: dict[str, str],
                    file_name: str, batch_id: int) -> str:
    app_no = getv(row, cmap, "Application_No", "Application No", "Application Number", "अर्ज क्रमांक", "अर्ज नंबर")
    if not app_no:
        return "skipped"
    _ensure_app(conn, app_no, batch_id)
    data = {
        "application_no": app_no,
        "installment": getv(row, cmap, "Installment", "Installment No", "Payment Stage"),
        "amount": getv(row, cmap, "Amount", "Payment Amount", "Amount Released"),
        "payment_status": getv(row, cmap, "Payment_Status", "Payment Status", "Status"),
        "payment_date": getv(row, cmap, "Payment_Date", "Payment Date", "Transaction Date"),
        "transaction_id": getv(row, cmap, "Transaction_ID", "Transaction ID", "UTR No", "UTR Number"),
        "bank_reference": getv(row, cmap, "Bank_Reference", "Bank Reference", "Reference No"),
        "remarks": getv(row, cmap, "Remarks", "Failure Reason"),
        "source_file": file_name,
    }
    identity = data["transaction_id"] or "|".join([app_no, data["installment"], data["payment_date"], data["amount"]])
    payment_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    old = conn.execute("SELECT * FROM payments WHERE payment_id=?", (payment_id,)).fetchone()
    ts = now_text()
    changes = {}
    if old is None:
        data.update(payment_id=payment_id, created_at=ts, updated_at=ts)
        fields = list(data.keys())
        conn.execute(f"INSERT INTO payments({','.join(fields)}) VALUES({','.join('?' for _ in fields)})", [data[x] for x in fields])
        action = "inserted"
        _audit(conn, batch_id, app_no, "payments", "INSERT", {"installment": data["installment"], "status": data["payment_status"]})
    else:
        old = dict(old)
        for field, value in data.items():
            if field in {"payment_id", "application_no", "source_file"} or not value:
                continue
            old_value = clean(old.get(field, ""))
            if old_value != value:
                changes[field] = {"old": old_value, "new": value}
                conn.execute(f"UPDATE payments SET {field}=? WHERE payment_id=?", (value, payment_id))
        if changes:
            conn.execute("UPDATE payments SET source_file=?,updated_at=? WHERE payment_id=?", (file_name, ts, payment_id))
            _audit(conn, batch_id, app_no, "payments", "UPDATE", changes)
            action = "updated"
        else:
            action = "unchanged"
    # Keep the Fund Dashboard in sync with each imported beneficiary payment row.
    fund_row = pd.Series({
        "Transaction Type": "DISBURSEMENT", "Application Number": app_no,
        "DPR No": getv(row, cmap, "DPR No", "DPR", "DPR Number"),
        "Installment": data["installment"], "Transaction Date": data["payment_date"],
        "Amount": data["amount"], "Transaction Status": data["payment_status"],
        "Transaction ID": data["transaction_id"], "Bank Reference": data["bank_reference"],
        "Remarks": data["remarks"],
    })
    fund_cmap = col_map(fund_row.to_frame().T)
    _upsert_fund_transaction(conn, fund_row, fund_cmap, file_name, batch_id, forced_type="DISBURSEMENT")
    return action


def _upsert_source_reference_report(conn: sqlite3.Connection, row: pd.Series, cmap: dict[str, str],
                                     report_type: str, file_name: str, batch_id: int) -> str:
    source_row = _source_row_number(row, cmap)
    if report_type == "project_summary":
        key_value = getv(row, cmap, "Annexure ID", "Annexure_Id", "AnnexureId")
    else:
        key_value = getv(row, cmap, "City Name", "City_Name", "City", "State Name")
    record_key = f"{key_value or 'ROW'}|{source_row if source_row is not None else row.name}"
    payload = {}
    for col, value in row.items():
        normalized = clean(value)
        if normalized:
            payload[str(col)] = normalized
    old = conn.execute("SELECT record_json FROM source_reference_reports WHERE report_type=? AND record_key=?",
                       (report_type, record_key)).fetchone()
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    conn.execute("""INSERT INTO source_reference_reports(report_type,record_key,record_json,source_file,source_row,imported_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT(report_type,record_key) DO UPDATE SET
        record_json=excluded.record_json,source_file=excluded.source_file,source_row=excluded.source_row,imported_at=excluded.imported_at""",
        (report_type, record_key, serialized, file_name, source_row, now_text()))
    if old is None:
        _audit(conn, batch_id, "", "source_reference_reports", "INSERT", {"report_type": report_type, "record_key": record_key})
        return "inserted"
    if old[0] != serialized:
        _audit(conn, batch_id, "", "source_reference_reports", "UPDATE", {"report_type": report_type, "record_key": record_key})
        return "updated"
    return "unchanged"


def import_dataframe(db_path: str | Path, df: pd.DataFrame, file_name: str,
                     source_type: str | None = None, sheet_name: str = "",
                     finalize: bool = True) -> dict[str, Any]:
    if df is None or df.empty:
        return {"file_name": file_name, "source_type": source_type or "unknown", "total": 0, "inserted": 0, "updated": 0, "unchanged": 0, "skipped": 0, "errors": 0, "status": "Skipped", "notes": "Empty sheet"}
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    source_type = source_type or classify_dataframe(df, file_name, sheet_name)
    if source_type == "application_status_unknown":
        source_type = "pending"
    if source_type == "unknown":
        return {"file_name": file_name, "source_type": source_type, "total": len(df), "inserted": 0, "updated": 0, "unchanged": 0, "skipped": len(df), "errors": 0, "status": "Unsupported / Review", "notes": "Columns did not match a supported PMAY report; no rows were imported."}
    dpr_no = infer_dpr(file_name, sheet_name)
    counts = {"inserted": 0, "updated": 0, "unchanged": 0, "skipped": 0, "errors": 0}
    row_errors = []
    with connect(db_path) as conn:
        batch_id = _insert_batch(conn, file_name, source_type, len(df))
        cmap = col_map(df)
        identity_index = build_application_identity_index(conn) if source_type == "cpsms_payments" else None
        status_flag = {"received": "in_received", "verified": "in_verified", "pending": "in_pending",
                       "rejected": "in_rejected", "withdrawn": "in_withdrawn"}.get(source_type)
        reference_snapshot = source_type in {"project_summary", "annexure_summary", "special_focus_summary"}
        if status_flag:
            conn.execute("SAVEPOINT source_snapshot")
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS tmp_status_snapshot(application_no TEXT PRIMARY KEY)")
            conn.execute("DELETE FROM tmp_status_snapshot")
        elif reference_snapshot:
            conn.execute("SAVEPOINT source_reference_snapshot")
            conn.execute("DELETE FROM source_reference_reports WHERE report_type=?", (source_type,))
        try:
            for idx, row in df.iterrows():
                try:
                    if status_flag:
                        snapshot_app_no = getv(row, cmap, "Application_No", "Application No", "Application Number", "अर्ज क्रमांक", "अर्ज नंबर")
                        if snapshot_app_no:
                            conn.execute("INSERT OR IGNORE INTO tmp_status_snapshot(application_no) VALUES(?)", (snapshot_app_no,))
                    if source_type in {"received", "verified", "pending", "rejected", "withdrawn"}:
                        action = _upsert_application(conn, row, cmap, source_type, batch_id)
                    elif source_type == "beneficiaries":
                        action = _upsert_beneficiary(conn, row, cmap, dpr_no, file_name, batch_id)
                    elif source_type == "geo_tagging":
                        action = _upsert_geo(conn, row, cmap, dpr_no, file_name, batch_id)
                    elif source_type == "application_geo_tagged":
                        action = _upsert_application_geo_tag(conn, row, cmap, file_name, batch_id)
                    elif source_type in {"project_summary", "annexure_summary", "special_focus_summary"}:
                        action = _upsert_source_reference_report(conn, row, cmap, source_type, file_name, batch_id)
                    elif source_type == "payments":
                        action = _upsert_payment(conn, row, cmap, file_name, batch_id)
                    elif source_type == "cpsms_payments":
                        action = _upsert_cpsms_payment(conn, row, cmap, file_name, sheet_name, batch_id, db_path, identity_index)
                    elif source_type == "payment_sheet_register":
                        action = _upsert_payment_sheet_register(conn, row, cmap, file_name, batch_id, db_path)
                    elif source_type == "beneficiary_profile":
                        action = _upsert_beneficiary_profile(conn, row, cmap, file_name, db_path, batch_id)
                    elif source_type == "cpsms_payment_mapping":
                        action = _upsert_cpsms_mapping(conn, row, cmap, file_name, batch_id)
                    elif source_type == "fund_ledger":
                        action = _upsert_fund_transaction(conn, row, cmap, file_name, batch_id)
                    else:
                        raise ValueError(f"Unsupported source type: {source_type}")
                    counts[action] += 1
                except Exception as exc:
                    counts["errors"] += 1
                    if len(row_errors) < 10:
                        row_errors.append(f"Row {idx + 2}: {exc}")
            # A status file is a full source snapshot. If any row failed or was
            # unkeyed, roll back the entire snapshot so old flags are not lost.
            snapshot_rejected = bool((status_flag or reference_snapshot) and (counts["errors"] or counts["skipped"]))
            if status_flag:
                if snapshot_rejected:
                    conn.execute("ROLLBACK TO source_snapshot")
                    conn.execute("RELEASE source_snapshot")
                    counts["inserted"] = counts["updated"] = counts["unchanged"] = counts["skipped"] = 0
                    row_errors.append("Status snapshot was not applied because at least one row failed or lacked an Application Number; existing status membership was preserved.")
                else:
                    conn.execute(f"UPDATE applications SET {status_flag}=0 WHERE application_no NOT IN (SELECT application_no FROM tmp_status_snapshot)")
                    conn.execute("RELEASE source_snapshot")
            elif reference_snapshot:
                if snapshot_rejected:
                    conn.execute("ROLLBACK TO source_reference_snapshot")
                    conn.execute("RELEASE source_reference_snapshot")
                    counts["inserted"] = counts["updated"] = counts["unchanged"] = counts["skipped"] = 0
                    row_errors.append("Reference report snapshot was rejected; the previously imported reference report was preserved.")
                else:
                    conn.execute("RELEASE source_reference_snapshot")
            # Payment Sheet is a complete row-numbered register. Once a clean
            # import succeeds, remove rows absent from this snapshot (do not infer
            # missing amounts or treat the register as payment proof).
            if source_type == "payment_sheet_register" and counts["errors"] == 0 and counts["skipped"] == 0:
                current_rows = sorted({n for _, r in df.iterrows() if (n := _source_row_number(r, cmap)) is not None})
                if current_rows:
                    marks = ",".join("?" for _ in current_rows)
                    conn.execute(f"DELETE FROM payment_sheet_register WHERE source_row IS NULL OR source_row NOT IN ({marks})", current_rows)
                    # Keep a single row for each source serial if an older import
                    # already created duplicates; distinct serials with a reused CPSMS code remain.
                    conn.execute("""DELETE FROM payment_sheet_register WHERE register_row_id NOT IN (
                        SELECT register_row_id FROM (
                            SELECT register_row_id, ROW_NUMBER() OVER (PARTITION BY source_row ORDER BY updated_at DESC, created_at DESC) AS rn
                            FROM payment_sheet_register
                        ) WHERE rn=1
                    )""")
            skip_note = f"{counts['skipped']} row(s) safely skipped because no reliable Application Number / link key was present." if counts["skipped"] else ""
            notes = " | ".join(x for x in [skip_note, *row_errors] if x)
            if snapshot_rejected:
                batch_status = "Snapshot rejected - existing membership preserved"
            elif counts["errors"]:
                batch_status = "Completed with errors"
            elif counts["skipped"]:
                batch_status = "Completed with skips"
            else:
                batch_status = "Completed"
            conn.execute(
                "UPDATE import_batches SET inserted_rows=?,updated_rows=?,unchanged_rows=?,skipped_rows=?,error_rows=?,status=?,notes=? WHERE batch_id=?",
                (counts["inserted"], counts["updated"], counts["unchanged"], counts["skipped"], counts["errors"],
                 batch_status, notes, batch_id),
            )
            # Batch uploads defer expensive cross-register reconciliation until all
            # selected files have been ingested. Single-file actions still finalize.
            if finalize:
                _refresh_geo_dpr_links(conn)
                _refresh_payment_sheet_application_links(conn)
                rebuild_master(conn, db_path)
                sync_payment_sheet_aadhaar_to_master(conn)
                _refresh_data_issues(conn)
        except Exception:
            conn.execute("UPDATE import_batches SET status='Failed' WHERE batch_id=?", (batch_id,))
            raise
    return {"file_name": file_name, "source_type": source_type, "total": len(df), **counts,
            "status": batch_status, "notes": notes}


def _refresh_data_issues(conn: sqlite3.Connection) -> None:
    """Close legacy overlap warnings; current status is resolved by status_rules.

    The in_* flags are retained as evidence of source-export membership. They are
    not interpreted as simultaneous current statuses, so no new conflict issues
    are created from overlapping historical/source exports.
    """
    conn.execute(
        "UPDATE data_issues SET resolved=1, last_seen=? WHERE issue_type='STATUS_CONFLICT' AND resolved=0",
        (now_text(),),
    )


def _skipped_import_result(file_name: str, source_type: str, total: int, note: str) -> dict[str, Any]:
    return {"file_name": file_name, "source_type": source_type, "total": int(total or 0),
            "inserted": 0, "updated": 0, "unchanged": 0, "skipped": int(total or 0),
            "errors": 0, "status": "Skipped", "notes": note}


def import_file(db_path: str | Path, filename: str, payload: bytes, finalize: bool = True) -> list[dict[str, Any]]:
    base_name = Path(filename).stem.casefold().replace("-", "_").replace(" ", "_")
    # These are exports generated by this application, not portal source workbooks.
    system_export_markers = (
        "import_history", "importhistory", "pmay_nmrda_application_status_register",
        "pmay_nmrda_single_beneficiary_master", "pmay_nmrda_dpr_village_consolidated",
        "pmay_nmrda_geotagging_register", "pmay_nmrda_dashboard",
    )
    if any(marker in base_name for marker in system_export_markers):
        return [_skipped_import_result(filename, "system_report", 0,
                "System-generated Import History report is not re-imported.")]

    frames = read_upload(filename, payload)
    results = []
    for sheet_name, df in frames:
        sheet_key = norm_key(sheet_name)
        if sheet_key in {"instructions", "readme", "help", "legend", "notes"}:
            results.append(_skipped_import_result(f"{filename} [{sheet_name}]", "instructions", len(df),
                            "Instruction / help sheet ignored; data sheets are processed separately."))
            continue
        source_type = classify_dataframe(df, filename, sheet_name)
        # The companion SNAP reference sheet contains Aadhaar numbers and
        # duplicate-reference evidence. The main Total Amount Process sheet
        # already contains the REJECTED/RETURN status; do not import or retain
        # the sensitive reference sheet.
        if source_type == "unknown" and "snapfailedreference" in sheet_key:
            results.append(_skipped_import_result(f"{filename} [{sheet_name}]", "supporting_reference", len(df),
                            "Aadhaar-bearing SNAP reference sheet skipped; main-sheet statuses are retained."))
            continue
        result = import_dataframe(db_path, df, filename if len(frames) == 1 else f"{filename} [{sheet_name}]", source_type, sheet_name, finalize=finalize)
        results.append(result)
    return results


def import_files(db_path: str | Path, upload_files: list[tuple[str, bytes]]) -> list[dict[str, Any]]:
    """Import a selected set of files, then run cross-register reconciliation once.

    This prevents a large multi-file selection from rebuilding the full beneficiary
    master after every workbook, which previously caused long waits/timeouts.
    """
    results: list[dict[str, Any]] = []
    imported_any = False
    for filename, payload in upload_files:
        try:
            file_results = import_file(db_path, filename, payload, finalize=False)
            results.extend(file_results)
            imported_any = imported_any or any(r.get("status") not in {"Failed", "Skipped"} for r in file_results)
        except Exception as exc:
            results.append({
                "file_name": filename, "source_type": "read_error", "total": 0,
                "inserted": 0, "updated": 0, "unchanged": 0, "skipped": 0,
                "errors": 1, "status": "Failed",
                "notes": f"{type(exc).__name__}: {str(exc)[:350]}",
            })
    if imported_any:
        try:
            with connect(db_path) as conn:
                _refresh_geo_dpr_links(conn)
                _refresh_payment_sheet_application_links(conn)
                rebuild_master(conn, db_path)
                sync_payment_sheet_aadhaar_to_master(conn)
                _refresh_data_issues(conn)
        except Exception as exc:
            results.append({
                "file_name": "Batch reconciliation", "source_type": "finalization", "total": 0,
                "inserted": 0, "updated": 0, "unchanged": 0, "skipped": 0,
                "errors": 1, "status": "Failed",
                "notes": f"Final reconciliation failed: {type(exc).__name__}: {str(exc)[:350]}",
            })
    return results


def get_current_status(row: sqlite3.Row | dict[str, Any]) -> str:
    """Return the exclusive, source-precedence-resolved application status."""
    return resolve_application_status(row)
