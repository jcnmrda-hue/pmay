"""Taluka-wise actionable drill-downs for PMAY mapping, geo-tagging and payments.

All application-level counts are unique Application Numbers. Geo-tag, payment,
NOC and PMAY verification statuses are separate facts. The module derives
report views only; it does not mutate source records.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pandas as pd

from noc_tracking import get_noc_records, OFFICIAL_TALUKAS
from payment_installment_workflow import get_installment_records
from taluka_analytics import canonical_taluka
from workflow_status import build_application_workflow

STAGE_ALIASES = {
    "GROUNDING": "Grounding/Excavation",
    "GROUNDING/EXCAVATION": "Grounding/Excavation",
    "EXCAVATION": "Grounding/Excavation",
    "FOUNDATION": "Foundation",
    "LINTEL": "Lintel",
    "ROOF": "Roof",
}
STAGES = ["Grounding/Excavation", "Foundation", "Lintel", "Roof"]
INSTALLMENTS = [("I1", "First Installment"), ("I2", "Second Installment"), ("IF", "Final Installment")]
PAYMENT_QUEUE_PENDING = {"Pending Verification", "Payment to Make"}
PAYMENT_PROCESS_FOLLOWUP = {
    "Payment Process Pending / In Process",
    "Failed / Returned – Review Required",
    "Process Completed List – Bank Credit Not Verified",
    "Mixed Payment Results – Reconciliation Required",
}


OPERATIONAL_TOTAL_FIELDS = [
    "Verified Applications",
    "Taluka Mapping Pending",
    "Village Mapping Pending",
    "DPR Inclusion Pending",
    "Location Mapped",
    "Geo-tag Pending",
    "Payment Pending",
    "NOC Pending",
]

def append_operational_total_row(summary: pd.DataFrame) -> pd.DataFrame:
    """Append a clickable all-taluka total row for each independent KPI.

    These columns overlap and must not be summed with each other. Each column
    is independently summed across the mutually exclusive taluka buckets.
    """
    if summary is None or summary.empty:
        return summary.copy() if isinstance(summary, pd.DataFrame) else pd.DataFrame()
    total = {"Taluka": "TOTAL - ALL VERIFIED APPLICATIONS"}
    for field in OPERATIONAL_TOTAL_FIELDS:
        values = summary[field] if field in summary.columns else pd.Series(dtype=float)
        total[field] = int(pd.to_numeric(values, errors="coerce").fillna(0).sum())
    return pd.concat([summary.copy(), pd.DataFrame([total])], ignore_index=True)


def _stage_map(db_path: str | Path) -> dict[str, set[str]]:
    """Return approved construction stages keyed by exact Application Number."""
    with closing(sqlite3.connect(str(db_path), timeout=30)) as conn:
        rows = conn.execute(
            """SELECT application_no, construction_stage FROM geo_tags
               WHERE UPPER(TRIM(COALESCE(flag,''))) IN ('APPROVED','VERIFIED','VALID')"""
        ).fetchall()
    result: dict[str, set[str]] = {}
    for app_no, raw_stage in rows:
        stage = STAGE_ALIASES.get(str(raw_stage or "").strip().upper(), "")
        if app_no and stage:
            result.setdefault(str(app_no).strip(), set()).add(stage)
    return result


def _safe_text(series: pd.Series, default: str = "") -> pd.Series:
    return series.fillna(default).astype(str).str.strip()


def build_taluka_operational_data(db_path: str | Path) -> dict[str, pd.DataFrame]:
    """Build unique-application detail and taluka summaries for operational queues.

    Geo-tag Pending includes both missing/invalid application coordinates and
    records awaiting coordinate review. Payment Pending counts a unique
    beneficiary once when at least one stage-eligible installment is awaiting
    verification/payment, or its CPSMS process status needs follow-up. A stage
    event alone does not create a payment due before the installment milestone.
    """
    people = get_noc_records(db_path)
    workflow = build_application_workflow(db_path)

    if people is None or people.empty:
        empty = pd.DataFrame()
        return {"applications": empty, "beneficiaries": empty, "installments": empty, "summary": empty}

    people = people.copy()
    people["application_no"] = _safe_text(people["application_no"])
    people = people[people["application_no"].ne("")].drop_duplicates("application_no", keep="first")

    if workflow is None or workflow.empty:
        workflow = pd.DataFrame(columns=[
            "application_no", "citizen_status", "dpr_status", "application_geotag_status",
            "construction_stage_status", "payment_process_status", "stage_count", "stage_list",
        ])
    workflow = workflow.copy()
    workflow["application_no"] = _safe_text(workflow["application_no"])
    workflow = workflow[workflow["application_no"].ne("")].drop_duplicates("application_no", keep="first")

    use_wf = [c for c in [
        "application_no", "citizen_status", "dpr_status", "application_geotag_status",
        "construction_stage_status", "payment_process_status", "stage_count", "stage_list",
        "coordinate_status", "payment_success_count", "payment_pending_count", "payment_failed_count",
    ] if c in workflow.columns]
    detail = people.merge(workflow[use_wf], on="application_no", how="left", validate="one_to_one")

    if "citizen_status" not in detail.columns:
        detail["citizen_status"] = detail.get("application_status", "")
    detail["citizen_status"] = _safe_text(detail["citizen_status"])
    detail["noc_status"] = _safe_text(detail.get("noc_status", pd.Series(index=detail.index, dtype=object)), "Pending")
    detail["taluka"] = detail["taluka"].map(canonical_taluka)
    detail["village"] = _safe_text(detail.get("village", pd.Series(index=detail.index, dtype=object)), "Not Mapped")
    detail["gram_panchayat"] = _safe_text(detail.get("gram_panchayat", pd.Series(index=detail.index, dtype=object)))
    detail["dpr_list"] = _safe_text(detail.get("dpr_list", pd.Series(index=detail.index, dtype=object)), "Not in DPR")
    detail.loc[detail["dpr_list"].eq(""), "dpr_list"] = "Not in DPR"
    detail["has_dpr"] = detail["dpr_list"].str.strip().ne("") & ~detail["dpr_list"].str.casefold().isin({"not in dpr", "none", "nan"})
    detail["record_type"] = _safe_text(detail.get("record_type", pd.Series(index=detail.index, dtype=object)), "Applicant")
    detail["is_beneficiary"] = detail["record_type"].isin(["Applicant + Beneficiary", "Beneficiary"]) & detail["has_dpr"]

    review_markers = {"not mapped", "multiple / review", "unknown", ""}
    detail["taluka_mapping_pending"] = detail["taluka"].str.casefold().isin(review_markers)
    detail["village_mapping_pending"] = detail["village"].str.casefold().isin(review_markers | {"not available"})
    detail["dpr_mapping_pending"] = ~detail["has_dpr"]

    detail["application_geotag_status"] = _safe_text(
        detail.get("application_geotag_status", pd.Series(index=detail.index, dtype=object)),
        "Pending for Geotagging",
    )
    detail.loc[detail["application_geotag_status"].eq(""), "application_geotag_status"] = "Pending for Geotagging"
    detail["application_geo_pending"] = detail["application_geotag_status"].eq("Pending for Geotagging")
    detail["coordinate_review_pending"] = detail["application_geotag_status"].eq("Coordinate Review Required")
    detail["application_geo_completed"] = detail["application_geotag_status"].eq("Application Geo-tagged")
    detail["geo_tag_pending"] = detail["application_geo_pending"] | detail["coordinate_review_pending"]
    detail["noc_pending"] = detail["noc_status"].str.casefold().eq("pending")

    detail["payment_process_status"] = _safe_text(
        detail.get("payment_process_status", pd.Series(index=detail.index, dtype=object)),
        "Not Yet at Construction Payment Stage",
    )
    stage_map = _stage_map(db_path)
    for stage in STAGES:
        col = "stage_" + stage.lower().replace("/", "_").replace(" ", "_")
        detail[col] = detail["application_no"].map(lambda app_no, s=stage: s in stage_map.get(str(app_no), set()))

    verified = detail[detail["citizen_status"].eq("Verified")].copy()
    beneficiaries = verified[verified["is_beneficiary"]].copy()

    installments = get_installment_records(db_path)
    if installments is None or installments.empty:
        installments = pd.DataFrame(columns=[
            "application_no", "beneficiary_name", "taluka", "village", "gram_panchayat", "dpr",
            "installment_code", "installment", "queue_status", "payment_status", "expected_amount",
            "paid_amount", "balance_due", "verification_status", "stage_completed", "citizen_status", "noc_status",
        ])
    else:
        installments = installments.copy()
        installments["application_no"] = _safe_text(installments["application_no"])
        installments["taluka"] = installments["taluka"].map(canonical_taluka)
        installments = installments.drop_duplicates(["application_no", "installment_code"], keep="last")
        installments = installments[
            installments["citizen_status"].eq("Verified")
            & installments["dpr"].fillna("Not in DPR").astype(str).ne("Not in DPR")
        ].copy()

    # Build app-level payment follow-up once, then merge back to the verified
    # people table. Multiple due installments never inflate the application count.
    install_pending = installments[installments["queue_status"].isin(PAYMENT_QUEUE_PENDING)].copy() if not installments.empty else installments.copy()
    install_pending_ids = set(install_pending["application_no"].astype(str)) if not install_pending.empty else set()
    process_pending_ids = set(
        verified.loc[verified["payment_process_status"].isin(PAYMENT_PROCESS_FOLLOWUP), "application_no"].astype(str)
    )
    payment_pending_ids = install_pending_ids | process_pending_ids
    detail["payment_pending"] = detail["application_no"].astype(str).isin(payment_pending_ids)

    payment_detail_map: dict[str, list[str]] = {}
    if not install_pending.empty:
        for app_no, group in install_pending.groupby("application_no", sort=False):
            items = []
            for _, item in group.iterrows():
                balance = pd.to_numeric(pd.Series([item.get("balance_due")]), errors="coerce").iloc[0]
                balance_text = f"; balance ₹{balance:,.0f}" if pd.notna(balance) else "; sanction amount to be entered"
                items.append(f"{item.get('installment','Installment')}: {item.get('queue_status','Pending')}{balance_text}")
            payment_detail_map[str(app_no)] = items
    for _, item in verified.loc[verified["payment_process_status"].isin(PAYMENT_PROCESS_FOLLOWUP)].iterrows():
        payment_detail_map.setdefault(str(item["application_no"]), []).append(f"CPSMS: {item['payment_process_status']}")
    detail["payment_pending_details"] = detail["application_no"].map(
        lambda app_no: " | ".join(payment_detail_map.get(str(app_no), []))
    )

    verified = detail[detail["citizen_status"].eq("Verified")].copy()
    beneficiaries = verified[verified["is_beneficiary"]].copy()

    # Include all official talukas even when no Verified applications are present.
    talukas = set(OFFICIAL_TALUKAS) | set(verified["taluka"].tolist())
    summary_rows: list[dict[str, Any]] = []
    for taluka in sorted(talukas, key=lambda x: (x == "Not Mapped", x)):
        a = verified[verified["taluka"].eq(taluka)]
        b = beneficiaries[beneficiaries["taluka"].eq(taluka)]
        p = installments[installments["taluka"].eq(taluka)] if not installments.empty else installments
        row: dict[str, Any] = {
            "Taluka": taluka,
            "Verified Applications": int(a["application_no"].nunique()),
            "Taluka Mapping Pending": int(a.loc[a["taluka_mapping_pending"], "application_no"].nunique()),
            "Village Mapping Pending": int(a.loc[a["village_mapping_pending"], "application_no"].nunique()),
            "Location Mapped": int(a.loc[(~a["taluka_mapping_pending"]) & (~a["village_mapping_pending"]), "application_no"].nunique()),
            "DPR Inclusion Pending": int(a.loc[a["dpr_mapping_pending"], "application_no"].nunique()),
            "Geo-tag Pending": int(a.loc[a["geo_tag_pending"], "application_no"].nunique()),
            "Application Geo-tagged": int(a.loc[a["application_geo_completed"], "application_no"].nunique()),
            "Application Geo-tag Pending": int(a.loc[a["application_geo_pending"], "application_no"].nunique()),
            "Coordinate Review Required": int(a.loc[a["coordinate_review_pending"], "application_no"].nunique()),
            "NOC Pending": int(a.loc[a["noc_pending"], "application_no"].nunique()),
            "Payment Pending": int(a.loc[a["payment_pending"], "application_no"].nunique()),
            "DPR Beneficiaries": int(b["application_no"].nunique()),
            "Payment Pending (No Process Record)": int(a["payment_process_status"].eq("Pending for Payment & Process").sum()),
            "CPSMS Process Pending": int(a["payment_process_status"].eq("Payment Process Pending / In Process").sum()),
            "CPSMS Failed / Returned": int(a["payment_process_status"].eq("Failed / Returned – Review Required").sum()),
            "CPSMS Success Recorded": int(a["payment_process_status"].eq("Payment Success Recorded").sum()),
            "CPSMS Completed List – Bank Credit Unverified": int(a["payment_process_status"].eq("Process Completed List – Bank Credit Not Verified").sum()),
            "CPSMS Mixed Payment Review": int(a["payment_process_status"].eq("Mixed Payment Results – Reconciliation Required").sum()),
        }
        for stage in STAGES:
            col = "stage_" + stage.lower().replace("/", "_").replace(" ", "_")
            completed = int(b.loc[b[col], "application_no"].nunique()) if not b.empty else 0
            row[f"{stage} Completed"] = completed
            row[f"Pending {stage}"] = max(int(b["application_no"].nunique()) - completed, 0)
        for code, _label in INSTALLMENTS:
            group = p[p["installment_code"].eq(code)] if not p.empty else p
            row[f"{code} Pending Verification"] = int(group["queue_status"].eq("Pending Verification").sum()) if not group.empty else 0
            row[f"{code} Payment to Make"] = int(group["queue_status"].eq("Payment to Make").sum()) if not group.empty else 0
            row[f"{code} Paid"] = int(group["queue_status"].eq("Payment Completed").sum()) if not group.empty else 0
            row[f"{code} Partially Paid"] = int(group["payment_status"].eq("PARTIAL").sum()) if not group.empty else 0
            payment_to_make = group[group["queue_status"].eq("Payment to Make")] if not group.empty else group
            row[f"{code} Payment to Make Amount (₹)"] = float(pd.to_numeric(payment_to_make.get("balance_due", pd.Series(dtype=float)), errors="coerce").fillna(0).sum()) if not payment_to_make.empty else 0.0
        summary_rows.append(row)

    summary = pd.DataFrame(summary_rows)
    return {"applications": verified, "beneficiaries": beneficiaries, "installments": installments, "summary": summary}
