"""Stage-based PMAY installment verification and payment queues.

Rules configured from the officer's instructions:
- Installment 1: Grounding/Excavation AND Foundation completed; target ₹1,00,000.
- Installment 2: Lintel completed; target ₹1,00,000.
- Final installment: Roof completed; amount is entered from the approved sanction.
- Only a verified beneficiary enters the Payment to Make queue.
- The PAYMENT SHEET-2318(4).xls source is treated as user-confirmed completed-payment
  evidence for NOC receipt, but only when the CPSMS code has an exact Master identity match.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from pmay_engine import connect
from status_rules import status_case_sql

SOURCE_PAYMENT_FILE = "PAYMENT SHEET-2318(4).xls"
FIRST_INSTALLMENT_AMOUNT = 100000.0
SECOND_INSTALLMENT_AMOUNT = 100000.0

INSTALLMENTS = [
    {
        "code": "I1",
        "label": "First Installment",
        "label_mr": "पहिला हप्ता",
        "required_stages": ("Grounding/Excavation", "Foundation"),
        "expected_amount": FIRST_INSTALLMENT_AMOUNT,
        "eligibility_text": "Grounding/Excavation + Foundation Approved",
    },
    {
        "code": "I2",
        "label": "Second Installment",
        "label_mr": "दुसरा हप्ता",
        "required_stages": ("Lintel",),
        "expected_amount": SECOND_INSTALLMENT_AMOUNT,
        "eligibility_text": "Lintel Approved",
    },
    {
        "code": "IF",
        "label": "Final Installment",
        "label_mr": "अंतिम हप्ता",
        "required_stages": ("Roof",),
        "expected_amount": None,
        "eligibility_text": "Roof Approved; amount as per sanction",
    },
]

STAGE_ALIASES = {
    "GROUNDING": "Grounding/Excavation",
    "GROUNDING/EXCAVATION": "Grounding/Excavation",
    "EXCAVATION": "Grounding/Excavation",
    "FOUNDATION": "Foundation",
    "LINTEL": "Lintel",
    "ROOF": "Roof",
}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _norm_stage(value: Any) -> str:
    key = str(value or "").strip().upper()
    return STAGE_ALIASES.get(key, "")


def init_installment_workflow(db_path: str | Path) -> None:
    """Create workflow and audit tables without altering PMAY source registers."""
    with connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS installment_workflow (
                application_no TEXT NOT NULL,
                installment_code TEXT NOT NULL,
                expected_amount REAL,
                paid_amount REAL NOT NULL DEFAULT 0,
                verification_status TEXT NOT NULL DEFAULT 'PENDING'
                    CHECK (verification_status IN ('PENDING','VERIFIED')),
                payment_status TEXT NOT NULL DEFAULT 'PENDING'
                    CHECK (payment_status IN ('PENDING','READY_TO_PAY','PARTIAL','PAID')),
                verified_by TEXT NOT NULL DEFAULT '',
                verified_at TEXT,
                last_payment_date TEXT,
                transaction_reference TEXT NOT NULL DEFAULT '',
                source_file TEXT NOT NULL DEFAULT '',
                remarks TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (application_no, installment_code)
            );
            CREATE INDEX IF NOT EXISTS idx_installment_status
                ON installment_workflow(installment_code, verification_status, payment_status);
            CREATE TABLE IF NOT EXISTS installment_workflow_history (
                history_id INTEGER PRIMARY KEY AUTOINCREMENT,
                application_no TEXT NOT NULL,
                installment_code TEXT NOT NULL,
                action TEXT NOT NULL,
                old_verification_status TEXT,
                new_verification_status TEXT,
                old_payment_status TEXT,
                new_payment_status TEXT,
                amount REAL,
                operator TEXT NOT NULL DEFAULT '',
                source_file TEXT NOT NULL DEFAULT '',
                reference TEXT NOT NULL DEFAULT '',
                remarks TEXT NOT NULL DEFAULT '',
                changed_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS payment_generation_reservations (
                reservation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id TEXT NOT NULL,
                application_no TEXT NOT NULL,
                installment_code TEXT NOT NULL,
                reserved_amount REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'ACTIVE'
                    CHECK (status IN ('ACTIVE','RELEASED','PAID')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                released_by TEXT NOT NULL DEFAULT '',
                release_reason TEXT NOT NULL DEFAULT ''
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_active_payment_reservation
                ON payment_generation_reservations(application_no,installment_code)
                WHERE status='ACTIVE';
            CREATE INDEX IF NOT EXISTS idx_payment_reservation_batch
                ON payment_generation_reservations(batch_id,status);
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_installment_app_code_queue ON installment_workflow(application_no,installment_code,verification_status,payment_status)")


def sync_completed_payment_sheet_to_noc(
    db_path: str | Path,
    source_label: str = SOURCE_PAYMENT_FILE,
    updated_by: str = "PAYMENT_SHEET_2318_IMPORT",
) -> dict[str, int]:
    """Use exact Master-matched payment-sheet rows to mark NOC Received and seed I1.

    Ambiguous / unmatched rows are counted for review and never auto-linked.
    This is an officer-designated workflow interpretation, not an assertion that
    the amount sheet contains bank UTR or independent bank-statement confirmation.
    """
    init_installment_workflow(db_path)
    now = _now()
    exact_rows = 0
    full_paid = 0
    partial_paid = 0
    unpaid_count = 0
    changed_noc = 0
    changed_payment = 0

    with connect(db_path) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='payment_sheet_register'"
        ).fetchone()
        if not exists:
            return {"exact_matched_applications": 0, "noc_marked_received": 0, "first_installment_paid": 0,
                    "first_installment_partial": 0, "first_installment_unpaid": 0,
                    "identity_review_rows": 0, "unmatched_rows": 0, "reused_code_rows": 0}

        # The uploaded (4) workbook was checked to be byte-identical to the
        # (3) snapshot already in this v9.5.3 database. Only exact identity matches
        # are accepted; the reused-code and mismatch groups remain review queues.
        app_status_sql = status_case_sql("a")
        rows = conn.execute(
            f"""SELECT p.application_no, p.cpsms_beneficiary_code, p.total_amount, p.source_file
               FROM payment_sheet_register p
               LEFT JOIN applications a ON a.application_no=p.application_no
               WHERE p.identity_review_status='MATCHED_TO_MASTER'
                 AND COALESCE(p.application_no,'')<>''
                 AND TRIM(p.application_no)<>''
                 AND COALESCE(p.source_file,'') LIKE 'PAYMENT SHEET-2318%'
                 AND (a.application_no IS NULL OR ({app_status_sql}) NOT IN ('Rejected','Withdrawn'))
               ORDER BY p.application_no"""
        ).fetchall()
        # Collapse to one application even if a future payment workbook repeats a code.
        by_app: dict[str, dict[str, Any]] = {}
        for row in rows:
            app_no = str(row["application_no"]).strip()
            if not app_no:
                continue
            item = by_app.setdefault(app_no, {"amount": 0.0, "codes": [], "source_file": str(row["source_file"] or "")})
            item["amount"] += float(row["total_amount"] or 0)
            item["codes"].append(str(row["cpsms_beneficiary_code"] or ""))

        review_count = int(conn.execute(
            """SELECT COUNT(*) FROM payment_sheet_register
               WHERE COALESCE(source_file,'') LIKE 'PAYMENT SHEET-2318%'
                 AND identity_review_status='IDENTITY_MISMATCH_REVIEW'"""
        ).fetchone()[0])
        unmatched_count = int(conn.execute(
            """SELECT COUNT(*) FROM payment_sheet_register
               WHERE COALESCE(source_file,'') LIKE 'PAYMENT SHEET-2318%'
                 AND identity_review_status='APPLICATION_NOT_FOUND'"""
        ).fetchone()[0])
        reused_count = int(conn.execute(
            """SELECT COUNT(*) FROM payment_sheet_register
               WHERE COALESCE(source_file,'') LIKE 'PAYMENT SHEET-2318%'
                 AND identity_review_status='MASTER_MATCH_IN_REUSED_CODE_GROUP'"""
        ).fetchone()[0])

        for app_no, item in by_app.items():
            exact_rows += 1
            amount = min(max(float(item["amount"]), 0.0), FIRST_INSTALLMENT_AMOUNT)
            is_full = amount >= FIRST_INSTALLMENT_AMOUNT
            is_partial = 0 < amount < FIRST_INSTALLMENT_AMOUNT
            if is_full:
                full_paid += 1
            elif is_partial:
                partial_paid += 1
            else:
                unpaid_count += 1

            # NOC status is changed only for a unique, exact Master match.
            old = conn.execute(
                "SELECT noc_status, received_date, reference_no, remarks FROM noc_tracking WHERE application_no=?",
                (app_no,),
            ).fetchone()
            # Never overwrite an officer's later manual change. A seeded Pending
            # row has no history; a manually reverted Pending row has a history entry.
            manual_history = conn.execute(
                "SELECT 1 FROM noc_status_history WHERE application_no=? LIMIT 1", (app_no,)
            ).fetchone() if old is not None else None
            can_apply_source = old is None or (old["noc_status"] != "Received" and manual_history is None)
            source_remark = (
                f"NOC marked Received from officer-designated completed-payment workbook {source_label}; "
                "exact Master identity match. Workbook does not supply NOC certificate number/date."
            )
            if can_apply_source:
                if old is not None:
                    conn.execute(
                        """UPDATE noc_tracking SET noc_status='Received', received_date=NULL,
                           reference_no='', remarks=?, updated_by=?, updated_at=? WHERE application_no=?""",
                        (source_remark, updated_by, now, app_no),
                    )
                    old_status = old["noc_status"]
                else:
                    conn.execute(
                        """INSERT OR IGNORE INTO noc_tracking(
                           application_no,noc_status,received_date,gram_panchayat,reference_no,remarks,
                           updated_by,created_at,updated_at)
                           VALUES(?,'Received',NULL,'','',?,?,?,?)""",
                        (app_no, source_remark, updated_by, now, now),
                    )
                    old_status = None
                conn.execute(
                    """INSERT INTO noc_status_history(
                       application_no,old_status,new_status,received_date,gram_panchayat,
                       reference_no,remarks,updated_by,updated_at)
                       VALUES(?,?,'Received',NULL,'','',?,?,?)""",
                    (app_no, old_status, source_remark, updated_by, now),
                )
                changed_noc += 1

            # The payment workbook carries the first installment amount. A ₹60,000
            # row is treated as a partial credit and leaves ₹40,000 due; a ₹100,000
            # row is treated as complete. The source does not provide UTR/date.
            old_pay = conn.execute(
                "SELECT expected_amount,paid_amount,verification_status,payment_status,verified_by,verified_at,source_file,remarks FROM installment_workflow WHERE application_no=? AND installment_code='I1'",
                (app_no,),
            ).fetchone()
            prior_paid = float(old_pay["paid_amount"] or 0) if old_pay else 0.0
            paid_amount = max(prior_paid, amount)
            pay_status = "PAID" if paid_amount >= FIRST_INSTALLMENT_AMOUNT else ("PARTIAL" if paid_amount > 0 else "PENDING")
            ver_status = "VERIFIED" if pay_status == "PAID" else (old_pay["verification_status"] if old_pay else "PENDING")
            remark = f"Amount accepted as completed-payment evidence per officer instruction; listed amount ₹{paid_amount:,.0f}. UTR/date not supplied in source."
            changed = (old_pay is None or
                       abs(float(old_pay["paid_amount"] or 0) - paid_amount) > 0.001 or
                       old_pay["payment_status"] != pay_status or
                       old_pay["verification_status"] != ver_status)
            conn.execute(
                """INSERT INTO installment_workflow(
                   application_no,installment_code,expected_amount,paid_amount,verification_status,
                   payment_status,verified_by,verified_at,last_payment_date,transaction_reference,
                   source_file,remarks,created_at,updated_at)
                   VALUES(?,'I1',?,? ,?,?,?, ?,NULL,'',?,?,?,?)
                   ON CONFLICT(application_no,installment_code) DO UPDATE SET
                     expected_amount=excluded.expected_amount,
                     paid_amount=MAX(installment_workflow.paid_amount,excluded.paid_amount),
                     verification_status=CASE WHEN excluded.payment_status='PAID' THEN 'VERIFIED' ELSE installment_workflow.verification_status END,
                     payment_status=CASE WHEN MAX(installment_workflow.paid_amount,excluded.paid_amount)>=excluded.expected_amount THEN 'PAID'
                                         WHEN MAX(installment_workflow.paid_amount,excluded.paid_amount)>0 THEN 'PARTIAL'
                                         ELSE installment_workflow.payment_status END,
                     source_file=excluded.source_file,remarks=excluded.remarks,updated_at=excluded.updated_at""",
                (app_no, FIRST_INSTALLMENT_AMOUNT, paid_amount, ver_status, pay_status,
                 updated_by if pay_status == "PAID" else (old_pay["verified_by"] if old_pay else ""),
                 now if pay_status == "PAID" else (old_pay["verified_at"] if old_pay else None),
                 source_label, remark, now, now),
            )
            if changed:
                changed_payment += 1
                conn.execute(
                    """INSERT INTO installment_workflow_history(
                       application_no,installment_code,action,old_verification_status,
                       new_verification_status,old_payment_status,new_payment_status,amount,
                       operator,source_file,reference,remarks,changed_at)
                       VALUES(?,'I1','PAYMENT_SHEET_SYNC',?,?,?,?,?,?,?,?,?,?)""",
                    (app_no,
                     old_pay["verification_status"] if old_pay else None, ver_status,
                     old_pay["payment_status"] if old_pay else None, pay_status,
                     paid_amount, updated_by, source_label, "", remark, now),
                )

    return {
        "exact_matched_applications": exact_rows,
        "noc_marked_received": changed_noc,
        "first_installment_paid": full_paid,
        "first_installment_partial": partial_paid,
        "first_installment_unpaid": unpaid_count,
        "identity_review_rows": review_count,
        "unmatched_rows": unmatched_count,
        "reused_code_rows": reused_count,
    }


def get_assistance_cap(db_path: str | Path) -> float:
    """Return the configured total assistance ceiling per beneficiary (default ₹2.5 lakh)."""
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT setting_value FROM fund_settings WHERE setting_key='assistance_per_beneficiary'"
        ).fetchone()
    try:
        value = float(row[0]) if row and row[0] not in (None, "") else 250000.0
    except (TypeError, ValueError):
        value = 250000.0
    return value if value > 0 else 250000.0


def _cumulative_assistance_usage(conn, application_no: str, exclude_installment: str | None = None) -> float:
    """Actual paid plus unpaid balances already verified for this beneficiary."""
    rows = conn.execute(
        """SELECT installment_code,expected_amount,paid_amount,verification_status
           FROM installment_workflow WHERE application_no=?""",
        (application_no,),
    ).fetchall()
    used = 0.0
    for row in rows:
        paid = max(float(row["paid_amount"] or 0.0), 0.0)
        used += paid
        # Include verified outstanding instalments as reserved assistance so
        # verifying a later stage cannot exceed the beneficiary's total ceiling.
        if row["verification_status"] == "VERIFIED" and row["expected_amount"] is not None:
            expected = max(float(row["expected_amount"] or 0.0), 0.0)
            used += max(expected - paid, 0.0)
    return used


def _get_stage_map(db_path: str | Path) -> dict[str, set[str]]:
    with connect(db_path) as conn:
        rows = conn.execute(
            """SELECT application_no,construction_stage FROM geo_tags
               WHERE UPPER(TRIM(COALESCE(flag,''))) IN ('APPROVED','VERIFIED','VALID')"""
        ).fetchall()
    stage_map: dict[str, set[str]] = {}
    for row in rows:
        key = _norm_stage(row["construction_stage"])
        if key:
            stage_map.setdefault(str(row["application_no"]), set()).add(key)
    return stage_map


_MAPPING_REVIEW_MARKERS = {"", "not mapped", "not available", "unknown", "multiple / review", "none", "nan"}

def _location_mapping_is_complete(taluka: Any, village: Any) -> bool:
    t = str(taluka or "").strip().casefold()
    v = str(village or "").strip().casefold()
    return bool(t and v and t not in _MAPPING_REVIEW_MARKERS and v not in _MAPPING_REVIEW_MARKERS)


def get_cpsms_identity_conflicts(conn: sqlite3.Connection) -> tuple[dict[str, str], set[str]]:
    """Find CPSMS beneficiary codes reused across multiple Application Numbers.

    Also honours explicit reused-code flags from the payment-sheet importer.
    Returns application-number review reasons and the set of conflicted codes.
    """
    code_apps: dict[str, set[str]] = {}
    reused_codes: set[str] = set()
    tables = {str(row[0]) for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()}

    if "payment_sheet_register" in tables:
        columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(payment_sheet_register)").fetchall()}
        required = {"cpsms_beneficiary_code", "application_no"}
        if required.issubset(columns):
            select_status = ",identity_review_status" if "identity_review_status" in columns else ""
            for row in conn.execute(
                f"SELECT cpsms_beneficiary_code,application_no{select_status} "
                "FROM payment_sheet_register WHERE TRIM(COALESCE(cpsms_beneficiary_code,''))<>''"
            ).fetchall():
                code = str(row["cpsms_beneficiary_code"] or "").strip()
                app_no = str(row["application_no"] or "").strip()
                if app_no:
                    code_apps.setdefault(code, set()).add(app_no)
                if select_status and str(row["identity_review_status"] or "").upper() == "MASTER_MATCH_IN_REUSED_CODE_GROUP":
                    reused_codes.add(code)

    if "cpsms_payment_records" in tables:
        columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(cpsms_payment_records)").fetchall()}
        if {"cpsms_beneficiary_code", "application_no"}.issubset(columns):
            for row in conn.execute(
                "SELECT cpsms_beneficiary_code,application_no FROM cpsms_payment_records "
                "WHERE TRIM(COALESCE(cpsms_beneficiary_code,''))<>'' "
                "AND TRIM(COALESCE(application_no,''))<>''"
            ).fetchall():
                code = str(row["cpsms_beneficiary_code"] or "").strip()
                app_no = str(row["application_no"] or "").strip()
                if code and app_no:
                    code_apps.setdefault(code, set()).add(app_no)

    conflicted_codes = set(reused_codes)
    conflicted_codes.update(code for code, applications in code_apps.items() if len(applications) > 1)
    app_reasons: dict[str, str] = {}
    for code in conflicted_codes:
        app_numbers = sorted(code_apps.get(code, set()))
        reason = (
            f"CPSMS Beneficiary Code {code} is linked to multiple Application Numbers "
            f"({', '.join(app_numbers)}) or explicitly marked as reused; manual identity review required."
        )
        for app_no in app_numbers:
            app_reasons[app_no] = reason
    return app_reasons, conflicted_codes


def get_installment_records(db_path: str | Path) -> pd.DataFrame:
    """Return eligible DPR-beneficiary installment milestones and current payment state."""
    from noc_tracking import get_noc_records

    people = get_noc_records(db_path)
    if people.empty:
        return pd.DataFrame()
    people = people[people["record_type"].isin(["Applicant + Beneficiary", "Beneficiary"])].copy()
    if people.empty:
        return pd.DataFrame()

    with connect(db_path) as conn:
        saved_rows = conn.execute("SELECT * FROM installment_workflow").fetchall()
        reservations_exist = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='payment_generation_reservations'"
        ).fetchone() is not None
        reservation_rows = conn.execute(
            "SELECT application_no,installment_code FROM payment_generation_reservations WHERE status='ACTIVE'"
        ).fetchall() if reservations_exist else []
        cpsms_identity_review, _conflicted_cpsms_codes = get_cpsms_identity_conflicts(conn)
    saved = {(str(r["application_no"]), str(r["installment_code"])): dict(r) for r in saved_rows}
    active_reservations = {(str(r["application_no"]), str(r["installment_code"])) for r in reservation_rows}
    paid_by_app: dict[str, float] = {}
    committed_due_by_app: dict[str, float] = {}
    for saved_row in saved_rows:
        app_key = str(saved_row["application_no"])
        paid_value = max(float(saved_row["paid_amount"] or 0.0), 0.0)
        paid_by_app[app_key] = paid_by_app.get(app_key, 0.0) + paid_value
        if saved_row["verification_status"] == "VERIFIED" and saved_row["expected_amount"] is not None:
            committed_due_by_app[app_key] = committed_due_by_app.get(app_key, 0.0) + max(float(saved_row["expected_amount"] or 0.0) - paid_value, 0.0)
    assistance_cap = get_assistance_cap(db_path)
    stages = _get_stage_map(db_path)

    result: list[dict[str, Any]] = []
    for _, person in people.iterrows():
        app_no = str(person["application_no"])
        present = stages.get(app_no, set())
        if not present:
            continue
        for inst in INSTALLMENTS:
            required = set(inst["required_stages"])
            if not required.issubset(present):
                continue
            row = saved.get((app_no, inst["code"]), {})
            expected = row.get("expected_amount", inst["expected_amount"])
            if expected is not None:
                expected = float(expected)
            paid = float(row.get("paid_amount") or 0.0)
            balance = max(expected - paid, 0.0) if expected is not None else None
            verification = str(row.get("verification_status") or "PENDING")
            payment_status = str(row.get("payment_status") or ("PAID" if balance == 0 else "PENDING"))
            citizen_status = str(person.get("application_status") or "")
            in_dpr = str(person.get("dpr_list") or "Not in DPR").strip().casefold() not in {"", "not in dpr", "none", "nan"}
            is_verified_beneficiary = citizen_status == "Verified" and in_dpr
            taluka_value = person.get("taluka", "Not Mapped")
            village_value = person.get("village", "Not Mapped")
            location_mapped = _location_mapping_is_complete(taluka_value, village_value)

            if not is_verified_beneficiary:
                queue_status = "PMAY Verification / DPR Review Required"
            elif balance is not None and balance <= 0:
                queue_status = "Payment Completed"
            elif app_no in cpsms_identity_review:
                queue_status = "Mapping / Identity Review"
            elif not location_mapped:
                queue_status = "Mapping / Identity Review"
            else:
                # Include paid amount + previously verified outstanding balances.
                # If this record itself is not yet verified, add its requested
                # remaining installment to test the ₹2.5 lakh cumulative ceiling.
                used_before = paid_by_app.get(app_no, 0.0) + committed_due_by_app.get(app_no, 0.0)
                if verification == "VERIFIED":
                    projected_total = used_before
                else:
                    projected_total = used_before + max(float(balance or 0.0), 0.0)
                if projected_total > assistance_cap + 0.01:
                    queue_status = "Assistance Ceiling Review"
                elif verification != "VERIFIED":
                    # A completed stage creates verification eligibility, never a paid status.
                    queue_status = "Pending Verification"
                elif (app_no, inst["code"]) in active_reservations:
                    queue_status = "Payment File Prepared"
                else:
                    queue_status = "Payment to Make"

            result.append({
                "application_no": app_no,
                "beneficiary_name": person.get("applicant_name", ""),
                "taluka": taluka_value,
                "village": village_value,
                "mapping_status": "Mapping / Identity Review" if (app_no in cpsms_identity_review or not location_mapped) else "Mapped",
                "identity_review_reason": cpsms_identity_review.get(app_no, ""),
                "gram_panchayat": person.get("gram_panchayat", ""),
                "dpr": person.get("dpr_list", "Not in DPR"),
                "citizen_status": citizen_status,
                "noc_status": person.get("noc_status", "Pending"),
                "installment_code": inst["code"],
                "installment": inst["label"],
                "required_stages": " + ".join(inst["required_stages"]),
                "stage_completed": ", ".join(sorted(present, key=lambda x: ["Grounding/Excavation", "Foundation", "Lintel", "Roof"].index(x))),
                "expected_amount": expected,
                "paid_amount": paid,
                "balance_due": balance,
                "assistance_cap": assistance_cap,
                "projected_cumulative_assistance": (paid_by_app.get(app_no, 0.0) + committed_due_by_app.get(app_no, 0.0) + (0.0 if verification == "VERIFIED" else max(float(balance or 0.0), 0.0))),
                "verification_status": verification,
                "payment_status": payment_status,
                "payment_file_reserved": (app_no, inst["code"]) in active_reservations,
                "queue_status": queue_status,
                "verified_by": row.get("verified_by", ""),
                "verified_at": row.get("verified_at", ""),
                "payment_date": row.get("last_payment_date", ""),
                "transaction_reference": row.get("transaction_reference", ""),
                "source_file": row.get("source_file", ""),
                "remarks": row.get("remarks", ""),
            })
    columns = [
        "application_no", "beneficiary_name", "taluka", "village", "gram_panchayat", "mapping_status", "identity_review_reason", "dpr",
        "citizen_status", "noc_status", "installment_code", "installment", "required_stages",
        "stage_completed", "expected_amount", "paid_amount", "balance_due", "assistance_cap",
        "projected_cumulative_assistance", "verification_status", "payment_status",
        "payment_file_reserved", "queue_status", "verified_by", "verified_at", "payment_date",
        "transaction_reference", "source_file", "remarks",
    ]
    return pd.DataFrame(result, columns=columns)


def build_installment_summary(records: pd.DataFrame) -> pd.DataFrame:
    columns = ["Installment", "Eligible Records", "Mapping / Identity Review", "Assistance Ceiling Review", "Pending Verification", "Payment to Make", "Payment File Prepared", "Partially Paid", "Paid", "Sanction Amount To Enter", "Balance Due (₹)"]
    if records is None or records.empty:
        return pd.DataFrame(columns=columns)
    rows = []
    for code in ["I1", "I2", "IF"]:
        group = records[records["installment_code"] == code]
        inst_name = next((x["label"] for x in INSTALLMENTS if x["code"] == code), code)
        rows.append({
            "Installment": inst_name,
            "Eligible Records": int(group["application_no"].nunique()),
            "Mapping / Identity Review": int(group["queue_status"].eq("Mapping / Identity Review").sum()),
            "Assistance Ceiling Review": int(group["queue_status"].eq("Assistance Ceiling Review").sum()),
            "Pending Verification": int(group["queue_status"].eq("Pending Verification").sum()),
            "Payment to Make": int(group["queue_status"].eq("Payment to Make").sum()),
            "Payment File Prepared": int(group["queue_status"].eq("Payment File Prepared").sum()),
            "Partially Paid": int(group["payment_status"].eq("PARTIAL").sum()),
            "Paid": int(group["queue_status"].eq("Payment Completed").sum()),
            "Sanction Amount To Enter": int(pd.to_numeric(group["expected_amount"], errors="coerce").isna().sum()),
            "Balance Due (₹)": float(pd.to_numeric(group["balance_due"], errors="coerce").fillna(0).sum()),
        })
    return pd.DataFrame(rows, columns=columns)


def verify_installment(
    db_path: str | Path,
    application_no: str,
    installment_code: str,
    operator: str,
    expected_amount: float | None = None,
) -> None:
    """Verify an eligible beneficiary and add the selected installment to Payment to Make."""
    app_no = str(application_no or "").strip()
    if not app_no or installment_code not in {x["code"] for x in INSTALLMENTS}:
        raise ValueError("Select a valid Application Number and installment")
    inst = next(x for x in INSTALLMENTS if x["code"] == installment_code)
    if expected_amount is None:
        expected_amount = inst["expected_amount"]
    if expected_amount is None or float(expected_amount) <= 0:
        raise ValueError("Enter the approved sanctioned amount before verification")

    records = get_installment_records(db_path)
    match = records[(records["application_no"] == app_no) & (records["installment_code"] == installment_code)]
    if match.empty:
        raise ValueError("Application is not eligible for this installment based on approved geo-tag stages")
    person = match.iloc[0]
    if person["citizen_status"] != "Verified" or str(person["dpr"]).strip().casefold() in {"", "not in dpr", "none", "nan"}:
        raise ValueError("Only Verified PMAY beneficiaries present in a DPR can be added to Payment to Make")
    if person.get("mapping_status") != "Mapped":
        raise ValueError("Taluka / Village mapping is missing or conflicting. Resolve the mapping before payment verification.")
    if person.get("queue_status") == "Assistance Ceiling Review":
        cap = get_assistance_cap(db_path)
        raise ValueError(f"Cumulative assistance would exceed the configured ₹{cap:,.0f} per-beneficiary ceiling. Hold for sanction review.")
    if person.get("queue_status") != "Pending Verification":
        raise ValueError("This installment is not in the Pending Verification queue. Refresh the record before proceeding.")

    cap = get_assistance_cap(db_path)
    with connect(db_path) as cap_conn:
        cumulative_used = _cumulative_assistance_usage(cap_conn, app_no)
    current_balance = max(float(expected_amount) - float(person.get("paid_amount") or 0.0), 0.0)
    if cumulative_used + current_balance > cap + 0.01:
        raise ValueError(f"Cumulative assistance would exceed the configured ₹{cap:,.0f} per-beneficiary ceiling. Hold for sanction review.")

    now = _now()
    with connect(db_path) as conn:
        old = conn.execute(
            "SELECT * FROM installment_workflow WHERE application_no=? AND installment_code=?",
            (app_no, installment_code),
        ).fetchone()
        paid = float(old["paid_amount"] or 0) if old else 0.0
        old_ver = old["verification_status"] if old else "PENDING"
        old_pay = old["payment_status"] if old else "PENDING"
        new_pay = "PAID" if paid >= float(expected_amount) else ("PARTIAL" if paid > 0 else "READY_TO_PAY")
        conn.execute(
            """INSERT INTO installment_workflow(
               application_no,installment_code,expected_amount,paid_amount,verification_status,payment_status,
               verified_by,verified_at,last_payment_date,transaction_reference,source_file,remarks,created_at,updated_at)
               VALUES(?,?,?,?,? ,?,?,?,NULL,'','','',?,?)
               ON CONFLICT(application_no,installment_code) DO UPDATE SET
                 expected_amount=excluded.expected_amount,verification_status='VERIFIED',
                 payment_status=CASE WHEN installment_workflow.paid_amount>=excluded.expected_amount THEN 'PAID'
                                     WHEN installment_workflow.paid_amount>0 THEN 'PARTIAL' ELSE 'READY_TO_PAY' END,
                 verified_by=excluded.verified_by,verified_at=excluded.verified_at,updated_at=excluded.updated_at""",
            (app_no, installment_code, float(expected_amount), paid, "VERIFIED", new_pay,
             str(operator or "OFFICER")[:80], now, now, now),
        )
        conn.execute(
            """INSERT INTO installment_workflow_history(
               application_no,installment_code,action,old_verification_status,new_verification_status,
               old_payment_status,new_payment_status,amount,operator,source_file,reference,remarks,changed_at)
               VALUES(?,?,'VERIFY_AND_ADD_TO_PAYMENT_LIST',?,?,?,?,?,?, '', '', ?,?)""",
            (app_no, installment_code, old_ver, "VERIFIED", old_pay, new_pay,
             float(expected_amount), str(operator or "OFFICER")[:80], "Beneficiary verified; added to Payment to Make list.", now),
        )


def bulk_verify_installments(
    db_path: str | Path,
    installment_code: str,
    operator: str,
    final_sanction_amount: float | None = None,
) -> dict[str, Any]:
    """Verify all currently eligible, mapped beneficiaries for one installment.

    For the Final installment only, an officer may supply a shared approved
    sanction amount when that exact amount applies to every selected beneficiary.
    If amounts differ, leave it blank and verify each beneficiary individually.
    Records with a missing amount, active reservation, mapping conflict, or
    cumulative assistance above the configured ceiling are skipped for review.
    """
    if installment_code not in {x["code"] for x in INSTALLMENTS}:
        raise ValueError("Select a valid installment")
    shared_final_amount = None
    if final_sanction_amount not in (None, ""):
        try:
            shared_final_amount = float(final_sanction_amount)
        except (TypeError, ValueError):
            raise ValueError("Final sanctioned amount must be a valid number")
        if shared_final_amount < 0:
            raise ValueError("Final sanctioned amount cannot be negative")
        if shared_final_amount == 0:
            shared_final_amount = None
        if shared_final_amount is not None and installment_code != "IF":
            raise ValueError("A shared final sanctioned amount can only be used for the Final installment")
    records = get_installment_records(db_path)
    if records.empty:
        return {"verified": 0, "skipped": 0, "ceiling_review": 0, "sanction_amount_missing": 0, "already_reserved": 0, "errors": []}
    selected_records = records[records["installment_code"] == installment_code].copy()
    ceiling_review = int(selected_records["queue_status"].eq("Assistance Ceiling Review").sum())
    candidates = selected_records[selected_records["queue_status"] == "Pending Verification"].copy()
    now = _now()
    officer = str(operator or "OFFICER")[:80]
    cap = get_assistance_cap(db_path)
    verified = 0
    skipped = 0
    sanction_missing = 0
    already_reserved = 0
    errors: list[str] = []

    with connect(db_path) as conn:
        # Re-read all saved installment rows under the write transaction to
        # protect the ceiling against a concurrent operator action.
        for record in candidates.to_dict("records"):
            app_no = str(record["application_no"])
            expected = pd.to_numeric(pd.Series([record.get("expected_amount")]), errors="coerce").iloc[0]
            if (pd.isna(expected) or float(expected) <= 0) and installment_code == "IF" and shared_final_amount is not None:
                expected = shared_final_amount
            if pd.isna(expected) or float(expected) <= 0:
                sanction_missing += 1
                skipped += 1
                continue
            active = conn.execute(
                "SELECT 1 FROM payment_generation_reservations WHERE application_no=? AND installment_code=? AND status='ACTIVE'",
                (app_no, installment_code),
            ).fetchone()
            if active:
                already_reserved += 1
                skipped += 1
                continue
            cumulative_used = _cumulative_assistance_usage(conn, app_no)
            paid = max(float(record.get("paid_amount") or 0.0), 0.0)
            due = max(float(expected) - paid, 0.0)
            if cumulative_used + due > cap + 0.01:
                ceiling_review += 1
                skipped += 1
                continue
            old = conn.execute(
                "SELECT * FROM installment_workflow WHERE application_no=? AND installment_code=?",
                (app_no, installment_code),
            ).fetchone()
            old_ver = old["verification_status"] if old else "PENDING"
            old_pay = old["payment_status"] if old else "PENDING"
            pay_status = "PAID" if paid >= float(expected) - 0.01 else ("PARTIAL" if paid > 0 else "READY_TO_PAY")
            conn.execute(
                """INSERT INTO installment_workflow(
                   application_no,installment_code,expected_amount,paid_amount,verification_status,payment_status,
                   verified_by,verified_at,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(application_no,installment_code) DO UPDATE SET
                     expected_amount=excluded.expected_amount,verification_status='VERIFIED',
                     payment_status=CASE WHEN installment_workflow.paid_amount>=excluded.expected_amount THEN 'PAID'
                                         WHEN installment_workflow.paid_amount>0 THEN 'PARTIAL' ELSE 'READY_TO_PAY' END,
                     verified_by=excluded.verified_by,verified_at=excluded.verified_at,updated_at=excluded.updated_at""",
                (app_no, installment_code, float(expected), paid, "VERIFIED", pay_status, officer, now, now, now),
            )
            conn.execute(
                """INSERT INTO installment_workflow_history(
                   application_no,installment_code,action,old_verification_status,new_verification_status,
                   old_payment_status,new_payment_status,amount,operator,source_file,reference,remarks,changed_at)
                   VALUES(?,?,'BULK_VERIFY_AND_ADD_TO_PAYMENT_LIST',?,?,?,?,?,?, '', '', ?,?)""",
                (app_no, installment_code, old_ver, "VERIFIED", old_pay, pay_status, float(expected),
                 officer, "Bulk verified by officer; added to Payment to Make queue.", now),
            )
            verified += 1
    return {"verified": verified, "skipped": skipped, "ceiling_review": ceiling_review,
            "sanction_amount_missing": sanction_missing, "already_reserved": already_reserved, "errors": errors}


def record_installment_payment(
    db_path: str | Path,
    application_no: str,
    installment_code: str,
    amount: float,
    payment_date: str,
    reference: str,
    operator: str,
    remarks: str = "",
) -> dict[str, Any]:
    """Record a manually confirmed payment / part payment and retain its audit history."""
    app_no = str(application_no or "").strip()
    amount = float(amount or 0)
    if not app_no or installment_code not in {x["code"] for x in INSTALLMENTS}:
        raise ValueError("Select a valid Application Number and installment")
    if amount <= 0:
        raise ValueError("Payment amount must be greater than zero")
    eligible = get_installment_records(db_path)
    match = eligible[(eligible["application_no"].astype(str) == app_no) & eligible["installment_code"].eq(installment_code)] if not eligible.empty else eligible
    if match.empty:
        raise ValueError("Only current Verified PMAY beneficiaries in a DPR can receive installment processing")
    person = match.iloc[0]
    if person.get("mapping_status") != "Mapped":
        raise ValueError("Taluka / Village mapping is missing or conflicting. Resolve the mapping before recording payment.")
    if person.get("queue_status") != "Payment to Make":
        raise ValueError("Only verified beneficiaries in the Payment to Make queue can have a payment recorded.")
    balance = pd.to_numeric(pd.Series([person.get("balance_due")]), errors="coerce").iloc[0]
    if pd.isna(balance) or balance <= 0:
        raise ValueError("No confirmed outstanding installment balance is available for this beneficiary.")
    if amount > float(balance) + 0.01:
        raise ValueError("Payment amount cannot exceed the verified outstanding balance.")
    cap = get_assistance_cap(db_path)
    now = _now()
    with connect(db_path) as conn:
        # Serialize account posting for this SQLite database. This prevents two
        # simultaneous payment entries from both passing a stale cumulative cap
        # or outstanding-balance check.
        conn.execute("BEGIN IMMEDIATE")
        old = conn.execute(
            "SELECT * FROM installment_workflow WHERE application_no=? AND installment_code=?",
            (app_no, installment_code),
        ).fetchone()
        if old is None or old["verification_status"] != "VERIFIED":
            raise ValueError("Verify and add the beneficiary to Payment to Make before recording payment")
        expected = old["expected_amount"]
        if expected is None or float(expected) <= 0:
            raise ValueError("Approved installment amount is missing")
        same_reference = conn.execute(
            """SELECT 1 FROM installment_workflow_history
               WHERE application_no=? AND installment_code=? AND reference=? AND action='PAYMENT_RECORDED' LIMIT 1""",
            (app_no, installment_code, str(reference or "").strip()),
        ).fetchone() if str(reference or "").strip() else None
        if same_reference:
            raise ValueError("This transaction / UTR reference has already been recorded for this beneficiary and installment.")
        previous_paid = float(old["paid_amount"] or 0)
        current_balance = max(float(expected) - previous_paid, 0.0)
        if amount > current_balance + 0.01:
            raise ValueError("Payment exceeds the current approved installment balance")
        committed_assistance = _cumulative_assistance_usage(conn, app_no)
        if committed_assistance > cap + 0.01:
            raise ValueError(f"This beneficiary is already above the configured ₹{cap:,.0f} cumulative assistance ceiling; hold for sanction review.")
        new_paid = previous_paid + amount
        status = "PAID" if new_paid >= float(expected) - 0.01 else "PARTIAL"
        conn.execute(
            """UPDATE installment_workflow SET paid_amount=?,payment_status=?,last_payment_date=?,
               transaction_reference=?,source_file='MANUAL_OFFICER_CONFIRMATION',remarks=?,updated_at=?
               WHERE application_no=? AND installment_code=?""",
            (new_paid, status, str(payment_date or date.today().isoformat()), str(reference or "")[:120],
             str(remarks or "")[:1000], now, app_no, installment_code),
        )
        conn.execute(
            """UPDATE payment_generation_reservations SET status=?,updated_at=?
               WHERE application_no=? AND installment_code=? AND status='ACTIVE'""",
            ("PAID" if status == "PAID" else "RELEASED", now, app_no, installment_code),
        )
        conn.execute(
            """INSERT INTO installment_workflow_history(
               application_no,installment_code,action,old_verification_status,new_verification_status,
               old_payment_status,new_payment_status,amount,operator,source_file,reference,remarks,changed_at)
               VALUES(?,?,'PAYMENT_RECORDED','VERIFIED','VERIFIED',?,?,?,?,?,?,?,?)""",
            (app_no, installment_code, old["payment_status"], status, amount,
             str(operator or "OFFICER")[:80], "MANUAL_OFFICER_CONFIRMATION", str(reference or "")[:120],
             str(remarks or "")[:1000], now),
        )
    return {"paid_amount": new_paid, "balance_due": max(float(expected) - new_paid, 0.0), "payment_status": status}


def release_payment_file_reservation(
    db_path: str | Path, application_no: str, installment_code: str,
    operator: str, reason: str,
) -> bool:
    """Release a prepared-but-not-paid row so Accounts can regenerate a corrected file."""
    now = _now()
    with connect(db_path) as conn:
        cursor = conn.execute(
            """UPDATE payment_generation_reservations SET status='RELEASED',updated_at=?,released_by=?,release_reason=?
               WHERE application_no=? AND installment_code=? AND status='ACTIVE'""",
            (now, str(operator or "OFFICER")[:80], str(reason or "")[:500], str(application_no).strip(), installment_code),
        )
        return cursor.rowcount > 0


def build_geotag_taluka_summary(geo: pd.DataFrame, noc_records: pd.DataFrame) -> pd.DataFrame:
    """Taluka-wise DPR-beneficiary stage counts and pending stage counts."""
    talukas = ["MOUDA", "HINGNA", "NAGPUR RURAL", "KAMPTEE", "SAONER", "KALMESHWAR", "UMRED", "KUHI", "PARSEONI", "Not Mapped"]
    stage_keys = ["Grounding/Excavation", "Foundation", "Lintel", "Roof"]
    stage_labels = ["Grounding Completed", "Foundation Completed", "Lintel Completed", "Roof Completed"]
    if noc_records is None or noc_records.empty:
        return pd.DataFrame(columns=["Taluka", "Total Beneficiaries", *stage_labels,
                                     "Pending Grounding", "Pending Foundation", "Pending Lintel", "Pending Roof"])
    people = noc_records[noc_records["record_type"].isin(["Applicant + Beneficiary", "Beneficiary"])][["application_no", "taluka"]].drop_duplicates("application_no")
    people["taluka"] = people["taluka"].fillna("Not Mapped").astype(str)
    counts = people.groupby("taluka")["application_no"].nunique().to_dict()
    geo_work = geo.copy() if geo is not None and not geo.empty else pd.DataFrame(columns=["application_no", "construction_stage", "flag"])
    if not geo_work.empty:
        geo_work = geo_work[geo_work["flag"].fillna("").astype(str).str.upper().isin(["APPROVED", "VERIFIED", "VALID"])].copy()
        geo_work["stage_key"] = geo_work["construction_stage"].map(_norm_stage)
        geo_work = geo_work.merge(people, on="application_no", how="inner")
    rows = []
    alias = {
        "HINGANA": "HINGNA", "HINNGNA": "HINGNA", "SAVNER": "SAONER",
        "KALMESHEWAR": "KALMESHWAR", "KALMESHWER": "KALMESHWAR",
        "PARSHIONI": "PARSEONI", "PARSHIVNI": "PARSEONI",
        "NAGPUR (RURAL)": "NAGPUR RURAL", "NAGPUR GRAMIN": "NAGPUR RURAL",
    }
    normalized_counts: dict[str, int] = {}
    for raw, value in counts.items():
        key = alias.get(str(raw).strip().upper(), str(raw).strip().upper())
        if not key or key == "NOT MAPPED":
            key = "Not Mapped"
        normalized_counts[key] = normalized_counts.get(key, 0) + int(value)
    for taluka in talukas:
        total = normalized_counts.get(taluka, 0)
        item: dict[str, Any] = {"Taluka": taluka, "Total Beneficiaries": total}
        for stage, label in zip(stage_keys, stage_labels):
            if geo_work.empty:
                completed = 0
            else:
                g = geo_work[geo_work["stage_key"].eq(stage)].copy()
                g["taluka_norm"] = g["taluka"].astype(str).str.strip().str.upper().map(lambda x: alias.get(x, x if x else "Not Mapped"))
                completed = int(g.loc[g["taluka_norm"].eq(taluka), "application_no"].nunique())
            item[label] = completed
            pending_label = "Pending " + ("Grounding" if stage.startswith("Grounding") else stage)
            item[pending_label] = max(total - completed, 0)
        rows.append(item)
    return pd.DataFrame(rows)
