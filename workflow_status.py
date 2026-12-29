"""Derived PMAY application workflow queues.

This module keeps Citizen application status, DPR membership, application-level
geo-tagging, construction-stage geo-tags and payment processing as separate
facts. It never inserts a DPR link or changes the PMAY citizen status merely
because a geo-tag record is uploaded.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd

from status_rules import status_case_sql


DISPLAY_COLUMNS = [
    "application_no",
    "applicant_name",
    "citizen_status",
    "dpr_status",
    "dpr_list",
    "application_geotag_status",
    "construction_stage_status",
    "payment_process_status",
    "next_action",
]


def build_application_workflow(
    db_path: str | Path,
    application_no: str | None = None,
    *,
    include_rejected_withdrawn: bool = False,
) -> pd.DataFrame:
    """Return one derived workflow row per operational application.

    Rejected and Withdrawn applications are excluded by default from every
    operational workflow. Citizen Status Lookup may explicitly opt in for the
    selected application so the citizen can still see the official status.
    Payment Sheet register rows are deliberately excluded from payment
    completion: an amount register is not proof that a payment was processed
    or credited.
    """
    conditions: list[str] = []
    params_list: list[str] = []
    if application_no is not None:
        conditions.append("a.application_no = ? COLLATE NOCASE")
        params_list.append(str(application_no).strip())

    status_sql = status_case_sql("a")
    if not include_rejected_withdrawn:
        conditions.append(f"({status_sql}) NOT IN ('Rejected','Withdrawn')")
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    params = tuple(params_list)
    sql = f"""
        SELECT
            a.application_no,
            COALESCE(NULLIF(a.applicant_name,''), NULLIF(b.name,''), '') AS applicant_name,
            ({status_sql}) AS citizen_status,
            COALESCE(d.dpr_count, 0) AS dpr_count,
            COALESCE(d.dpr_list, '') AS dpr_list,
            ag.coordinate_status AS coordinate_status,
            ag.latitude AS application_latitude,
            ag.longitude AS application_longitude,
            ag.verified_by AS application_geo_verified_by,
            ag.verified_date AS application_geo_verified_date,
            COALESCE(s.stage_count, 0) AS stage_count,
            COALESCE(s.stage_list, '') AS stage_list,
            COALESCE(s.latest_stage_date, '') AS latest_stage_date,
            COALESCE(p.payment_success_count, 0) AS payment_success_count,
            COALESCE(p.payment_pending_count, 0) AS payment_pending_count,
            COALESCE(p.payment_failed_count, 0) AS payment_failed_count,
            COALESCE(c.process_completed_count, 0) AS process_completed_count,
            COALESCE(c.success_confirmed_count, 0) AS success_confirmed_count,
            COALESCE(c.cpsms_pending_count, 0) AS cpsms_pending_count,
            COALESCE(c.cpsms_failed_count, 0) AS cpsms_failed_count
        FROM applications a
        LEFT JOIN beneficiaries b ON b.application_no = a.application_no
        LEFT JOIN (
            SELECT application_no, COUNT(DISTINCT dpr_no) AS dpr_count,
                   GROUP_CONCAT(DISTINCT dpr_no) AS dpr_list
            FROM beneficiary_dpr GROUP BY application_no
        ) d ON d.application_no = a.application_no
        LEFT JOIN application_geo_tags ag ON ag.application_no = a.application_no
        LEFT JOIN (
            SELECT application_no, COUNT(*) AS stage_count,
                   GROUP_CONCAT(DISTINCT construction_stage) AS stage_list,
                   MAX(COALESCE(NULLIF(geotagged_date,''), NULLIF(action_date,''), '')) AS latest_stage_date
            FROM geo_tags GROUP BY application_no
        ) s ON s.application_no = a.application_no
        LEFT JOIN (
            SELECT application_no,
                SUM(CASE WHEN LOWER(TRIM(COALESCE(payment_status,''))) IN ('paid','success','successful','credited','completed','payment completed')
                          OR LOWER(COALESCE(payment_status,'')) LIKE '%success%'
                          OR LOWER(COALESCE(payment_status,'')) LIKE '%credited%'
                          OR LOWER(COALESCE(payment_status,'')) LIKE '%payment completed%' THEN 1 ELSE 0 END) AS payment_success_count,
                SUM(CASE WHEN LOWER(COALESCE(payment_status,'')) LIKE '%pending%'
                          OR LOWER(COALESCE(payment_status,'')) LIKE '%process%'
                          OR LOWER(COALESCE(payment_status,'')) LIKE '%initiated%' THEN 1 ELSE 0 END) AS payment_pending_count,
                SUM(CASE WHEN LOWER(COALESCE(payment_status,'')) LIKE '%fail%'
                          OR LOWER(COALESCE(payment_status,'')) LIKE '%reject%'
                          OR LOWER(COALESCE(payment_status,'')) LIKE '%return%' THEN 1 ELSE 0 END) AS payment_failed_count
            FROM payments GROUP BY application_no
        ) p ON p.application_no = a.application_no
        LEFT JOIN (
            SELECT application_no,
                SUM(CASE WHEN status_group='PROCESS_COMPLETED_LIST' THEN 1 ELSE 0 END) AS process_completed_count,
                SUM(CASE WHEN status_group='SUCCESS_CONFIRMED' THEN 1 ELSE 0 END) AS success_confirmed_count,
                SUM(CASE WHEN status_group='PENDING' THEN 1 ELSE 0 END) AS cpsms_pending_count,
                SUM(CASE WHEN status_group IN ('REJECTED','RETURNED') THEN 1 ELSE 0 END) AS cpsms_failed_count
            FROM cpsms_payment_records
            WHERE COALESCE(application_no,'') <> ''
            GROUP BY application_no
        ) c ON c.application_no = a.application_no
        {where}
        ORDER BY a.application_no
    """


    # sqlite3.Connection.__exit__ commits/rolls back but does not close the
    # connection.  On Windows this leaves the DB/WAL file locked and causes
    # TemporaryDirectory cleanup (and sometimes backups/replacement) to fail.
    with closing(sqlite3.connect(str(db_path), timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(sql, params).fetchall()

    columns = [
        "application_no", "applicant_name", "citizen_status", "dpr_count", "dpr_list",
        "coordinate_status", "application_latitude", "application_longitude",
        "application_geo_verified_by", "application_geo_verified_date", "stage_count",
        "stage_list", "latest_stage_date", "payment_success_count", "payment_pending_count",
        "payment_failed_count", "process_completed_count", "success_confirmed_count",
        "cpsms_pending_count", "cpsms_failed_count",
    ]
    df = pd.DataFrame([dict(r) for r in rows], columns=columns)
    if df.empty:
        for col in DISPLAY_COLUMNS:
            if col not in df:
                df[col] = pd.Series(dtype=str)
        return df

    for col in [
        "dpr_count", "stage_count", "payment_success_count", "payment_pending_count",
        "payment_failed_count", "process_completed_count", "success_confirmed_count",
        "cpsms_pending_count", "cpsms_failed_count",
    ]:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).astype(int)

    coordinate_state = df["coordinate_status"].fillna("").astype(str).str.upper()
    valid_geo = coordinate_state.eq("VALID")
    geo_invalid = coordinate_state.ne("") & ~valid_geo
    df["dpr_status"] = df["dpr_count"].gt(0).map({True: "In DPR", False: "Not in DPR"})
    df["application_geotag_status"] = "Pending for Geotagging"
    df.loc[geo_invalid, "application_geotag_status"] = "Coordinate Review Required"
    df.loc[valid_geo, "application_geotag_status"] = "Application Geo-tagged"

    df["construction_stage_status"] = "Pending for Construction Stage Geotagging"
    df.loc[df["stage_count"].gt(0), "construction_stage_status"] = "Construction Stage Geo-tagged"

    df["payment_process_status"] = "Not Yet at Construction Payment Stage"
    stage_exists = df["stage_count"].gt(0)
    completed = df["payment_success_count"].gt(0) | df["success_confirmed_count"].gt(0)
    completed_list = df["process_completed_count"].gt(0)
    payment_pending = df["payment_pending_count"].gt(0) | df["cpsms_pending_count"].gt(0)
    payment_failed = df["payment_failed_count"].gt(0) | df["cpsms_failed_count"].gt(0)
    df.loc[stage_exists, "payment_process_status"] = "Pending for Payment & Process"
    mixed_failure = stage_exists & payment_failed & completed
    df.loc[stage_exists & payment_failed & ~completed, "payment_process_status"] = "Failed / Returned – Review Required"
    df.loc[stage_exists & payment_pending & ~completed & ~payment_failed, "payment_process_status"] = "Payment Process Pending / In Process"
    df.loc[stage_exists & completed, "payment_process_status"] = "Payment Success Recorded"
    df.loc[stage_exists & ~completed & ~payment_pending & ~payment_failed & completed_list, "payment_process_status"] = "Process Completed List – Bank Credit Not Verified"
    df.loc[mixed_failure, "payment_process_status"] = "Mixed Payment Results – Reconciliation Required"

    verified = df["citizen_status"].eq("Verified")
    df["verification_dpr_status"] = "Outside Verified Workflow – " + df["citizen_status"].fillna("Status not found").astype(str)
    df.loc[verified & ~valid_geo, "verification_dpr_status"] = "Verified – Pending for Geotagging"
    df.loc[verified & valid_geo & df["dpr_count"].eq(0), "verification_dpr_status"] = "Verified – Geo-tagged; DPR Inclusion Pending"
    df.loc[verified & valid_geo & df["dpr_count"].gt(0), "verification_dpr_status"] = "Verified – Geo-tagged and In DPR"

    df["next_action"] = "No action indicated from imported records"
    df.loc[verified & ~valid_geo, "next_action"] = "Match an application geo-tag Excel row by exact Application Number; review coordinates"
    df.loc[verified & valid_geo & df["dpr_count"].eq(0), "next_action"] = "Add to DPR only after matching the official DPR beneficiary list"
    df.loc[verified & valid_geo & df["dpr_count"].gt(0) & df["stage_count"].eq(0), "next_action"] = "Upload the next construction-stage geo-tag report"
    df.loc[verified & stage_exists & (payment_pending | payment_failed), "next_action"] = "Review linked payment/process status"
    df.loc[verified & stage_exists & ~completed & ~completed_list & ~payment_pending & ~payment_failed, "next_action"] = "Pending for Payment & Process"
    df.loc[verified & stage_exists & completed_list & ~completed & ~payment_pending & ~payment_failed, "next_action"] = "Reconcile the process-completed list with the official transaction / UTR report"
    df.loc[verified & stage_exists & completed & ~payment_failed, "next_action"] = "Monitor the next installment / construction milestone"
    df.loc[verified & stage_exists & mixed_failure, "next_action"] = "Reconcile successful and failed/returned payment records"

    return df


def workflow_display_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Return a non-PII officer-facing view with consistent headings."""
    if df is None or df.empty:
        return pd.DataFrame(columns=[
            "Application Number", "Applicant Name", "Citizen Status", "DPR Status",
            "DPR Number(s)", "Application Geo-tagging", "Construction Stage Geo-tagging",
            "Payment & Process", "Next Action",
        ])
    view = df.copy()
    rename = {
        "application_no": "Application Number",
        "applicant_name": "Applicant Name",
        "citizen_status": "Citizen Status",
        "dpr_status": "DPR Status",
        "dpr_list": "DPR Number(s)",
        "application_geotag_status": "Application Geo-tagging",
        "construction_stage_status": "Construction Stage Geo-tagging",
        "payment_process_status": "Payment & Process",
        "next_action": "Next Action",
    }
    return view[list(rename)].rename(columns=rename)
