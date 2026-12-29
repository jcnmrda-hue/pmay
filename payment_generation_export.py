"""Generate the NMRDA payment-processing workbook from the supplied template.

Only Verified DPR beneficiaries already placed in the selected installment's
'Payment to Make' queue are exported. Missing or ambiguous identity codes are
held in a review sheet, never guessed. Bank/Aadhaar fields are populated only
when an approved source field exists; otherwise they remain blank for review.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from copy import copy
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from master_engine import reveal_aadhaar
from payment_installment_workflow import (get_installment_records, get_assistance_cap, init_installment_workflow, get_cpsms_identity_conflicts)

PAYMENT_HEADERS = [
    "Sr.No.", "CPSMS Beneficiary Code", "Scheme Specific Id", "Beneficiary Name",
    "Beneficiary Regional Name", "Category", "Beneficiary Name as per Bank",
    "Father/Husband Name", "Bank Name", "Aadhaar Number", "Account Number", "IFSC Code",
    "State", "District", "Address Line 1", "Address Line2", "Address Line3", "Purpose",
    "Centre Share Payment Amount", "State Share Payment Amount", "Total Amount",
    "Payment From Date", "Payment To Date", "Component code", "Beneficiary type",
]


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if not exists:
        return set()
    return {str(row[1]) for row in conn.execute(f'PRAGMA table_info("{table}")')}


def _fetch_source_rows(conn: sqlite3.Connection, application_numbers: list[str]) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
    payment_rows: dict[str, list[dict[str, Any]]] = {}
    cpsms_rows: dict[str, list[dict[str, Any]]] = {}
    master_rows: dict[str, dict[str, Any]] = {}
    if not application_numbers:
        return payment_rows, cpsms_rows, master_rows

    for start in range(0, len(application_numbers), 400):
        batch = application_numbers[start:start + 400]
        marks = ",".join("?" for _ in batch)
        if _table_columns(conn, "payment_sheet_register"):
            for row in conn.execute(
                f"""SELECT * FROM payment_sheet_register
                    WHERE application_no IN ({marks})
                      AND identity_review_status='MATCHED_TO_MASTER'
                    ORDER BY updated_at DESC, source_row DESC""", batch
            ).fetchall():
                item = dict(row)
                app_no = str(item.get("application_no") or "").strip()
                if app_no:
                    payment_rows.setdefault(app_no, []).append(item)
        if _table_columns(conn, "cpsms_payment_records"):
            for row in conn.execute(
                f"""SELECT * FROM cpsms_payment_records
                    WHERE application_no IN ({marks})
                      AND COALESCE(identity_match_status,'') NOT LIKE 'NEEDS_REVIEW%'
                    ORDER BY updated_at DESC, source_row DESC""", batch
            ).fetchall():
                item = dict(row)
                app_no = str(item.get("application_no") or "").strip()
                if app_no:
                    cpsms_rows.setdefault(app_no, []).append(item)
        if _table_columns(conn, "beneficiary_master"):
            for row in conn.execute(
                f"SELECT * FROM beneficiary_master WHERE application_no IN ({marks})", batch
            ).fetchall():
                item = dict(row)
                app_no = str(item.get("application_no") or "").strip()
                if app_no:
                    master_rows[app_no] = item
    return payment_rows, cpsms_rows, master_rows



def _first_nonblank(*values: Any) -> Any:
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if text and text.casefold() not in {"nan", "none", "nat", "<na>"}:
            return value
    return ""


def build_payment_generation_workbook(
    db_path: str | Path,
    template_path: str | Path,
    installment_code: str,
    *,
    centre_share_percent: float = 60.0,
    include_aadhaar: bool = False,
) -> tuple[bytes, dict[str, Any]]:
    """Build a template-shaped workbook for verified beneficiaries ready to pay.

    The 60/40 default mirrors the sample row in the supplied template only; it
    must be confirmed by the authorized accounts officer before submission.
    """
    if installment_code not in {"I1", "I2", "IF"}:
        raise ValueError("Select a valid installment (I1, I2 or IF).")
    share = float(centre_share_percent)
    if not 0.0 <= share <= 100.0:
        raise ValueError("Centre share percentage must be between 0 and 100.")
    template = Path(template_path)
    if not template.exists():
        raise FileNotFoundError(f"Payment template was not found: {template}")

    init_installment_workflow(db_path)
    records = get_installment_records(db_path)
    mapping_review = pd.DataFrame()
    ceiling_review = pd.DataFrame()
    prepared_review = pd.DataFrame()
    if records is None or records.empty:
        candidates = pd.DataFrame()
    else:
        selected_installment = records[records["installment_code"].eq(installment_code)].copy()
        mapping_review = selected_installment[selected_installment["queue_status"].eq("Mapping / Identity Review")].copy()
        ceiling_review = selected_installment[selected_installment["queue_status"].eq("Assistance Ceiling Review")].copy()
        prepared_review = selected_installment[selected_installment["queue_status"].eq("Payment File Prepared")].copy()
        candidates = selected_installment[
            selected_installment["queue_status"].eq("Payment to Make")
            & selected_installment["citizen_status"].eq("Verified")
            & selected_installment["mapping_status"].eq("Mapped")
            & selected_installment["dpr"].fillna("").astype(str).str.strip().ne("")
            & selected_installment["dpr"].fillna("").astype(str).str.casefold().ne("not in dpr")
        ].copy().drop_duplicates("application_no", keep="last")

    app_nos = candidates["application_no"].astype(str).str.strip().tolist() if not candidates.empty else []
    with closing(sqlite3.connect(str(db_path), timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        payment_rows, cpsms_rows, master_rows = _fetch_source_rows(conn, app_nos)
        cpsms_identity_review, globally_conflicted_codes = get_cpsms_identity_conflicts(conn)
        bank_rows: dict[str, dict[str, Any]] = {}
        # Optional bank-details table support for later uploads/migrations.
        bank_cols = _table_columns(conn, "beneficiary_bank_details")
        if bank_cols and "application_no" in bank_cols:
            select_cols = [c for c in ["application_no", "bank_name", "beneficiary_name_bank", "account_number", "ifsc_code"] if c in bank_cols]
            for start in range(0, len(app_nos), 400):
                batch = app_nos[start:start + 400]
                marks = ",".join("?" for _ in batch)
                for row in conn.execute(f"SELECT {','.join(select_cols)} FROM beneficiary_bank_details WHERE application_no IN ({marks})", batch).fetchall():
                    bank_rows[str(row["application_no"])] = dict(row)

    wb = load_workbook(template)
    ws = wb.active
    existing_headers = [ws.cell(1, col).value for col in range(1, len(PAYMENT_HEADERS) + 1)]
    if existing_headers != PAYMENT_HEADERS:
        raise ValueError("The uploaded payment template headers do not match the approved 25-column layout.")

    # Clear old payload while preserving the official template's cell styles.
    for row in ws.iter_rows(min_row=2, max_row=max(ws.max_row, 2), min_col=1, max_col=len(PAYMENT_HEADERS)):
        for cell in row:
            cell.value = None

    review_rows: list[list[Any]] = []
    if not mapping_review.empty:
        for item in mapping_review.to_dict("records"):
            review_rows.append([
                str(item.get("application_no", "")), item.get("beneficiary_name", ""),
                item.get("taluka", ""), item.get("village", ""), item.get("dpr", ""),
                item.get("installment", ""),
                item.get("identity_review_reason") or "Taluka/Village mapping is missing or conflicting; update the authoritative mapping before payment preparation.",
            ])
    if not ceiling_review.empty:
        cap = get_assistance_cap(db_path)
        for item in ceiling_review.to_dict("records"):
            review_rows.append([
                str(item.get("application_no", "")), item.get("beneficiary_name", ""),
                item.get("taluka", ""), item.get("village", ""), item.get("dpr", ""),
                item.get("installment", ""),
                f"Cumulative paid + verified assistance exceeds the configured per-beneficiary ceiling of ₹{cap:,.0f}; hold for sanction review.",
            ])
    if not prepared_review.empty:
        for item in prepared_review.to_dict("records"):
            review_rows.append([
                str(item.get("application_no", "")), item.get("beneficiary_name", ""),
                item.get("taluka", ""), item.get("village", ""), item.get("dpr", ""),
                item.get("installment", ""),
                "Already included in an active payment-generation workbook. Release the old reservation before regenerating; do not create a duplicate payment file.",
            ])
    export_rows = 0
    reserved_rows: list[tuple[str, float]] = []
    seen_codes: dict[str, str] = {}
    batch_id = f"PMAY-{installment_code}-{uuid.uuid4().hex[:12].upper()}"
    assistance_cap = get_assistance_cap(db_path)
    missing_bank = 0
    missing_aadhaar = 0
    missing_cpsms = 0
    share_fraction = share / 100.0

    for record in candidates.to_dict("records"):
        app_no = str(record.get("application_no") or "").strip()
        p_rows = payment_rows.get(app_no, [])
        c_rows = cpsms_rows.get(app_no, [])
        p_codes = {str(x.get("cpsms_beneficiary_code") or "").strip() for x in p_rows if str(x.get("cpsms_beneficiary_code") or "").strip()}
        c_codes = {str(x.get("cpsms_beneficiary_code") or "").strip() for x in c_rows if str(x.get("cpsms_beneficiary_code") or "").strip()}
        codes = p_codes | c_codes
        master = master_rows.get(app_no, {})
        bank = bank_rows.get(app_no, {})
        p = p_rows[0] if p_rows else {}
        c = c_rows[0] if c_rows else {}
        code = next(iter(codes)) if len(codes) == 1 else ""
        reasons: list[str] = []
        global_code_conflict = bool(app_no in cpsms_identity_review or (code and code in globally_conflicted_codes))
        if global_code_conflict:
            reasons.append(cpsms_identity_review.get(app_no) or "CPSMS Beneficiary Code is linked to multiple Application Numbers or flagged as reused in the source register; manual identity review required")
            missing_cpsms += 1
        if code and code in seen_codes and seen_codes[code] != app_no:
            review_rows.append([app_no, record.get("beneficiary_name", ""), record.get("taluka", ""), record.get("village", ""), record.get("dpr", ""), record.get("installment", ""), f"CPSMS Beneficiary Code {code} is already assigned to another Application Number in this workbook; held to prevent double payment."])
            continue
        if len(codes) == 0:
            reasons.append("No exact CPSMS Beneficiary Code mapped")
            missing_cpsms += 1
        elif len(codes) > 1:
            reasons.append("Multiple CPSMS codes mapped; manual identity review required")
            missing_cpsms += 1

        due = pd.to_numeric(pd.Series([record.get("balance_due")]), errors="coerce").iloc[0]
        expected = pd.to_numeric(pd.Series([record.get("expected_amount")]), errors="coerce").iloc[0]
        total_amount = float(due) if pd.notna(due) else (float(expected) if pd.notna(expected) else 0.0)
        if total_amount <= 0:
            reasons.append("Approved installment amount/balance is missing")
        projected_total = pd.to_numeric(pd.Series([record.get("projected_cumulative_assistance")]), errors="coerce").iloc[0]
        if pd.isna(projected_total) or float(projected_total) > assistance_cap + 0.01:
            reasons.append(f"Cumulative assistance exceeds ₹{assistance_cap:,.0f}; held for sanction review")

        bank_name = _first_nonblank(bank.get("bank_name"), master.get("bank_name"), c.get("bank_name"), p.get("bank_name"))
        account_number = _first_nonblank(bank.get("account_number"), master.get("account_number"), c.get("account_number"), p.get("account_number"))
        ifsc = _first_nonblank(bank.get("ifsc_code"), master.get("ifsc_code"), c.get("ifsc_code"), p.get("ifsc_code"))
        missing_bank_fields = [name for name, value in [("Bank Name", bank_name), ("Account Number", account_number), ("IFSC Code", ifsc)] if not str(value or "").strip()]
        if missing_bank_fields:
            reasons.append("Bank details missing: " + ", ".join(missing_bank_fields))
            missing_bank += 1

        aadhaar = ""
        if include_aadhaar:
            aadhaar = reveal_aadhaar(db_path, str(master.get("aadhaar_ciphertext") or ""))
        if not aadhaar:
            missing_aadhaar += 1

        if not code or global_code_conflict or total_amount <= 0 or missing_bank_fields or (pd.notna(projected_total) and float(projected_total) > assistance_cap + 0.01):
            review_rows.append([app_no, record.get("beneficiary_name", ""), record.get("taluka", ""), record.get("village", ""), record.get("dpr", ""), record.get("installment", ""), "; ".join(reasons)])
            continue

        centre_amount = round(total_amount * share_fraction, 2)
        state_amount = round(total_amount - centre_amount, 2)
        values = [
            export_rows + 1,
            code,
            _first_nonblank(c.get("scheme_specific_id"), p.get("scheme_specific_id")),
            _first_nonblank(c.get("beneficiary_name"), p.get("beneficiary_name"), record.get("beneficiary_name")),
            "",
            _first_nonblank(c.get("category"), p.get("category"), master.get("category")),
            _first_nonblank(c.get("beneficiary_name_bank"), bank.get("beneficiary_name_bank")),
            _first_nonblank(c.get("father_husband_name"), p.get("father_husband_name"), master.get("father_name")),
            bank_name,
            aadhaar,
            account_number,
            ifsc,
            _first_nonblank(c.get("state"), p.get("state"), "MAHARASHTRA"),
            _first_nonblank(c.get("district"), p.get("district"), master.get("district")),
            _first_nonblank(c.get("address_line_1"), p.get("address_line_1"), master.get("village")),
            _first_nonblank(c.get("address_line_2"), p.get("address_line_2"), master.get("taluka")),
            _first_nonblank(c.get("address_line_3"), p.get("address_line_3")),
            _first_nonblank(c.get("purpose"), p.get("purpose"), "PMAY 2.0 BLC"),
            centre_amount,
            state_amount,
            total_amount,
            "",
            "",
            _first_nonblank(c.get("component_code"), p.get("component_code")),
            _first_nonblank(c.get("beneficiary_type"), p.get("beneficiary_type")),
        ]
        row_no = export_rows + 2
        for col_no, value in enumerate(values, start=1):
            cell = ws.cell(row=row_no, column=col_no, value=value)
            if row_no > 2:
                source_cell = ws.cell(row=2, column=col_no)
                if source_cell.has_style:
                    cell._style = copy(source_cell._style)
                if source_cell.number_format:
                    cell.number_format = source_cell.number_format
                if source_cell.alignment:
                    cell.alignment = copy(source_cell.alignment)
        ws.row_dimensions[row_no].height = 24
        export_rows += 1
        seen_codes[code] = app_no
        reserved_rows.append((app_no, total_amount))
        # Non-blocking warnings can remain in the Preflight sheet while the row
        # is exported; blocking identity, ceiling and bank omissions are held above.
        if reasons:
            review_rows.append([app_no, record.get("beneficiary_name", ""), record.get("taluka", ""), record.get("village", ""), record.get("dpr", ""), record.get("installment", ""), "; ".join(reasons)])

    # Reserve every exported Application Number + installment atomically. A
    # second operator cannot create a duplicate payment workbook for the same row.
    if reserved_rows:
        with closing(sqlite3.connect(str(db_path), timeout=30)) as reserve_conn:
            reserve_conn.execute("BEGIN IMMEDIATE")
            try:
                now = datetime.now().astimezone().isoformat(timespec="seconds")
                for app_no, amount in reserved_rows:
                    reserve_conn.execute(
                        """INSERT INTO payment_generation_reservations(
                           batch_id,application_no,installment_code,reserved_amount,status,created_at,updated_at)
                           VALUES(?,?,?,?,'ACTIVE',?,?)""",
                        (batch_id, app_no, installment_code, float(amount), now, now),
                    )
                reserve_conn.commit()
            except Exception:
                reserve_conn.rollback()
                raise

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:Y{max(1, export_rows + 1)}"
    ws.sheet_view.showGridLines = False
    ws.title = "Payment Generation"

    review = wb.create_sheet("Preflight Review")
    review_headers = ["Application Number", "Beneficiary Name", "Taluka", "Village", "DPR", "Installment", "Review Required"]
    review.append(review_headers)
    for values in review_rows:
        review.append(values)
    review.freeze_panes = "A2"
    review.auto_filter.ref = f"A1:G{max(1, len(review_rows) + 1)}"
    review.sheet_view.showGridLines = False
    for cell in review[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="173B5E")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for col, width in {"A":26, "B":30, "C":18, "D":24, "E":14, "F":22, "G":72}.items():
        review.column_dimensions[col].width = width
    review.row_dimensions[1].height = 30

    instructions = wb.create_sheet("Generation Notes")
    notes = [
        ["Item", "Details"],
        ["Source queue", "Only Verified DPR beneficiaries already in Payment to Make for the selected installment."],
        ["Not exported", "Pending Verification, Mapping / Identity Review, Assistance Ceiling Review, already-prepared payment rows, Paid, Rejected, Withdrawn, Not in DPR, missing/ambiguous CPSMS code, missing bank details or missing approved amount."],
        ["Payment batch ID", batch_id],
        ["Duplicate prevention", "Each Application Number + installment is reserved to one active generation batch. Release the reservation before regenerating; recording a part payment releases the remaining balance for a new batch."],
        ["Assistance ceiling", f"Cumulative paid plus verified outstanding assistance cannot exceed ₹{assistance_cap:,.0f} per beneficiary."],
        ["Share split", f"Centre {share:.2f}% / State {100-share:.2f}%. Default 60/40 mirrors the sample row in the uploaded template; confirm the approved split before submission."],
        ["Bank data", "Bank Name, Account Number and IFSC are blank where no approved bank-details source is stored. Complete and independently verify before upload."],
        ["Aadhaar", "Aadhaar is populated only when the authorized officer explicitly unlocks PII and checks Include Aadhaar. Otherwise it remains blank."],
        ["Payment status", "A construction stage or generated Excel row is not proof of payment. Mark Paid only after recording payment date and UTR/reference from payment evidence."],
    ]
    for row in notes:
        instructions.append(row)
    instructions.freeze_panes = "A2"
    instructions.column_dimensions["A"].width = 24
    instructions.column_dimensions["B"].width = 120
    for cell in instructions[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="173B5E")
    for row in instructions.iter_rows(min_row=2, max_col=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    output = BytesIO()
    wb.save(output)
    stats = {
        "eligible_payment_to_make": int(len(candidates)),
        "exported_rows": export_rows,
        "reserved_rows": len(reserved_rows),
        "payment_batch_id": batch_id,
        "assistance_ceiling": assistance_cap,
        "review_rows": len(review_rows),
        "mapping_review_rows": int(len(mapping_review)),
        "missing_bank_details_rows": missing_bank,
        "missing_cpsms_identity_rows": missing_cpsms,
        "global_cpsms_code_conflicts": int(len(globally_conflicted_codes)),
        "aadhaar_blank_rows": missing_aadhaar,
        "installment_code": installment_code,
        "centre_share_percent": share,
        "state_share_percent": 100.0 - share,
        "total_export_amount": round(sum(float(ws.cell(r, 21).value or 0) for r in range(2, export_rows + 2)), 2),
    }
    return output.getvalue(), stats
