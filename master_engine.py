from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from status_rules import resolve_application_status

MASTER_SCHEMA = """
CREATE TABLE IF NOT EXISTS beneficiary_master (
    master_id TEXT PRIMARY KEY,
    application_no TEXT UNIQUE,
    cpsms_codes_json TEXT NOT NULL DEFAULT '[]',
    linkage_status TEXT NOT NULL DEFAULT 'APPLICATION_RECORD',
    linkage_note TEXT,
    applicant_name TEXT,
    father_name TEXT,
    gender TEXT,
    category TEXT,
    marital_status TEXT,
    religion TEXT,
    age TEXT,
    household_income TEXT,
    special_focus_group TEXT,
    mobile_no TEXT,
    aadhaar_ciphertext TEXT,
    aadhaar_last4 TEXT,
    aadhaar_fingerprint TEXT,
    aadhaar_conflict INTEGER NOT NULL DEFAULT 0,
    state TEXT,
    district TEXT,
    taluka TEXT,
    village TEXT,
    ward_no TEXT,
    address TEXT,
    dpr_list TEXT,
    application_status TEXT,
    application_status_raw TEXT,
    submission_date TEXT,
    verification_date TEXT,
    rejected_reason TEXT,
    geo_stage_summary TEXT,
    geo_latest_date TEXT,
    geo_flag_summary TEXT,
    payment_process_rows INTEGER NOT NULL DEFAULT 0,
    payment_process_amount REAL NOT NULL DEFAULT 0,
    payment_rejected_rows INTEGER NOT NULL DEFAULT 0,
    payment_returned_rows INTEGER NOT NULL DEFAULT 0,
    payment_unclassified_rows INTEGER NOT NULL DEFAULT 0,
    payment_status_summary TEXT,
    source_files_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_master_app ON beneficiary_master(application_no);
CREATE INDEX IF NOT EXISTS idx_master_mobile ON beneficiary_master(mobile_no);
CREATE INDEX IF NOT EXISTS idx_master_name ON beneficiary_master(applicant_name);
CREATE INDEX IF NOT EXISTS idx_master_aadhaar_fp ON beneficiary_master(aadhaar_fingerprint);
CREATE INDEX IF NOT EXISTS idx_master_linkage ON beneficiary_master(linkage_status);
"""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def ensure_master_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(MASTER_SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(cpsms_payment_records)").fetchall()}
    migrations = {
        "aadhaar_ciphertext": "TEXT",
        "aadhaar_last4": "TEXT",
        "aadhaar_fingerprint": "TEXT",
        "aadhaar_conflict": "INTEGER NOT NULL DEFAULT 0",
        "village": "TEXT",
        "taluka": "TEXT",
        "address_line_3": "TEXT",
        "identity_match_status": "TEXT",
    }
    for name, definition in migrations.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE cpsms_payment_records ADD COLUMN {name} {definition}")


def _fernet(db_path: str | Path) -> tuple[Fernet, bytes]:
    env_key = os.environ.get("PMAY_PII_ENCRYPTION_KEY", "").strip()
    if env_key:
        key = env_key.encode("ascii")
    else:
        key_path = Path(db_path).parent / "security" / "pmay_pii.key"
        key_path.parent.mkdir(parents=True, exist_ok=True)
        if key_path.exists():
            key = key_path.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            key_path.write_bytes(key)
            try:
                os.chmod(key_path, 0o600)
            except OSError:
                pass
    raw = base64.urlsafe_b64decode(key)
    return Fernet(key), raw


def protect_aadhaar(db_path: str | Path, value: Any) -> tuple[str, str, str] | None:
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) != 12:
        return None
    f, raw_key = _fernet(db_path)
    encrypted = f.encrypt(digits.encode("ascii")).decode("ascii")
    fingerprint = hmac.new(raw_key, b"PMAY-AADHAAR:" + digits.encode("ascii"), hashlib.sha256).hexdigest()
    return encrypted, digits[-4:], fingerprint


def reveal_aadhaar(db_path: str | Path, encrypted: str | None) -> str:
    if not encrypted:
        return ""
    f, _ = _fernet(db_path)
    try:
        return f.decrypt(encrypted.encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError, UnicodeError):
        return ""


def mask_aadhaar(last4: Any) -> str:
    value = re.sub(r"\D", "", str(last4 or ""))[-4:]
    return f"XXXX-XXXX-{value}" if len(value) == 4 else "Not available"


def mask_mobile(value: Any) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    return f"XXXXXX{digits[-4:]}" if len(digits) >= 4 else "Not available"


def _person_key(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]", "", text)


def build_application_identity_index(conn: sqlite3.Connection) -> dict[str, dict[tuple[str, ...], list[str]]]:
    exact: dict[tuple[str, str, str], list[str]] = {}
    name_father: dict[tuple[str, str], list[str]] = {}
    rows = conn.execute("""
        SELECT a.application_no,
               COALESCE(NULLIF(a.applicant_name,''),NULLIF(b.name,''),'') AS nm,
               COALESCE(NULLIF(a.father_name,''),NULLIF(b.father_name,''),'') AS fn,
               COALESCE(NULLIF(a.category,''),NULLIF(b.category,''),'') AS cat
        FROM applications a LEFT JOIN beneficiaries b ON b.application_no=a.application_no
    """).fetchall()
    for r in rows:
        nk, fk, ck = _person_key(r[1]), _person_key(r[2]), _person_key(r[3])
        if nk and fk:
            name_father.setdefault((nk, fk), []).append(str(r[0]))
            if ck:
                exact.setdefault((nk, fk, ck), []).append(str(r[0]))
    return {"exact": exact, "name_father": name_father}


def _match_application(name: str, father: str, category: str,
                       identity_index: dict[str, dict[tuple[str, ...], list[str]]] | None) -> tuple[str, str, str]:
    nk, fk, ck = _person_key(name), _person_key(father), _person_key(category)
    if not nk or not fk or not identity_index:
        return "", "UNMATCHED_CPSMS", "Name/father name is insufficient for safe matching."
    strict = identity_index["exact"].get((nk, fk, ck), []) if ck else []
    if len(strict) == 1:
        return strict[0], "LINKED_EXACT_NAME_FATHER_CATEGORY", "Unique exact profile match on name, father name and category."
    if len(strict) > 1:
        return "", "NEEDS_REVIEW_MULTIPLE", "More than one application matched the same name/father/category."
    nf = identity_index["name_father"].get((nk, fk), [])
    if len(nf) == 1:
        return "", "NEEDS_REVIEW_CATEGORY", "Name and father name match, but category differs or is unavailable; manual review required."
    if len(nf) > 1:
        return "", "NEEDS_REVIEW_MULTIPLE", "Name and father name match more than one application; manual review required."
    return "", "UNMATCHED_CPSMS", "No unique application profile match was found."


def prepare_cpsms_profile(conn: sqlite3.Connection, data: dict[str, Any], file_name: str, db_path: str | Path,
                          identity_index: dict[str, dict[tuple[str, ...], list[str]]] | None = None) -> dict[str, Any]:
    app_no = str(data.get("application_no") or "").strip()
    status = "LINKED_APPLICATION_NUMBER" if app_no else ""
    note = "Application Number supplied in source workbook." if app_no else ""
    if not app_no:
        app_no, status, note = _match_application(
            str(data.get("beneficiary_name") or ""),
            str(data.get("father_husband_name") or ""), str(data.get("category") or ""), identity_index
        )
    if app_no:
        data["application_no"] = app_no
        dprs = [str(r[0]) for r in conn.execute("SELECT dpr_no FROM beneficiary_dpr WHERE application_no=? ORDER BY dpr_no", (app_no,)).fetchall()]
        if not data.get("dpr_no") and len(dprs) == 1:
            data["dpr_no"] = dprs[0]
    else:
        data["application_no"] = ""
    data["identity_match_status"] = status
    data["village"] = str(data.get("address_line_1") or "").strip()
    data["taluka"] = str(data.get("address_line_2") or "").strip()
    data["address_line_3"] = str(data.get("address_line_3") or "").strip()
    aadhaar = data.pop("aadhaar_raw", "")
    packed = protect_aadhaar(db_path, aadhaar)
    if packed:
        data["aadhaar_ciphertext"], data["aadhaar_last4"], data["aadhaar_fingerprint"] = packed
    else:
        data["aadhaar_ciphertext"] = ""
        data["aadhaar_last4"] = ""
        data["aadhaar_fingerprint"] = ""
    return data


def _json_add(existing: str | None, value: str) -> str:
    try:
        items = json.loads(existing or "[]")
        if not isinstance(items, list):
            items = []
    except Exception:
        items = []
    if value and value not in items:
        items.append(value)
    return json.dumps(items, ensure_ascii=False)


def _master_upsert(conn: sqlite3.Connection, master_id: str, values: dict[str, Any]) -> None:
    now = _now()
    old = conn.execute("SELECT * FROM beneficiary_master WHERE master_id=?", (master_id,)).fetchone()
    if old is None:
        values = dict(values)
        values["master_id"] = master_id
        values.setdefault("created_at", now)
        values["updated_at"] = now
        fields = list(values)
        conn.execute(f"INSERT INTO beneficiary_master({','.join(fields)}) VALUES({','.join('?' for _ in fields)})", [values[k] for k in fields])
        return
    old = dict(old)
    updates = {}
    for field, value in values.items():
        if field in {"master_id", "created_at"} or value is None or value == "":
            continue
        # Keep the stronger provenance marker when a profile workbook has enriched the master.
        if field == "linkage_status" and old.get("linkage_status") == "LINKED_PROFILE_EXCEL" and value == "LINKED_APPLICATION_NUMBER":
            continue
        if field == "linkage_note" and str(old.get("linkage_note") or "").startswith("Additional beneficiary details merged from profile Excel") and str(value).startswith("Merged from Application"):
            continue
        if field in {"aadhaar_ciphertext", "aadhaar_fingerprint", "aadhaar_last4"}:
            old_fp = str(old.get("aadhaar_fingerprint") or "")
            incoming_fp = str(values.get("aadhaar_fingerprint") or "")
            if old_fp and incoming_fp and old_fp != incoming_fp:
                updates["aadhaar_conflict"] = 1
                continue
            # Fernet uses a random nonce: equivalent Aadhaar values produce different ciphertexts.
            # Compare the HMAC fingerprint, not ciphertext bytes, to avoid false updates on re-import.
            if field == "aadhaar_ciphertext" and old_fp and incoming_fp == old_fp:
                continue
        if field in {"source_files_json", "cpsms_codes_json"}:
            try:
                items = json.loads(old.get(field) or "[]")
            except Exception:
                items = []
            try:
                incoming = json.loads(value) if isinstance(value, str) and value.startswith("[") else [value]
            except Exception:
                incoming = [value]
            if not isinstance(items, list): items = []
            if not isinstance(incoming, list): incoming = [incoming]
            for item in incoming:
                if item and item not in items: items.append(item)
            merged = json.dumps(items, ensure_ascii=False)
            if merged != old.get(field):
                updates[field] = merged
        elif str(old.get(field) if old.get(field) is not None else "") != str(value):
            updates[field] = value
    if updates:
        updates["updated_at"] = now
        sets = ",".join(f"{k}=?" for k in updates)
        conn.execute(f"UPDATE beneficiary_master SET {sets} WHERE master_id=?", [*updates.values(), master_id])


def _base_app_values(conn: sqlite3.Connection, app_no: str) -> dict[str, Any] | None:
    a = conn.execute("SELECT * FROM applications WHERE application_no=?", (app_no,)).fetchone()
    if not a:
        return None
    a = dict(a)
    b = conn.execute("SELECT * FROM beneficiaries WHERE application_no=?", (app_no,)).fetchone()
    b = dict(b) if b else {}
    geo = conn.execute("SELECT * FROM geo_tags WHERE application_no=? ORDER BY COALESCE(action_date,geotagged_date,created_at) DESC LIMIT 1", (app_no,)).fetchone()
    geo = dict(geo) if geo else {}
    dprs = [str(r[0]) for r in conn.execute("SELECT DISTINCT dpr_no FROM beneficiary_dpr WHERE application_no=? ORDER BY CAST(dpr_no AS INTEGER)", (app_no,)).fetchall()]
    stages = [str(r[0]) for r in conn.execute("SELECT DISTINCT construction_stage FROM geo_tags WHERE application_no=? AND COALESCE(construction_stage,'')<>'' ORDER BY construction_stage", (app_no,)).fetchall()]
    geo_flags = [str(r[0]) for r in conn.execute("SELECT DISTINCT flag FROM geo_tags WHERE application_no=? AND COALESCE(flag,'')<>'' ORDER BY flag", (app_no,)).fetchall()]
    pay = conn.execute("""
        SELECT
          SUM(CASE WHEN status_group='PROCESS_COMPLETED_LIST' THEN 1 ELSE 0 END) AS process_rows,
          SUM(CASE WHEN status_group='PROCESS_COMPLETED_LIST' THEN total_amount ELSE 0 END) AS process_amount,
          SUM(CASE WHEN status_group='REJECTED' THEN 1 ELSE 0 END) AS rejected_rows,
          SUM(CASE WHEN status_group='RETURNED' THEN 1 ELSE 0 END) AS returned_rows,
          SUM(CASE WHEN status_group IN ('NO_STATUS','PENDING') THEN 1 ELSE 0 END) AS unclassified_rows
        FROM cpsms_payment_records WHERE application_no=?
    """, (app_no,)).fetchone()
    status_summary = []
    if pay and pay["process_rows"]: status_summary.append(f"Process list: {int(pay['process_rows'])}")
    if pay and pay["rejected_rows"]: status_summary.append(f"Rejected: {int(pay['rejected_rows'])}")
    if pay and pay["returned_rows"]: status_summary.append(f"Returned: {int(pay['returned_rows'])}")
    if pay and pay["unclassified_rows"]: status_summary.append(f"No status: {int(pay['unclassified_rows'])}")
    status = resolve_application_status(a)
    return {
        "application_no": app_no,
        "applicant_name": a.get("applicant_name") or b.get("name") or geo.get("name") or "",
        "father_name": a.get("father_name") or b.get("father_name") or geo.get("father_name") or "",
        "gender": a.get("gender") or b.get("gender") or "",
        "category": a.get("category") or b.get("category") or "",
        "marital_status": a.get("marital_status") or b.get("marital_status") or "",
        "religion": a.get("religion") or "",
        "age": a.get("age") or "",
        "household_income": a.get("household_income") or "",
        "special_focus_group": a.get("special_focus_group") or "",
        "mobile_no": a.get("mobile_no") or b.get("mobile_no") or geo.get("mobile_no") or "",
        "state": b.get("state_name") or "Maharashtra",
        "district": b.get("district_name") or "",
        "taluka": a.get("taluka") or "",
        "village": a.get("village") or "",
        "ward_no": a.get("ward_no") or b.get("ward_code") or "",
        "address": a.get("address") or b.get("property_address") or geo.get("construction_site_address") or "",
        "dpr_list": ", ".join(dprs),
        "application_status": status,
        "application_status_raw": a.get("application_status_raw") or "",
        "submission_date": a.get("submission_date") or "",
        "verification_date": a.get("verification_date") or "",
        "rejected_reason": a.get("rejected_reason") or "",
        "geo_stage_summary": ", ".join(stages),
        "geo_latest_date": geo.get("action_date") or geo.get("geotagged_date") or "",
        "geo_flag_summary": ", ".join(geo_flags),
        "payment_process_rows": int(pay["process_rows"] or 0) if pay else 0,
        "payment_process_amount": float(pay["process_amount"] or 0) if pay else 0.0,
        "payment_rejected_rows": int(pay["rejected_rows"] or 0) if pay else 0,
        "payment_returned_rows": int(pay["returned_rows"] or 0) if pay else 0,
        "payment_unclassified_rows": int(pay["unclassified_rows"] or 0) if pay else 0,
        "payment_status_summary": ", ".join(status_summary),
        "linkage_status": "LINKED_APPLICATION_NUMBER",
        "linkage_note": "Merged from Application, Beneficiary, DPR and Geo-tagging sources.",
    }


def _sync_payment_to_master(conn: sqlite3.Connection, p: dict[str, Any]) -> None:
    app_no = str(p.get("application_no") or "").strip()
    fingerprint = str(p.get("aadhaar_fingerprint") or "").strip()
    cpsms = str(p.get("cpsms_beneficiary_code") or "").strip()
    category = str(p.get("category") or "").strip().upper()
    if app_no:
        master_id = f"APP:{app_no}"
        existing_master = conn.execute("SELECT * FROM beneficiary_master WHERE master_id=?", (master_id,)).fetchone()
        base = dict(existing_master) if existing_master else (_base_app_values(conn, app_no) or {"application_no": app_no, "linkage_status": p.get("identity_match_status") or "LINKED_APPLICATION_NUMBER"})
        if fingerprint:
            prior_external = conn.execute("SELECT aadhaar_ciphertext,aadhaar_last4,aadhaar_fingerprint,cpsms_codes_json,source_files_json FROM beneficiary_master WHERE aadhaar_fingerprint=? AND master_id LIKE 'EXT:%' LIMIT 1", (fingerprint,)).fetchone()
            if prior_external:
                for field in ("aadhaar_ciphertext", "aadhaar_last4", "aadhaar_fingerprint", "cpsms_codes_json", "source_files_json"):
                    if not base.get(field): base[field] = prior_external[field]
    elif fingerprint:
        master_id = f"EXT:AADHAAR:{fingerprint}"
        base = {}
    else:
        token = hashlib.sha256(f"{cpsms}|{category}".encode()).hexdigest()
        master_id = f"EXT:CPSMS:{token}"
        base = {}
    if not conn.execute("SELECT 1 FROM beneficiary_master WHERE master_id=?", (master_id,)).fetchone():
        base.setdefault("linkage_status", p.get("identity_match_status") or "UNMATCHED_CPSMS")
    base.update({
        "application_no": app_no or None,
        "cpsms_codes_json": json.dumps([cpsms] if cpsms else [], ensure_ascii=False),
        "linkage_status": p.get("identity_match_status") or ("LINKED_APPLICATION_NUMBER" if app_no else "UNMATCHED_CPSMS"),
        "applicant_name": base.get("applicant_name") or p.get("beneficiary_name") or "",
        "father_name": base.get("father_name") or p.get("father_husband_name") or "",
        "category": base.get("category") or p.get("category") or "",
        "district": base.get("district") or p.get("district") or "",
        "village": base.get("village") or p.get("village") or "",
        "taluka": base.get("taluka") or p.get("taluka") or "",
        "aadhaar_ciphertext": p.get("aadhaar_ciphertext") or "",
        "aadhaar_last4": p.get("aadhaar_last4") or "",
        "aadhaar_fingerprint": fingerprint,
        "source_files_json": json.dumps([p.get("source_file")] if p.get("source_file") else [], ensure_ascii=False),
    })
    if not app_no:
        base["address"] = ", ".join(x for x in [str(p.get("address_line_1") or "").strip(), str(p.get("address_line_2") or "").strip(), str(p.get("address_line_3") or "").strip(), str(p.get("district") or "").strip()] if x)
    # A conflicting Aadhaar on one application is not silently replaced.
    existing = conn.execute("SELECT aadhaar_fingerprint FROM beneficiary_master WHERE master_id=?", (master_id,)).fetchone()
    if existing and existing[0] and fingerprint and existing[0] != fingerprint:
        base["aadhaar_fingerprint"] = ""
        base["aadhaar_ciphertext"] = ""
        base["aadhaar_last4"] = ""
        base["aadhaar_conflict"] = 1
    _master_upsert(conn, master_id, base)


def sync_payment_sheet_aadhaar_to_master(conn: sqlite3.Connection) -> int:
    """Copy only validated encrypted Aadhaar from linked Payment Sheet rows to the master.

    The raw value is never stored. Unlinked CPSMS rows stay in the register for review.
    """
    rows = conn.execute(
        "SELECT application_no,aadhaar_ciphertext,aadhaar_last4,aadhaar_fingerprint,aadhaar_conflict "
        "FROM payment_sheet_register WHERE COALESCE(application_no,'')<>'' "
        "AND COALESCE(aadhaar_fingerprint,'')<>''"
    ).fetchall()
    changed = 0
    for row in rows:
        master_id = f"APP:{str(row['application_no']).strip()}"
        master = conn.execute(
            "SELECT aadhaar_ciphertext,aadhaar_last4,aadhaar_fingerprint,aadhaar_conflict "
            "FROM beneficiary_master WHERE master_id=?", (master_id,)
        ).fetchone()
        if not master:
            continue
        old_fp = str(master['aadhaar_fingerprint'] or '')
        new_fp = str(row['aadhaar_fingerprint'] or '')
        if row['aadhaar_conflict'] or (old_fp and new_fp and old_fp != new_fp):
            conn.execute("UPDATE beneficiary_master SET aadhaar_conflict=1,updated_at=? WHERE master_id=?", (_now(), master_id))
            changed += 1
        elif not old_fp and new_fp:
            conn.execute(
                "UPDATE beneficiary_master SET aadhaar_ciphertext=?,aadhaar_last4=?,aadhaar_fingerprint=?,updated_at=? WHERE master_id=?",
                (row['aadhaar_ciphertext'], row['aadhaar_last4'], new_fp, _now(), master_id),
            )
            changed += 1
    return changed


def rebuild_master(conn: sqlite3.Connection, db_path: str | Path) -> None:
    """Rebuild one canonical beneficiary row per Application Number and retain unlinked CPSMS profiles separately."""
    ensure_master_schema(conn)
    rows = conn.execute("""
        SELECT a.application_no,
          COALESCE(NULLIF(a.applicant_name,''),NULLIF(b.name,''),NULLIF(g.name,''),'') AS applicant_name,
          COALESCE(NULLIF(a.father_name,''),NULLIF(b.father_name,''),NULLIF(g.father_name,''),'') AS father_name,
          COALESCE(NULLIF(a.gender,''),NULLIF(b.gender,''),'') AS gender,
          COALESCE(NULLIF(a.category,''),NULLIF(b.category,''),'') AS category,
          COALESCE(NULLIF(a.marital_status,''),NULLIF(b.marital_status,''),'') AS marital_status,
          COALESCE(NULLIF(a.religion,''),'') AS religion, COALESCE(NULLIF(a.age,''),'') AS age,
          COALESCE(NULLIF(a.household_income,''),'') AS household_income,
          COALESCE(NULLIF(a.special_focus_group,''),'') AS special_focus_group,
          COALESCE(NULLIF(a.mobile_no,''),NULLIF(b.mobile_no,''),NULLIF(g.mobile_no,''),'') AS mobile_no,
          COALESCE(NULLIF(b.state_name,''),'Maharashtra') AS state,
          COALESCE(NULLIF(b.district_name,''),'') AS district,
          COALESCE(NULLIF(a.taluka,''),'') AS taluka,
          COALESCE(NULLIF(a.village,''),'') AS village,
          COALESCE(NULLIF(a.ward_no,''),NULLIF(b.ward_code,''),'') AS ward_no,
          COALESCE(NULLIF(a.address,''),NULLIF(b.property_address,''),NULLIF(g.construction_site_address,''),'') AS address,
          COALESCE(d.dpr_list,'') AS dpr_list,
          COALESCE(geo.geo_stage_summary,'') AS geo_stage_summary,
          COALESCE(geo.geo_latest_date,'') AS geo_latest_date,
          COALESCE(geo.geo_flag_summary,'') AS geo_flag_summary,
          COALESCE(pay.payment_process_rows,0) AS payment_process_rows,
          COALESCE(pay.payment_process_amount,0) AS payment_process_amount,
          COALESCE(pay.payment_rejected_rows,0) AS payment_rejected_rows,
          COALESCE(pay.payment_returned_rows,0) AS payment_returned_rows,
          COALESCE(pay.payment_unclassified_rows,0) AS payment_unclassified_rows,
          COALESCE(pay.payment_status_summary,'') AS payment_status_summary,
          a.application_status_raw, a.submission_date, a.verification_date, a.rejected_reason,
          a.in_received,a.in_verified,a.in_pending,a.in_rejected,a.in_withdrawn
        FROM applications a
        LEFT JOIN beneficiaries b ON b.application_no=a.application_no
        LEFT JOIN geo_tags g ON g.geo_id=(SELECT geo_id FROM geo_tags gx WHERE gx.application_no=a.application_no ORDER BY COALESCE(gx.action_date,gx.geotagged_date,gx.created_at) DESC LIMIT 1)
        LEFT JOIN (SELECT application_no,GROUP_CONCAT(DISTINCT dpr_no) AS dpr_list FROM beneficiary_dpr GROUP BY application_no) d ON d.application_no=a.application_no
        LEFT JOIN (SELECT application_no,GROUP_CONCAT(DISTINCT construction_stage) AS geo_stage_summary,
                          MAX(COALESCE(action_date,geotagged_date,created_at)) AS geo_latest_date,
                          GROUP_CONCAT(DISTINCT flag) AS geo_flag_summary
                   FROM geo_tags GROUP BY application_no) geo ON geo.application_no=a.application_no
        LEFT JOIN (SELECT application_no,
                          SUM(CASE WHEN status_group='PROCESS_COMPLETED_LIST' THEN 1 ELSE 0 END) AS payment_process_rows,
                          SUM(CASE WHEN status_group='PROCESS_COMPLETED_LIST' THEN total_amount ELSE 0 END) AS payment_process_amount,
                          SUM(CASE WHEN status_group='REJECTED' THEN 1 ELSE 0 END) AS payment_rejected_rows,
                          SUM(CASE WHEN status_group='RETURNED' THEN 1 ELSE 0 END) AS payment_returned_rows,
                          SUM(CASE WHEN status_group IN ('NO_STATUS','PENDING') THEN 1 ELSE 0 END) AS payment_unclassified_rows,
                          GROUP_CONCAT(DISTINCT status_group) AS payment_status_summary
                   FROM cpsms_payment_records WHERE COALESCE(application_no,'')<>'' GROUP BY application_no) pay ON pay.application_no=a.application_no
    """).fetchall()
    for r in rows:
        d = dict(r)
        app_no = str(d["application_no"])
        status = resolve_application_status(d)
        for flag_name in ("in_verified", "in_pending", "in_rejected", "in_withdrawn", "in_received"):
            d.pop(flag_name, None)
        d["application_status"] = status
        d["linkage_status"] = "LINKED_APPLICATION_NUMBER"
        d["linkage_note"] = "Merged from Application, Beneficiary, DPR, Geo-tagging and CPSMS sources."
        old = conn.execute("SELECT aadhaar_ciphertext,aadhaar_last4,aadhaar_fingerprint,aadhaar_conflict,cpsms_codes_json,source_files_json FROM beneficiary_master WHERE master_id=?", (f"APP:{app_no}",)).fetchone()
        if old:
            for f in ("aadhaar_ciphertext","aadhaar_last4","aadhaar_fingerprint","aadhaar_conflict","cpsms_codes_json","source_files_json"):
                d[f] = old[f]
        _master_upsert(conn, f"APP:{app_no}", d)

    payment_rows = conn.execute("SELECT * FROM cpsms_payment_records ORDER BY payment_record_id").fetchall()
    active_ext = set()
    for row in payment_rows:
        p = dict(row)
        if not p.get("application_no"):
            if p.get("aadhaar_fingerprint"):
                active_ext.add("EXT:AADHAAR:" + str(p["aadhaar_fingerprint"]))
            else:
                token = hashlib.sha256(f"{p.get('cpsms_beneficiary_code','')}|{p.get('category','')}".encode()).hexdigest()
                active_ext.add("EXT:CPSMS:" + token)
        _sync_payment_to_master(conn, p)
    current_ext = {r[0] for r in conn.execute("SELECT master_id FROM beneficiary_master WHERE master_id LIKE 'EXT:%'").fetchall()}
    for stale in current_ext - active_ext:
        conn.execute("DELETE FROM beneficiary_master WHERE master_id=?", (stale,))


def upsert_profile_row(conn: sqlite3.Connection, data: dict[str, Any], db_path: str | Path, file_name: str) -> str:
    app_no = str(data.get("application_no") or "").strip()
    if not app_no:
        raise ValueError("Application Number is required to link a beneficiary profile Excel.")
    exists = conn.execute("SELECT 1 FROM applications WHERE application_no=? UNION SELECT 1 FROM beneficiaries WHERE application_no=? LIMIT 1", (app_no, app_no)).fetchone()
    if not exists:
        raise ValueError("Application Number was not found in the PMAY application/beneficiary register.")
    packed = protect_aadhaar(db_path, data.get("aadhaar_raw")) if data.get("aadhaar_raw") else None
    values = _base_app_values(conn, app_no) or {"application_no": app_no}
    values.update({
        k: v for k, v in data.items()
        if k in {"applicant_name", "father_name", "gender", "category", "marital_status", "religion", "age", "household_income", "special_focus_group", "mobile_no", "district", "taluka", "village", "ward_no", "address"} and v
    })
    values["linkage_status"] = "LINKED_PROFILE_EXCEL"
    values["linkage_note"] = "Additional beneficiary details merged from profile Excel."
    values["source_files_json"] = json.dumps([file_name], ensure_ascii=False)
    if packed:
        values["aadhaar_ciphertext"], values["aadhaar_last4"], values["aadhaar_fingerprint"] = packed
    master_id = f"APP:{app_no}"
    before_row = conn.execute("SELECT * FROM beneficiary_master WHERE master_id=?", (master_id,)).fetchone()
    before = dict(before_row) if before_row else {}
    _master_upsert(conn, master_id, values)
    after_row = conn.execute("SELECT * FROM beneficiary_master WHERE master_id=?", (master_id,)).fetchone()
    after = dict(after_row) if after_row else {}
    changed = any(
        k not in {"created_at", "updated_at"} and str(before.get(k) or "") != str(after.get(k) or "")
        for k in values
    )
    return "updated" if changed else "unchanged"
