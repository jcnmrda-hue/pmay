"""Verified-only Taluka-wise PMAY progress aggregation.

Only the original Applications.taluka/village fields assign application locations.
Only applications whose resolved current status is exactly Verified are included.
Every linked DPR, geo-tag and payment row is filtered to those verified application
numbers before aggregation, so rejected, withdrawn, pending and unverified records
cannot leak into Taluka/Village counts through a secondary register.
"""
from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pandas as pd

from status_rules import resolve_application_status


TALUKA_ALIASES = {
    "MOUDA": "MOUDA", "MAUDA": "MOUDA", "MOUD": "MOUDA",
    "HINGNA": "HINGNA", "HINGANA": "HINGNA",
    "PARSHIONI": "PARSEONI", "PARSEONI": "PARSEONI",
    "PAERSEONI": "PARSEONI", "PARSIONI": "PARSEONI", "PARSHIVNI": "PARSEONI",
    "KAMPTEE": "KAMPTEE", "KAMTHI": "KAMPTEE", "KAMPTI": "KAMPTEE",
    "UMRED": "UMRED", "UMRETH": "UMRED",
    "SAONER": "SAONER", "SAVNER": "SAONER",
    "KALMESHWAR": "KALMESHWAR", "KALMESHWER": "KALMESHWAR",
    "KALMESHEWAR": "KALMESHWAR", "KALMESHVAR": "KALMESHWAR",
    "NAGPUR RURAL": "NAGPUR RURAL", "NAGPUR (RURAL)": "NAGPUR RURAL",
}


def canonical_taluka(value: Any) -> str:
    """Normalize known spelling variations while preserving unknown names."""
    raw = "" if value is None else str(value).strip()
    if not raw or raw.casefold() in {"none", "nan", "nat", "<na>", "not mapped", "not available", "unknown"}:
        return "Not Mapped"
    raw = re.sub(r"\s+", " ", raw).strip(" ,.-")
    key = raw.upper()
    if key == "NOT MAPPED":
        return "Not Mapped"
    return TALUKA_ALIASES.get(key, key)


def _read(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> pd.DataFrame:
    return pd.read_sql_query(sql, conn, params=params)


def _amount(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(0.0)


def _empty_result(fund_tx: pd.DataFrame, source_applications: int = 0) -> dict[str, Any]:
    empty = pd.DataFrame()
    return {
        "summary": empty,
        "details": {},
        "mapping": {
            "applications": 0,
            "verified_applications": 0,
            "source_applications": int(source_applications),
            "excluded_non_verified_applications": int(source_applications),
            "mapped_applications": 0,
            "unmapped_applications": 0,
            "taluka_mapped_applications": 0,
            "village_mapped_applications": 0,
            "dpr_records": 0,
            "dpr_mapped": 0,
            "application_geo_records": 0,
            "application_geo_mapped": 0,
            "stage_events": 0,
            "stage_mapped": 0,
            "payment_sheet_rows": 0,
            "payment_sheet_amount": 0.0,
            "cpsms_records": 0,
            "linked_ledger_rows": 0,
        },
        "fund_unallocated": fund_tx,
    }


def build_taluka_dashboard(db_path: str | Path) -> dict[str, Any]:
    """Aggregate only verified applications and their linked source-register rows."""
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.row_factory = sqlite3.Row
        apps_all = _read(conn, """
            SELECT a.application_no, a.category, a.gender, a.special_focus_group,
                   a.in_received, a.in_verified, a.in_pending, a.in_rejected,
                   a.in_withdrawn, a.application_status_raw, a.taluka AS app_taluka,
                   a.village AS app_village
            FROM applications a
        """)
        dpr_all = _read(conn, "SELECT application_no, dpr_no FROM beneficiary_dpr")
        app_geo_all = _read(conn, "SELECT application_no, coordinate_status FROM application_geo_tags")
        stages_all = _read(conn, "SELECT application_no, construction_stage, flag FROM geo_tags")
        payment_sheet_all = _read(conn, """
            SELECT application_no, address_line_2 AS source_taluka, total_amount,
                   quality_status, identity_review_status, category
            FROM payment_sheet_register
        """)
        cpsms_all = _read(conn, """
            SELECT application_no, taluka AS source_taluka, status_group, total_amount,
                   category, identity_match_status
            FROM cpsms_payment_records
        """)
        payments_all = _read(conn, """
            SELECT application_no, amount, payment_status, payment_date
            FROM payments
        """)
        fund_tx = _read(conn, """
            SELECT transaction_id, transaction_type, transaction_status, amount,
                   application_no, dpr_no, transaction_date, reference_no
            FROM fund_transactions
        """)

    source_application_count = int(apps_all["application_no"].nunique()) if not apps_all.empty else 0
    if apps_all.empty:
        return _empty_result(fund_tx, 0)

    apps_all["application_no"] = apps_all["application_no"].fillna("").astype(str).str.strip()
    apps_all["current_status"] = apps_all.apply(
        lambda row: resolve_application_status(row.to_dict()), axis=1
    )
    # Strict filter: the Taluka/Village dashboard counts only current Verified apps.
    apps = apps_all.loc[apps_all["current_status"].eq("Verified")].copy()
    verified_ids = set(apps["application_no"].loc[apps["application_no"].ne("")].tolist())
    if not verified_ids:
        return _empty_result(fund_tx, source_application_count)

    # Use the same Application Number based location resolver as NOC and operational
    # drill-down panels. The explicit location mapping, application register,
    # Gram Panchayat register and beneficiary master are reconciled once here so
    # every Taluka panel reports the same location for the same application.
    from noc_tracking import get_noc_records, init_noc_tracking

    init_noc_tracking(db_path)
    locations = get_noc_records(db_path)[
        ["application_no", "taluka", "village", "location_source"]
    ].drop_duplicates("application_no", keep="first")
    apps = apps.drop(columns=["app_taluka", "app_village"], errors="ignore").merge(
        locations, on="application_no", how="left", validate="one_to_one"
    )
    apps["taluka"] = apps["taluka"].map(canonical_taluka)
    apps["village"] = apps["village"].fillna("Not Mapped").astype(str).str.strip()
    apps["location_source"] = apps["location_source"].fillna("Not Mapped").astype(str)

    def linked_verified(frame: pd.DataFrame) -> pd.DataFrame:
        """Retain only rows linked to the verified application set."""
        if frame.empty or "application_no" not in frame.columns:
            return frame.iloc[0:0].copy()
        out = frame.copy()
        out["application_no"] = out["application_no"].fillna("").astype(str).str.strip()
        return out.loc[out["application_no"].isin(verified_ids)].copy()

    dpr = linked_verified(dpr_all)
    app_geo = linked_verified(app_geo_all)
    stages = linked_verified(stages_all)
    payment_sheet = linked_verified(payment_sheet_all)
    cpsms = linked_verified(cpsms_all)
    payments = linked_verified(payments_all)

    app_loc = apps[[
        "application_no", "taluka", "village", "category", "gender",
        "special_focus_group", "current_status", "location_source",
    ]].copy()

    def attach_application_location(frame: pd.DataFrame) -> pd.DataFrame:
        """Always use the verified Applications register; never source-specific fallbacks."""
        if frame.empty:
            out = frame.copy()
            out["taluka"] = pd.Series(dtype=str)
            out["village"] = pd.Series(dtype=str)
            return out
        out = frame.merge(
            app_loc[["application_no", "taluka", "village"]],
            on="application_no", how="inner", validate="many_to_one",
        )
        return out

    dpr = attach_application_location(dpr)
    app_geo = attach_application_location(app_geo)
    stages = attach_application_location(stages)
    payment_sheet = attach_application_location(payment_sheet)
    cpsms = attach_application_location(cpsms)
    payments = attach_application_location(payments)

    all_talukas = set(apps["taluka"].dropna().tolist())
    all_talukas.add("Not Mapped")

    rows: list[dict[str, Any]] = []
    details: dict[str, dict[str, Any]] = {}
    for taluka in sorted(all_talukas, key=lambda value: (value == "Not Mapped", value)):
        a = apps.loc[apps["taluka"].eq(taluka)].copy()
        d = dpr.loc[dpr["taluka"].eq(taluka)].copy() if not dpr.empty else dpr.copy()
        ag = app_geo.loc[app_geo["taluka"].eq(taluka)].copy() if not app_geo.empty else app_geo.copy()
        gs = stages.loc[stages["taluka"].eq(taluka)].copy() if not stages.empty else stages.copy()
        ps = payment_sheet.loc[payment_sheet["taluka"].eq(taluka)].copy() if not payment_sheet.empty else payment_sheet.copy()
        cp = cpsms.loc[cpsms["taluka"].eq(taluka)].copy() if not cpsms.empty else cpsms.copy()
        pay = payments.loc[payments["taluka"].eq(taluka)].copy() if not payments.empty else payments.copy()

        total_apps = int(a["application_no"].nunique())
        # A conflicting source value is a review item, not a successful mapping.
        valid_taluka = ~a["taluka"].astype(str).str.strip().str.casefold().isin({"not mapped", "multiple / review", "", "unknown"})
        valid_village = ~a["village"].astype(str).str.strip().str.casefold().isin({"not mapped", "multiple / review", "", "unknown", "not available"})
        taluka_mapped = int(a.loc[valid_taluka, "application_no"].nunique())
        village_mapped = int(a.loc[valid_village, "application_no"].nunique())
        fully_mapped = int(a.loc[valid_taluka & valid_village, "application_no"].nunique())
        dpr_beneficiaries = int(d["application_no"].nunique()) if not d.empty else 0
        app_geo_count = int(ag["application_no"].nunique()) if not ag.empty else 0
        geo_valid = int(ag.loc[ag["coordinate_status"].astype(str).str.upper().eq("VALID"), "application_no"].nunique()) if not ag.empty else 0
        geo_invalid = int(app_geo_count - geo_valid)
        stage_apps = int(gs["application_no"].nunique()) if not gs.empty else 0
        stage_events = int(len(gs))
        stage_counts = gs.groupby("construction_stage")["application_no"].nunique().to_dict() if not gs.empty else {}

        ps_amount = float(_amount(ps.get("total_amount", pd.Series(dtype=float))).sum())
        cpsms_groups = cp["status_group"].fillna("NO_STATUS").astype(str).str.upper() if not cp.empty else pd.Series(dtype=str)
        cp_completed = int(cpsms_groups.isin(["PROCESS_COMPLETED_LIST", "SUCCESS_CONFIRMED"]).sum())
        cp_rejected = int(cpsms_groups.eq("REJECTED").sum())
        cp_returned = int(cpsms_groups.eq("RETURNED").sum())
        cp_pending = int(cpsms_groups.eq("PENDING").sum())
        cp_no_status = int(cpsms_groups.eq("NO_STATUS").sum())
        cp_amount_completed = float(_amount(cp.loc[cpsms_groups.isin(["PROCESS_COMPLETED_LIST", "SUCCESS_CONFIRMED"]), "total_amount"]).sum()) if not cp.empty else 0.0
        cp_amount_all = float(_amount(cp.get("total_amount", pd.Series(dtype=float))).sum())
        ledger_amount = float(_amount(pay.get("amount", pd.Series(dtype=float))).sum())

        category_counts = a["category"].fillna("Not specified").astype(str).str.upper().value_counts().to_dict()
        gender_counts = a["gender"].fillna("Not specified").astype(str).str.upper().value_counts().to_dict()
        sf_group_apps = int(a.loc[a["special_focus_group"].fillna("").astype(str).str.strip().ne(""), "application_no"].nunique())
        village_count = int(a.loc[valid_village, "village"].nunique())
        row = {
            "Taluka": taluka,
            "Applications": total_apps,  # every row in this dashboard is Verified
            "Verified Applications": total_apps,
            "Taluka Mapped Applications": taluka_mapped,
            "Village Mapped Applications": village_mapped,
            "Complete Location Mapped": fully_mapped,
            "Location Coverage %": round((fully_mapped / total_apps * 100) if total_apps else 0.0, 1),
            "General": int(category_counts.get("GENERAL", 0)),
            "OBC": int(category_counts.get("OBC", 0)),
            "SC": int(category_counts.get("SC", 0)),
            "ST": int(category_counts.get("ST", 0)),
            "Male": int(gender_counts.get("MALE", 0)),
            "Female": int(gender_counts.get("FEMALE", 0)),
            "Other Gender": int(sum(value for key, value in gender_counts.items() if key not in {"MALE", "FEMALE", "NOT SPECIFIED"})),
            "Special Focus Group": sf_group_apps,
            "Villages Mapped": village_count,
            "Verified": total_apps,
            "DPR Beneficiaries": dpr_beneficiaries,
            "DPR Coverage %": round((dpr_beneficiaries / total_apps * 100) if total_apps else 0.0, 1),
            "Application Geo-tagged": app_geo_count,
            "Geo Valid": geo_valid,
            "Geo Invalid": geo_invalid,
            "Geo Coverage %": round((app_geo_count / total_apps * 100) if total_apps else 0.0, 1),
            "Construction Stage Apps": stage_apps,
            "Stage Events": stage_events,
            "Grounding/Excavation": int(stage_counts.get("Grounding/Excavation", 0)),
            "Foundation": int(stage_counts.get("Foundation", 0)),
            "Lintel": int(stage_counts.get("Lintel", 0)),
            "Roof": int(stage_counts.get("Roof", 0)),
            "Payment Sheet Rows": int(len(ps)),
            "Payment Sheet Amount (₹)": round(ps_amount, 2),
            "CPSMS Process Completed": cp_completed,
            "CPSMS Transfer Rejected": cp_rejected,
            "CPSMS Transfer Returned": cp_returned,
            "CPSMS Transfer Pending": cp_pending,
            "CPSMS No Status": cp_no_status,
            "CPSMS Process Amount (₹)": round(cp_amount_completed, 2),
            "CPSMS Listed Amount (₹)": round(cp_amount_all, 2),
            "Payment Register Difference (₹)": round(ps_amount - cp_amount_all, 2),
            "Linked Ledger Rows": int(len(pay)),
            "Ledger Amount (₹)": round(ledger_amount, 2),
        }
        rows.append(row)

        cat = a.groupby("category", dropna=False)["application_no"].nunique().reset_index(name="Applications").rename(columns={"category": "Category"})
        gender = a.groupby("gender", dropna=False)["application_no"].nunique().reset_index(name="Applications").rename(columns={"gender": "Gender"})
        status = pd.DataFrame([{"Resolved Application Status": "Verified", "Applications": total_apps}])
        village = a.loc[a["village"].str.strip().ne("")].groupby("village")["application_no"].nunique().sort_values(ascending=False).reset_index(name="Applications").rename(columns={"village": "Village"})
        dpr_breakdown = d.groupby("dpr_no")["application_no"].nunique().reset_index(name="Beneficiaries").rename(columns={"dpr_no": "DPR"}) if not d.empty else pd.DataFrame(columns=["DPR", "Beneficiaries"])
        stage_breakdown = gs.groupby("construction_stage").agg(Applications=("application_no", "nunique"), Events=("application_no", "size")).reset_index().rename(columns={"construction_stage": "Construction Stage"}) if not gs.empty else pd.DataFrame(columns=["Construction Stage", "Applications", "Events"])
        location_sources = a.groupby("location_source", dropna=False)["application_no"].nunique().reset_index(name="Applications").rename(columns={"location_source": "Location Source"})
        app_geo_breakdown = pd.DataFrame([
            {"Geo-tag Status": "Valid Coordinates", "Applications": geo_valid},
            {"Geo-tag Status": "Missing / Invalid Coordinates", "Applications": geo_invalid},
        ])
        cpsms_breakdown = cp.groupby("status_group", dropna=False).agg(
            Records=("status_group", "size"),
            **{"Listed Amount (₹)": ("total_amount", lambda values: float(_amount(values).sum()))},
        ).reset_index().rename(columns={"status_group": "Source Status"}) if not cp.empty else pd.DataFrame(columns=["Source Status", "Records", "Listed Amount (₹)"])
        ps_quality = ps.groupby("quality_status", dropna=False).agg(
            Rows=("quality_status", "size"),
            **{"Listed Amount (₹)": ("total_amount", lambda values: float(_amount(values).sum()))},
        ).reset_index().rename(columns={"quality_status": "Data Quality"}) if not ps.empty else pd.DataFrame(columns=["Data Quality", "Rows", "Listed Amount (₹)"])
        payment_ledger = pay.groupby("payment_status", dropna=False).agg(
            Rows=("payment_status", "size"),
            **{"Amount (₹)": ("amount", lambda values: float(_amount(values).sum()))},
        ).reset_index().rename(columns={"payment_status": "Ledger Status"}) if not pay.empty else pd.DataFrame(columns=["Ledger Status", "Rows", "Amount (₹)"])
        details[taluka] = {
            "applications": a,
            "categories": cat,
            "gender": gender,
            "status": status,
            "villages": village,
            "location_sources": location_sources,
            "dpr": dpr_breakdown,
            "application_geo": app_geo_breakdown,
            "stages": stage_breakdown,
            "cpsms": cpsms_breakdown,
            "payment_sheet_quality": ps_quality,
            "ledger": payment_ledger,
            "fund_unallocated": fund_tx[fund_tx["application_no"].fillna("").astype(str).str.strip().eq("")].copy() if not fund_tx.empty else fund_tx.copy(),
        }

    summary = pd.DataFrame(rows).sort_values(["Taluka"], key=lambda series: series.eq("Not Mapped")).reset_index(drop=True)
    verified_applications = int(apps["application_no"].nunique())
    valid_taluka = ~apps["taluka"].astype(str).str.strip().str.casefold().isin({"not mapped", "multiple / review", "", "unknown"})
    valid_village = ~apps["village"].astype(str).str.strip().str.casefold().isin({"not mapped", "multiple / review", "", "unknown", "not available"})
    taluka_mapped = int(apps.loc[valid_taluka, "application_no"].nunique())
    village_mapped = int(apps.loc[valid_village, "application_no"].nunique())
    fully_mapped = int(apps.loc[valid_taluka & valid_village, "application_no"].nunique())
    mapping = {
        "applications": verified_applications,
        "verified_applications": verified_applications,
        "source_applications": source_application_count,
        "excluded_non_verified_applications": source_application_count - verified_applications,
        "mapped_applications": fully_mapped,
        "unmapped_applications": verified_applications - fully_mapped,
        "taluka_mapped_applications": taluka_mapped,
        "village_mapped_applications": village_mapped,
        "dpr_records": int(dpr["application_no"].nunique()) if not dpr.empty else 0,
        "dpr_mapped": int(dpr.loc[dpr["taluka"].ne("Not Mapped"), "application_no"].nunique()) if not dpr.empty else 0,
        "application_geo_records": int(app_geo["application_no"].nunique()) if not app_geo.empty else 0,
        "application_geo_mapped": int(app_geo.loc[app_geo["taluka"].ne("Not Mapped"), "application_no"].nunique()) if not app_geo.empty else 0,
        "stage_events": int(len(stages)),
        "stage_mapped": int(stages.loc[stages["taluka"].ne("Not Mapped"), "application_no"].nunique()) if not stages.empty else 0,
        "payment_sheet_rows": int(len(payment_sheet)),
        "payment_sheet_amount": float(_amount(payment_sheet.get("total_amount", pd.Series(dtype=float))).sum()),
        "cpsms_records": int(len(cpsms)),
        "linked_ledger_rows": int(len(payments)),
    }
    return {"summary": summary, "details": details, "mapping": mapping, "fund_unallocated": fund_tx}
