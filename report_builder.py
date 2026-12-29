from __future__ import annotations

import base64
import html
import mimetypes
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pandas as pd

from status_rules import resolve_application_status, status_case_sql
from pmay_engine import connect


def _df(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> pd.DataFrame:
    return pd.read_sql_query(sql, conn, params=params)


def _count(value: object) -> str:
    try:
        return f"{int(value or 0):,}"
    except Exception:
        return "0"


def _money(value: object) -> float:
    text = re.sub(r"[^0-9.\-]", "", str(value or ""))
    try:
        return float(text) if text else 0.0
    except ValueError:
        return 0.0


def _cr(value: object) -> str:
    amount = Decimal(str(value or 0)) / Decimal("10000000")
    amount = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"₹{amount:,.2f} Cr"


def _cr3(value: object) -> str:
    """Keep source-register amounts exact to 0.001 crore (₹10,000)."""
    amount = Decimal(str(value or 0)) / Decimal("10000000")
    amount = amount.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    return f"₹{amount:,.3f} Cr"


def _local_logo_data_url(path: Path) -> str:
    """Return a self-contained image URL so logos render in both Streamlit and printed PDFs."""
    if not path.is_file():
        return ""
    suffix = path.suffix.lower()
    mime = "image/webp" if suffix == ".webp" else mimetypes.guess_type(path.name)[0] or "image/png"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def _svg_bar(fraction: float, color: str, label: str = "Progress") -> str:
    """Print-safe vector progress bar; SVG fills survive browser print settings."""
    try:
        ratio = max(0.0, min(float(fraction), 1.0))
    except (TypeError, ValueError):
        ratio = 0.0
    width = ratio * 600.0
    safe_label = html.escape(label, quote=True)
    return (
        '<svg class="bar-svg" viewBox="0 0 600 16" role="img" '
        f'aria-label="{safe_label}" xmlns="http://www.w3.org/2000/svg">'
        '<rect x="0" y="2" width="600" height="12" rx="6" fill="#e7edf3" stroke="#cbd5df" stroke-width="1"/>'
        f'<rect x="0" y="2" width="{width:.2f}" height="12" rx="6" fill="{color}"/>'
        '</svg>'
    )


def build_report_html(db_path: str | Path, root_dir: str | Path, report_kind: str,
                      selected_dpr: str = "All", include_photos: bool = False,
                      selected_photo_apps: list[str] | None = None,
                      language: str = "English", show_toolbar: bool = True) -> str:
    """Build a self-contained, browser-printable A4 landscape officer report."""
    root = Path(root_dir).resolve()
    media_root = (root / "media" / "geo_photos").resolve()
    selected_photo_apps = selected_photo_apps or []
    marathi = language == "मराठी"
    t = lambda en, mr: mr if marathi else en

    with connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        status_sql = status_case_sql("a")
        dpr_filter = "" if selected_dpr == "All" else " AND EXISTS (SELECT 1 FROM beneficiary_dpr x WHERE x.application_no=a.application_no AND x.dpr_no=?)"
        params = () if selected_dpr == "All" else (selected_dpr,)
        # The Executive Dashboard is the public-facing status overview and must
        # show the full application-status population, including Rejected and
        # Withdrawn. Those records remain excluded from all operational datasets
        # below (DPR, Geo-tagging, payment and construction progress).
        if report_kind == "Executive Dashboard":
            apps = _df(conn, f"SELECT a.* FROM applications a WHERE 1=1 {dpr_filter} ORDER BY a.application_no", params)
        else:
            apps = _df(conn, f"SELECT a.* FROM applications a WHERE ({status_sql}) NOT IN ('Rejected','Withdrawn') {dpr_filter} ORDER BY a.application_no", params)
        if selected_dpr != "All":
            geo = _df(conn, f"""SELECT g.* FROM geo_tags g LEFT JOIN applications a ON a.application_no=g.application_no
                WHERE g.dpr_no=? AND (a.application_no IS NULL OR ({status_sql}) NOT IN ('Rejected','Withdrawn'))
                ORDER BY g.construction_stage,g.application_no""", (selected_dpr,))
            dpr_df = _df(conn, f"""SELECT d.dpr_no AS dpr, COUNT(DISTINCT d.application_no) AS beneficiaries,
                COUNT(DISTINCT CASE WHEN ({status_sql})='Verified' THEN d.application_no END) AS verified,
                COUNT(DISTINCT CASE WHEN ({status_sql})='Pending' THEN d.application_no END) AS pending
                FROM beneficiary_dpr d LEFT JOIN applications a ON a.application_no=d.application_no
                WHERE d.dpr_no=? AND ({status_sql}) NOT IN ('Rejected','Withdrawn') GROUP BY d.dpr_no""", (selected_dpr,))
        else:
            geo = _df(conn, f"""SELECT g.* FROM geo_tags g LEFT JOIN applications a ON a.application_no=g.application_no
                WHERE a.application_no IS NULL OR ({status_sql}) NOT IN ('Rejected','Withdrawn')
                ORDER BY g.dpr_no,g.construction_stage,g.application_no""")
            dpr_df = _df(conn, f"""SELECT d.dpr_no AS dpr, COUNT(DISTINCT d.application_no) AS beneficiaries,
                COUNT(DISTINCT CASE WHEN ({status_sql})='Verified' THEN d.application_no END) AS verified,
                COUNT(DISTINCT CASE WHEN ({status_sql})='Pending' THEN d.application_no END) AS pending
                FROM beneficiary_dpr d LEFT JOIN applications a ON a.application_no=d.application_no
                WHERE ({status_sql}) NOT IN ('Rejected','Withdrawn')
                GROUP BY d.dpr_no ORDER BY CAST(d.dpr_no AS INTEGER)""")

        application_geo = _df(conn, f"""SELECT g.* FROM application_geo_tags g
            LEFT JOIN applications a ON a.application_no=g.application_no
            WHERE a.application_no IS NULL OR ({status_sql}) NOT IN ('Rejected','Withdrawn')
            ORDER BY g.application_no""")
        if selected_dpr != "All" and not application_geo.empty:
            dpr_apps_for_geo = set(_df(conn, "SELECT application_no FROM beneficiary_dpr WHERE dpr_no=?", (selected_dpr,))["application_no"].astype(str))
            application_geo = application_geo[application_geo["application_no"].astype(str).isin(dpr_apps_for_geo)]
        payments = _df(conn, f"""SELECT p.* FROM payments p LEFT JOIN applications a ON a.application_no=p.application_no
            WHERE a.application_no IS NULL OR ({status_sql}) NOT IN ('Rejected','Withdrawn')
            ORDER BY p.application_no,p.installment""")
        cpsms = _df(conn, f"""SELECT c.* FROM cpsms_payment_records c LEFT JOIN applications a ON a.application_no=c.application_no
            WHERE COALESCE(c.application_no,'')='' OR a.application_no IS NULL OR ({status_sql}) NOT IN ('Rejected','Withdrawn')
            ORDER BY c.category,c.beneficiary_name""")
        payment_sheet = _df(conn, f"""SELECT p.* FROM payment_sheet_register p LEFT JOIN applications a ON a.application_no=p.application_no
            WHERE COALESCE(p.application_no,'')='' OR a.application_no IS NULL OR ({status_sql}) NOT IN ('Rejected','Withdrawn')
            ORDER BY p.category,p.beneficiary_name""")
        fund_transactions = _df(conn, "SELECT * FROM fund_transactions ORDER BY transaction_date")
        fund_settings = _df(conn, "SELECT setting_value FROM fund_settings WHERE setting_key='assistance_per_beneficiary'")
        if selected_dpr != "All" and not payments.empty:
            dpr_apps = set(_df(conn, "SELECT application_no FROM beneficiary_dpr WHERE dpr_no=?", (selected_dpr,))["application_no"].astype(str))
            payments = payments[payments["application_no"].astype(str).isin(dpr_apps)]

        if include_photos:
            if selected_photo_apps:
                marks = ",".join("?" for _ in selected_photo_apps)
                photo_rows = _df(conn, f"SELECT * FROM field_images WHERE application_no IN ({marks}) ORDER BY created_at DESC LIMIT 18", tuple(selected_photo_apps))
            elif selected_dpr == "All":
                photo_rows = _df(conn, "SELECT * FROM field_images ORDER BY created_at DESC LIMIT 18")
            else:
                photo_rows = _df(conn, "SELECT * FROM field_images WHERE dpr_no=? ORDER BY created_at DESC LIMIT 18", (selected_dpr,))
        else:
            photo_rows = pd.DataFrame()

    total = len(apps)
    if not apps.empty:
        apps["_resolved_status"] = apps.apply(lambda row: resolve_application_status(row.to_dict()), axis=1)
        # Keep the historical source-membership meaning of Received, while the
        # other bars reflect the exclusive current status resolved by v9.5.
        received = int(apps["in_received"].fillna(0).map(
            lambda value: str(value).strip().lower() not in {"", "0", "0.0", "false", "no", "none", "nan", "<na>"}
        ).sum())
        verified = int((apps["_resolved_status"] == "Verified").sum())
        pending = int((apps["_resolved_status"] == "Pending").sum())
        rejected = int((apps["_resolved_status"] == "Rejected").sum())
        withdrawn = int((apps["_resolved_status"] == "Withdrawn").sum())
    else:
        received = verified = pending = rejected = withdrawn = 0

    if not payments.empty:
        payments = payments.copy()
        payments["_amount_num"] = payments["amount"].map(_money)
        status = payments["payment_status"].fillna("").astype(str).str.lower()
        paid = payments[status.str.contains(r"paid|success|credited", regex=True)]
        pend = payments[status.str.contains(r"pending|process", regex=True)]
        failed = payments[status.str.contains(r"fail|reject|return", regex=True)]
        total_amount = payments["_amount_num"].sum()
        paid_amount = paid["_amount_num"].sum()
        pending_amount = pend["_amount_num"].sum() + failed["_amount_num"].sum()
    else:
        total_amount = paid_amount = pending_amount = 0.0

    if not cpsms.empty:
        completed_cpsms = cpsms[cpsms["status_group"].isin(["PROCESS_COMPLETED_LIST", "SUCCESS_CONFIRMED"])]
        rejected_cpsms = cpsms[cpsms["status_group"] == "REJECTED"]
        returned_cpsms = cpsms[cpsms["status_group"] == "RETURNED"]
        pending_cpsms = cpsms[cpsms["status_group"] == "PENDING"]
        blank_cpsms = cpsms[cpsms["status_group"] == "NO_STATUS"]
        cpsms_completed_amount = float(pd.to_numeric(completed_cpsms["total_amount"], errors="coerce").fillna(0).sum())
        cpsms_rejected_amount = float(pd.to_numeric(rejected_cpsms["total_amount"], errors="coerce").fillna(0).sum())
        cpsms_returned_amount = float(pd.to_numeric(returned_cpsms["total_amount"], errors="coerce").fillna(0).sum())
        cpsms_pending_amount = float(pd.to_numeric(pending_cpsms["total_amount"], errors="coerce").fillna(0).sum())
        cpsms_blank_amount = float(pd.to_numeric(blank_cpsms["total_amount"], errors="coerce").fillna(0).sum())
        category_summary = []
        for category, part in cpsms.groupby("category", dropna=False):
            proc_part = part[part["status_group"].isin(["PROCESS_COMPLETED_LIST", "SUCCESS_CONFIRMED"])]
            rej_part = part[part["status_group"] == "REJECTED"]
            ret_part = part[part["status_group"] == "RETURNED"]
            pending_part = part[part["status_group"] == "PENDING"]
            blank_part = part[part["status_group"] == "NO_STATUS"]
            category_summary.append((
                str(category or "Not specified"), len(proc_part), len(rej_part), len(ret_part), len(pending_part), len(blank_part),
                float(pd.to_numeric(proc_part["total_amount"], errors="coerce").fillna(0).sum()),
            ))
    else:
        completed_cpsms = rejected_cpsms = returned_cpsms = pending_cpsms = blank_cpsms = pd.DataFrame()
        cpsms_completed_amount = cpsms_rejected_amount = cpsms_returned_amount = cpsms_pending_amount = cpsms_blank_amount = 0.0
        category_summary = []
    if not payment_sheet.empty:
        payment_sheet_rows = len(payment_sheet)
        payment_sheet_codes = int(payment_sheet["cpsms_beneficiary_code"].nunique())
        payment_sheet_linked_rows = int(payment_sheet["application_no"].fillna("").astype(str).str.strip().ne("").sum())
        payment_sheet_linked = int(payment_sheet.loc[payment_sheet["application_no"].fillna("").astype(str).str.strip().ne(""), "application_no"].nunique())
        payment_sheet_amount = float(pd.to_numeric(payment_sheet["total_amount"], errors="coerce").fillna(0).sum())
        payment_sheet_missing = int((payment_sheet["quality_status"] == "AMOUNT_NOT_PROVIDED").sum())
        payment_sheet_partial = int((payment_sheet["quality_status"] == "PARTIAL_SHARE_ONLY").sum())
        payment_sheet_alignment = int((payment_sheet["quality_status"] == "ROW_ALIGNMENT_REVIEW").sum())
        payment_sheet_full = int((payment_sheet["quality_status"] == "AMOUNTS_LISTED_NOT_PAYMENT_PROOF").sum())
        payment_sheet_centre_sum = float(pd.to_numeric(payment_sheet["centre_share_amount"], errors="coerce").fillna(0).sum())
        payment_sheet_state_sum = float(pd.to_numeric(payment_sheet["state_share_amount"], errors="coerce").fillna(0).sum())
        payment_sheet_share_gap = payment_sheet_centre_sum + payment_sheet_state_sum - payment_sheet_amount
        payment_sheet_duplicate_codes = int(payment_sheet.groupby("cpsms_beneficiary_code").size().gt(1).sum())
        payment_sheet_duplicate_rows = int(payment_sheet.groupby("cpsms_beneficiary_code").size().loc[lambda counts: counts.gt(1)].sum()) if payment_sheet_duplicate_codes else 0
        payment_sheet_identity_mismatch_rows = int((payment_sheet["identity_review_status"] == "IDENTITY_MISMATCH_REVIEW").sum())
        payment_sheet_duplicate_review_amount = float(pd.to_numeric(
            payment_sheet.loc[payment_sheet["identity_review_status"].isin(["IDENTITY_MISMATCH_REVIEW", "DUPLICATE_CODE_REVIEW"]), "total_amount"],
            errors="coerce",
        ).fillna(0).sum())
    else:
        payment_sheet_rows = payment_sheet_codes = payment_sheet_linked = payment_sheet_linked_rows = 0
        payment_sheet_amount = 0.0
        payment_sheet_missing = payment_sheet_partial = payment_sheet_alignment = payment_sheet_full = payment_sheet_duplicate_codes = 0
        payment_sheet_duplicate_rows = payment_sheet_identity_mismatch_rows = 0
        payment_sheet_duplicate_review_amount = 0.0
        payment_sheet_centre_sum = payment_sheet_state_sum = payment_sheet_share_gap = 0.0

    if not fund_transactions.empty:
        tx_status = fund_transactions["transaction_status"].fillna("").astype(str).str.lower()
        receipt_mask = (fund_transactions["transaction_type"] == "RECEIPT") & tx_status.str.contains(r"received|credited|success|released|transferred", regex=True)
        disb_mask = (fund_transactions["transaction_type"] == "DISBURSEMENT") & tx_status.str.contains(r"paid|success|credited|transferred|completed", regex=True)
        received_tx = fund_transactions[receipt_mask]
        disb_tx = fund_transactions[disb_mask]
    else:
        received_tx = disb_tx = pd.DataFrame()
    received_amount = float(pd.to_numeric(received_tx.get("amount", pd.Series(dtype=float)), errors="coerce").fillna(0).sum())
    ledger_expenditure = float(pd.to_numeric(disb_tx.get("amount", pd.Series(dtype=float)), errors="coerce").fillna(0).sum())
    requirement_rate = float(fund_settings.iloc[0, 0]) if not fund_settings.empty else 250000.0
    requirement_amount = (int(dpr_df["beneficiaries"].sum()) if not dpr_df.empty else 0) * requirement_rate
    expenditure_amount = ledger_expenditure + cpsms_completed_amount
    balance_text = _cr(received_amount-expenditure_amount) if not received_tx.empty else t("Not available","उपलब्ध नाही")

    title_map = {
        "Executive Dashboard": t("PMAY 2.0 | BLC Application, Approval & Progress Status", "PMAY 2.0 | BLC अर्ज, मान्यता व प्रगती स्थिती"),
        "DPR-wise Progress": t("PMAY 2.0 | DPR-wise Progress Statement", "PMAY 2.0 | DPR निहाय प्रगती अहवाल"),
        "Geo-tagging Progress": t("PMAY 2.0 | Geo-tagging & Construction Stage Report", "PMAY 2.0 | जिओ-टॅगिंग व बांधकाम टप्पा अहवाल"),
        "Payment & Fund Status": t("PMAY 2.0 | Installment & Fund Status", "PMAY 2.0 | हप्ता व निधी स्थिती अहवाल"),
        "Fund Requirement & Expenditure": t("PMAY 2.0 | DPR Fund Requirement & Expenditure", "PMAY 2.0 | DPR निधी आवश्यकता व खर्च"),
    }
    title = title_map.get(report_kind, title_map["Executive Dashboard"])
    india_tz = timezone(timedelta(hours=5, minutes=30), "IST")
    generated = datetime.now(india_tz).strftime("%d-%m-%Y %I:%M %p %Z")
    dpr_label = t("All DPRs", "सर्व DPR") if selected_dpr == "All" else html.escape(selected_dpr)
    nmrda_logo_url = _local_logo_data_url(root / "assets" / "nmrda_logo.webp")
    pmay_logo_url = _local_logo_data_url(root / "assets" / "pmay_logo.webp")
    logo_cluster = "".join([
        f'<div class="logo-panel nmrda-panel"><img src="{nmrda_logo_url}" alt="NMRDA Nagpur logo"></div>' if nmrda_logo_url else '',
        '<div class="logo-divider" aria-hidden="true"></div>',
        f'<div class="logo-panel pmay-panel"><img src="{pmay_logo_url}" alt="PMAY 2.0 logo"></div>' if pmay_logo_url else '',
    ])
    toolbar_html = f'''<div class="toolbar"><div><b>PMAY 2.0 | NMRDA NAGPUR</b><div style="font-size:11px;opacity:.9">{t("Officer-ready report preview","अधिकारी सादरीकरणासाठी अहवाल पूर्वदृश्य")}</div><div class="toolbar-note">A4 Landscape • Single-page summary • {t("In Print settings: turn OFF Headers and footers","प्रिंट सेटिंगमध्ये Headers and footers बंद करा")}</div></div><button onclick="window.print()">{t("Print / Save as PDF","प्रिंट / PDF म्हणून जतन करा")}</button></div>''' if show_toolbar else ""

    metric_specs = [
        (t("Total Unique Applications", "एकूण स्वतंत्र अर्ज"), _count(total), "blue"),
        (t("Received", "प्राप्त अर्ज"), _count(received), "teal"),
        (t("Verified", "पडताळणी पूर्ण"), _count(verified), "green"),
        (t("Pending", "प्रलंबित"), _count(pending), "orange"),
    ]
    # Rejected and Withdrawn are shown only on the main Executive Dashboard
    # and in its print/PDF version. Other officer reports remain operational-only.
    metric_grid_class = "metrics four"
    if report_kind == "Executive Dashboard":
        metric_specs.extend([
            (t("Rejected", "नामंजूर"), _count(rejected), "red"),
            (t("Withdrawn", "मागे घेतलेले"), _count(withdrawn), "slate"),
        ])
        metric_grid_class = "metrics six"
    cards = "".join(f'<div class="metric {color}"><div class="metric-label">{html.escape(label)}</div><div class="metric-value">{value}</div></div>' for label, value, color in metric_specs)

    status_rows = []
    for label, count, color in [
        (t("Received applications", "प्राप्त अर्ज"), received, "#1f4e85"),
        (t("Verified applications", "पडताळणी पूर्ण अर्ज"), verified, "#0f8177"),
        (t("Pending applications", "प्रलंबित अर्ज"), pending, "#d16a12"),
        # These two statuses are shown only in the Executive Dashboard because
        # other report kinds have operational-only application populations.
        *([
            (t("Rejected applications", "नामंजूर अर्ज"), rejected, "#bd2931"),
            (t("Withdrawn applications", "मागे घेतलेले अर्ज"), withdrawn, "#687789"),
        ] if report_kind == "Executive Dashboard" else []),
    ]:
        pct = count / total * 100 if total else 0
        status_rows.append(f'<div class="progress-row"><div class="progress-head"><span>{html.escape(label)}</span><b>{_count(count)}</b><small>{pct:.1f}%</small></div>{_svg_bar(pct / 100.0, color, label)}</div>')

    if dpr_df.empty:
        dpr_html = f'<p class="muted">{t("No DPR beneficiary data is available.","DPR लाभार्थी माहिती उपलब्ध नाही.")}</p>'
    else:
        dpr_rows = []
        for _, row in dpr_df.iterrows():
            dpr_rows.append("<tr>" + "".join([
                f'<td>DPR {html.escape(str(row["dpr"]))}</td>',
                f'<td class="num">{_count(row["beneficiaries"])}</td>',
                f'<td class="num">{_count(row["verified"])}</td>',
                f'<td class="num">{_count(row["pending"])}</td>',
            ]) + "</tr>")
        dpr_html = f'<table><thead><tr><th>DPR</th><th>{t("Beneficiaries","लाभार्थी")}</th><th>{t("Verified","पडताळलेले")}</th><th>{t("Pending","प्रलंबित")}</th></tr></thead><tbody>{"".join(dpr_rows)}</tbody></table>'

    if report_kind in {"Executive Dashboard", "Geo-tagging Progress"}:
        if geo.empty:
            stage_html = f'<p class="muted">{t("No Geo-tagging report has been imported yet.","जिओ-टॅगिंग अहवाल अद्याप आयात केलेला नाही.")}</p>'
        else:
            stages = geo.groupby("construction_stage", dropna=False)["application_no"].nunique().reset_index(name="applications")
            stage_order = {"Grounding/Excavation": 0, "Grounding": 0, "Foundation": 1, "Lintel": 2, "Roof": 3}
            stages["_stage_order"] = stages["construction_stage"].map(stage_order).fillna(99)
            stages = stages.sort_values(["_stage_order", "construction_stage"])
            total_geo_apps = max(int(geo["application_no"].nunique()), 1)
            geo_per_app = geo.groupby("application_no")["construction_stage"].nunique()
            multi_stage_geo_apps = int((geo_per_app > 1).sum())
            all_four_stage_geo_apps = int((geo_per_app >= 4).sum())
            stage_colors = ["#1f4e85", "#0f8177", "#c35d0a", "#137447", "#8b5cf6", "#bd2931"]
            stage_html = '<div class="geo-stage-grid">' + "".join(
                f'<div class="progress-row stage-card"><div class="progress-head"><span>{html.escape(str(row["construction_stage"] or t("Not specified","नमूद नाही")))}</span><b>{_count(row["applications"])}</b><small>{int(row["applications"])/total_geo_apps*100:.1f}%</small></div>{_svg_bar(int(row["applications"])/total_geo_apps, stage_colors[i % len(stage_colors)], str(row["construction_stage"] or "Geo-tag stage"))}</div>'
                for i, (_, row) in enumerate(stages.iterrows())
            ) + f'</div><p class="muted">{_count(multi_stage_geo_apps)} {t("applications have records in multiple stages","अर्जांची एकापेक्षा अधिक टप्प्यांत नोंद आहे")} · {_count(all_four_stage_geo_apps)} {t("have all four stages","अर्जांच्या चारही टप्प्यांच्या नोंदी आहेत")}. {t("These are progress records, not duplicate Application + Stage entries.","ही प्रगतीची नोंद आहे; Duplicate अर्ज + टप्पा नोंदी नाहीत.")}</p>' 
    else:
        stage_html = ""

    if report_kind in {"Executive Dashboard", "Payment & Fund Status", "Fund Requirement & Expenditure"}:
        if payments.empty and cpsms.empty and payment_sheet.empty:
            payment_html = f'<div class="notice">{t("Payment Excel has not been imported. Financial values are intentionally not shown as zero.","पेमेंट Excel अद्याप आयात केलेली नाही. त्यामुळे आर्थिक आकडे शून्य म्हणून दाखवलेले नाहीत.")}</div>'
        else:
            if report_kind == "Executive Dashboard":
                finance_cards = f'''<div class="finance-grid compact-finance">
                  <div class="finance"><small>{t("Estimated DPR fund requirement","अंदाजित DPR निधी आवश्यकता")}</small><b>{_cr(requirement_amount)}</b></div>
                  <div class="finance"><small>{t("Government fund received","शासन निधी प्राप्त")}</small><b>{_cr(received_amount) if not received_tx.empty else t("Not uploaded","अपलोड नाही")}</b></div>
                  <div class="finance"><small>{t("Process-completed payment list","प्रक्रिया पूर्ण पेमेंट यादी")}</small><b>{_cr(cpsms_completed_amount)}</b></div>
                  <div class="finance"><small>{t("Indicative unspent balance","सूचक उपलब्ध शिल्लक")}</small><b>{balance_text}</b></div>
                  <div class="finance"><small>{t("Rejected / Returned","नामंजूर / परत")}</small><b>{_count(len(rejected_cpsms)+len(returned_cpsms))} • {_cr(cpsms_rejected_amount+cpsms_returned_amount)}</b></div>
                  <div class="finance"><small>{t("No status - not classified","स्थिती नाही - वर्गीकृत नाही")}</small><b>{_count(len(blank_cpsms))} • {_cr(cpsms_blank_amount)}</b></div>
                </div>'''
            else:
                finance_cards = f'''<div class="finance-grid">
                  <div class="finance"><small>{t("Process-completed list beneficiaries","प्रक्रिया पूर्ण यादीतील लाभार्थी")}</small><b>{_count(len(completed_cpsms))}</b><small>{_cr(cpsms_completed_amount)}</small></div>
                  <div class="finance"><small>{t("Rejected / Returned","नामंजूर / परत")}</small><b>{_count(len(rejected_cpsms)+len(returned_cpsms))}</b><small>{_cr(cpsms_rejected_amount+cpsms_returned_amount)}</small></div>
                  <div class="finance"><small>{t("Pending with explicit status","स्पष्ट स्थितीसह प्रलंबित")}</small><b>{_count(len(pending_cpsms))}</b><small>{_cr(cpsms_pending_amount)}</small></div>
                  <div class="finance"><small>{t("No status in all-payment file","All Payment फाइलमध्ये स्थिती नाही")}</small><b>{_count(len(blank_cpsms))}</b><small>{_cr(cpsms_blank_amount)}</small></div>
                  <div class="finance"><small>{t("Government fund received (including manual cumulative opening entry)","मॅन्युअल एकत्रित प्रारंभिक नोंदीसह शासन निधी प्राप्त")}</small><b>{_cr(received_amount) if not received_tx.empty else t("Not uploaded","अपलोड नाही")}</b></div>
                </div>'''
            payment_html = f'''{finance_cards}
            <table><thead><tr><th>{t("Category","प्रवर्ग")}</th><th>{t("Completed","प्रक्रिया पूर्ण")}</th><th>{t("Rejected","नामंजूर")}</th><th>{t("Returned","परत")}</th><th>{t("Pending","प्रलंबित")}</th><th>{t("No Status","स्थिती नाही")}</th><th>{t("Completed Amount","प्रक्रिया पूर्ण रक्कम")}</th></tr></thead><tbody>{''.join(f'<tr><td>{html.escape(cat)}</td><td class="num">{_count(done)}</td><td class="num">{_count(rej)}</td><td class="num">{_count(ret)}</td><td class="num">{_count(pend)}</td><td class="num">{_count(blank)}</td><td class="num">₹{done_amount:,.0f}</td></tr>' for cat,done,rej,ret,pend,blank,done_amount in category_summary)}</tbody></table>'''

        if report_kind == "Fund Requirement & Expenditure":
            requirement_html = f'''<section><h2>{t("DPR Fund Requirement & Financial Position","DPR निधी आवश्यकता व आर्थिक स्थिती")}</h2><div class="finance-grid">
              <div class="finance"><small>{t("DPR beneficiary count × planning rate","DPR लाभार्थी संख्या × नियोजन दर")}</small><b>{_cr(requirement_amount)}</b></div>
              <div class="finance"><small>{t("Actual government fund received","प्रत्यक्ष शासन निधी प्राप्त")}</small><b>{_cr(received_amount) if not received_tx.empty else t("Not uploaded","अपलोड नाही")}</b></div>
              <div class="finance"><small>{t("Process-completed payment lists + mapped transfers","प्रक्रिया पूर्ण पेमेंट यादी + मॅप केलेले हस्तांतरण")}</small><b>{_cr(expenditure_amount)}</b></div>
              <div class="finance"><small>{t("Available fund balance","उपलब्ध निधी शिल्लक")}</small><b>{balance_text}</b></div>
            </div>{payment_html}</section>'''
            payment_html = requirement_html
    else:
        payment_html = ""

    issue_note = ""  # Current status is resolved through a single precedence rule.
    # The Executive Dashboard intentionally omits the DPR-wise beneficiary table.
    # DPR-wise detail remains available as a separate Officer PDF report.
    app_status_section = (
        f'<section class="app-status-section"><h2>{t("Application Status","अर्ज स्थिती")}</h2><div class="status-grid">{"".join(status_rows)}</div>{issue_note}</section>'
        if report_kind == "Executive Dashboard" else ""
    )
    dpr_section = f'<section class="dpr-summary"><h2>{t("DPR-wise Beneficiary Progress","DPR निहाय लाभार्थी प्रगती")}</h2>{dpr_html}</section>' if report_kind == "DPR-wise Progress" else ""
    geo_unique_apps = int(geo["application_no"].nunique()) if not geo.empty else 0
    app_geo_count = int(application_geo["application_no"].nunique()) if not application_geo.empty else 0
    app_geo_valid = int((application_geo["coordinate_status"] == "VALID").sum()) if not application_geo.empty else 0
    app_geo_invalid = app_geo_count - app_geo_valid
    geo_section = f'<section><h2>{t("Geo-tagging & Construction Stage","जिओ-टॅगिंग व बांधकाम टप्पा")}</h2><div class="mini-kpis"><span>{t("Application-level geo-tag records","अर्जनिहाय जिओ-टॅग नोंदी")}: <b>{_count(app_geo_count)}</b></span><span>{t("Valid coordinates","वैध निर्देशांक")}: <b>{_count(app_geo_valid)}</b></span><span>{t("Missing / invalid coordinates","गहाळ / अवैध निर्देशांक")}: <b>{_count(app_geo_invalid)}</b></span><span>{t("Geo-tagged applications (construction-stage)","जिओ-टॅग अर्ज (बांधकाम टप्पा)")}: <b>{_count(geo_unique_apps)}</b></span><span>{t("Stage event records","टप्पा नोंदी")}: <b>{_count(len(geo))}</b></span></div>{stage_html}</section>' if report_kind in {"Executive Dashboard", "Geo-tagging Progress"} else ""
    finance_section = f'<section><h2>{t("Financial / Installment Status","आर्थिक / हप्ता स्थिती")}</h2>{payment_html}</section>' if report_kind in {"Executive Dashboard", "Payment & Fund Status"} else (payment_html if report_kind == "Fund Requirement & Expenditure" else "")

    photo_html = ""
    if include_photos:
        photo_cards = []
        for _, img in photo_rows.iterrows():
            fpath = (root / str(img.get("stored_path", ""))).resolve()
            try:
                fpath.relative_to(media_root)
                if not fpath.is_file():
                    continue
                raw = fpath.read_bytes()
            except Exception:
                continue
            mime = str(img.get("mime_type") or mimetypes.guess_type(fpath.name)[0] or "image/jpeg")
            data_url = f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
            caption = html.escape(str(img.get("caption") or img.get("original_filename") or ""))
            photo_cards.append(f'''<div class="photo-card"><img src="{data_url}"/><div><b>{html.escape(str(img.get("application_no")))}</b><br/>{html.escape(str(img.get("construction_stage") or ""))}<br/><small>{caption}</small></div></div>''')
        if photo_cards:
            photo_html = f'<section class="page-break"><h2>{t("Geo-tagging / Inspection Photographs","जिओ-टॅगिंग / तपासणी छायाचित्रे")}</h2><div class="photo-grid">{"".join(photo_cards)}</div></section>'
        else:
            photo_html = f'<section><h2>{t("Photographs","छायाचित्रे")}</h2><p class="muted">{t("No uploaded photos are available for the selected filter.","निवडलेल्या फिल्टरसाठी अपलोड केलेली छायाचित्रे उपलब्ध नाहीत.")}</p></section>'

    if report_kind == "Executive Dashboard":
        dashboard_content = f'<div class="dashboard-sections"><div class="dashboard-column dashboard-left">{app_status_section}{geo_section}</div><div class="dashboard-column dashboard-right">{finance_section}</div></div>'
    else:
        dashboard_content = f'<div class="dashboard-sections">{app_status_section}{geo_section}{finance_section}</div>'

    return f'''<!DOCTYPE html><html lang="{'mr' if marathi else 'en'}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>
<style>
@page {{ size:A4 landscape; margin:6mm; }}
* {{box-sizing:border-box}}
html, body {{margin:0;padding:0;color:#192d42;font-family:"Noto Sans Devanagari","Nirmala UI","Mangal",Arial,sans-serif;background:#eef3f8;-webkit-print-color-adjust:exact;print-color-adjust:exact}}
.toolbar {{position:sticky;top:0;z-index:10;padding:12px 18px;background:#102b46;color:#fff;display:flex;justify-content:space-between;align-items:center;gap:12px}}
.toolbar button {{border:0;border-radius:9px;padding:11px 18px;background:#f59e0b;color:#102b46;font-weight:800;cursor:pointer}}
.toolbar-note {{font-size:10px;color:#e4edf5;margin-top:3px}}
.sheet {{width:100%;max-width:1880px;margin:12px auto;background:#fff;padding:26px 30px 22px;box-shadow:0 12px 38px rgba(16,43,70,.11);border:1px solid #e1e9f0;border-radius:18px}}
.header {{background:linear-gradient(112deg,#102b46 0%,#173e66 68%,#25485f 100%);color:#fff;padding:15px 22px;margin:-26px -30px 18px;border-bottom:5px solid #ef6b25;border-radius:18px 18px 0 0}}
.header h1 {{margin:0 0 7px;font-size:30px;line-height:1.22;color:#fff;font-weight:800}}
.header .sub {{color:#e4edf5;font-size:12px;letter-spacing:.45px;font-weight:600}}
.brand-row {{display:flex;align-items:center;gap:20px;min-height:78px}}
.logo-cluster {{display:flex;align-items:center;gap:12px;flex:0 0 auto}}
.logo-panel {{height:68px;display:flex;align-items:center;justify-content:center;background:#fff;border:1px solid rgba(255,255,255,.7);border-radius:9px;padding:7px 10px;box-shadow:0 3px 10px rgba(0,0,0,.12)}}
.logo-panel img {{display:block;max-width:100%;max-height:100%;object-fit:contain}}
.nmrda-panel {{width:220px}}
.pmay-panel {{width:154px}}
.logo-divider {{height:54px;width:1px;background:rgba(255,255,255,.35)}}
.brand-heading {{min-width:0;border-left:1px solid rgba(255,255,255,.25);padding-left:18px}}
.header .nagpur-line {{font-size:10px;color:#ffc48c;margin-top:5px;letter-spacing:.7px;font-weight:700}}
.meta {{display:flex;gap:16px;justify-content:space-between;align-items:center;color:#5c6f82;font-size:10px;margin:0 0 12px;white-space:nowrap}}
.metrics {{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:8px 0 13px}}
.metrics.six {{grid-template-columns:repeat(6,minmax(0,1fr))}}
.metric {{border:1px solid #dce5ed;border-left:7px solid #1f4e85;border-radius:14px;padding:9px 12px;min-height:72px;box-shadow:0 5px 16px rgba(20,43,66,.075)}}
.metric.teal {{border-left-color:#0f8177}} .metric.green {{border-left-color:#137447}} .metric.orange {{border-left-color:#c35d0a}} .metric.red {{border-left-color:#bd2931}} .metric.slate {{border-left-color:#687789}}
.metric-label {{font-size:12px;color:#526477;font-weight:700;line-height:1.3}}
.metric-value {{font-size:26px;line-height:1.15;font-weight:800;color:#173b5b;margin-top:6px}}
.dashboard-sections {{display:grid;grid-template-columns:minmax(0,1.03fr) minmax(0,.97fr);gap:22px;align-items:start}}
.dashboard-column {{display:flex;flex-direction:column;gap:14px;min-width:0}}
.dashboard-column section {{min-width:0}}
.status-grid {{display:flex;flex-direction:column;gap:3px}}
.status-grid .progress-row {{display:grid;grid-template-columns:minmax(122px,.95fr) minmax(140px,1.9fr) 74px 54px;align-items:center;gap:12px;background:transparent;border:0;border-bottom:1px solid #e8eef4;border-radius:0;padding:6px 3px;margin:0;min-height:36px}}
.status-grid .progress-head {{display:contents}}
.status-grid .progress-head span {{grid-column:1;grid-row:1;font-size:12px}}
.status-grid .progress-head b {{grid-column:3;grid-row:1;font-size:12px}}
.status-grid .progress-head small {{grid-column:4;grid-row:1;font-size:11px}}
.status-grid .bar-svg {{grid-column:2;grid-row:1;height:11px}}
.geo-stage-grid {{display:flex;flex-direction:column;gap:4px}}
.stage-card {{display:grid;grid-template-columns:minmax(122px,.95fr) minmax(140px,1.9fr) 74px 54px;align-items:center;gap:12px;background:transparent;border:0;border-bottom:1px solid #e8eef4;border-radius:0;padding:8px 3px;margin:0;min-height:38px}}
.stage-card .progress-head {{display:contents}}
.stage-card .progress-head span {{grid-column:1;grid-row:1;font-size:12px}}
.stage-card .progress-head b {{grid-column:3;grid-row:1;font-size:12px}}
.stage-card .progress-head small {{grid-column:4;grid-row:1;font-size:11px}}
.stage-card .bar-svg {{grid-column:2;grid-row:1;height:11px}}
.stage-card .progress-head {{grid-template-columns:minmax(0,1fr) 48px 44px}}
section {{margin:0 0 4px;break-inside:avoid}}
h2 {{font-size:17px;line-height:1.25;padding:10px 14px;color:#fff;background:linear-gradient(90deg,#1c4b78,#285e86);border-left:5px solid #ef6b25;border-radius:7px;margin:0 0 10px;box-shadow:0 3px 8px rgba(16,43,70,.09)}}
.progress-row {{margin:9px 0 11px;break-inside:avoid}}
.dashboard-left .stage-card {{margin:0 !important;padding:6px 3px !important;min-height:36px}}
.progress-head {{display:grid;grid-template-columns:minmax(0,1fr) 70px 54px;gap:9px;font-size:12px;line-height:1.25;margin:0 0 5px;align-items:center}}
.progress-head b,.progress-head small {{text-align:right}}
.bar-svg {{display:block;width:100%;height:12px;overflow:visible}}
table {{border-collapse:collapse;width:100%;font-size:10px;line-height:1.3}}
th {{background:#173b5b;color:#fff;text-align:left;padding:7px 7px}}
td {{padding:6px 7px;border-bottom:1px solid #e3eaf0}}
tr:nth-child(even) td {{background:#f7f9fb}}
.num {{text-align:right;font-weight:700}}
.notice {{background:#fff8e8;border-left:4px solid #ef6b25;padding:7px 10px;border-radius:7px;font-size:9px;line-height:1.35;margin-top:7px}}
.muted {{color:#63758a;font-size:9px}}
.finance-grid {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:11px}}
.compact-finance {{grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}}
.dpr-compact {{margin-top:8px}}
.dpr-progress-wrap {{display:flex;align-items:center;gap:6px;min-width:90px}}
.dpr-progress-wrap .bar-svg {{width:100%;height:6px;flex:1}}
.dpr-progress-wrap small {{font-size:7px;white-space:nowrap;color:#53677b}}

.finance {{padding:13px 14px;border:1px solid #dce5ed;border-left:7px solid #1f4e85;border-radius:12px;min-height:76px;break-inside:avoid;box-shadow:0 3px 10px rgba(16,43,70,.045)}}
.finance:nth-child(2n) {{border-left-color:#0f8177}}
.finance small {{display:block;color:#5c6f82;font-size:11px;line-height:1.35}}
.finance b {{display:block;color:#173b5b;font-size:23px;line-height:1.18;margin-top:6px}}
.mini-kpis {{display:flex;gap:22px;font-size:9px;margin:4px 0 7px}}
.photo-grid {{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}}
.photo-card {{display:flex;gap:8px;border:1px solid #e1e7ed;padding:6px;border-radius:8px;align-items:center;break-inside:avoid;font-size:9px}}
.photo-card img {{width:115px;height:82px;object-fit:cover;border-radius:5px}}
.photo-card small {{color:#66788a}}
.footer {{border-top:1px solid #dce5ed;padding-top:5px;margin-top:5px;display:flex;justify-content:flex-end;gap:10px;color:#718096;font-size:7.5px;line-height:1.2;break-inside:avoid}}
.page-break {{break-before:page;page-break-before:always}}
@media print {{
  html,body {{width:100%;background:#fff!important}}
  .toolbar {{display:none!important}}
  .sheet {{width:100%;max-width:none;margin:0;padding:0;box-shadow:none;background:#fff}}
  .header {{margin:0 0 3mm;padding:2.6mm 3.5mm 2.2mm;border-bottom-width:1.2mm;border-radius:0}}
  .brand-row {{min-height:17mm;gap:4mm}}
  .logo-cluster {{gap:2mm}}
  .logo-panel {{height:15mm;padding:1mm 1.6mm;border-radius:1.5mm;box-shadow:none}}
  .nmrda-panel {{width:43mm}}
  .pmay-panel {{width:30mm}}
  .logo-divider {{height:11mm}}
  .brand-heading {{padding-left:3mm}}
  .header h1 {{font-size:15pt;margin-bottom:1mm}}
  .header .sub {{font-size:6.5pt}}
  .header .nagpur-line {{font-size:6pt;margin-top:.7mm}}
  .meta {{font-size:7pt;margin-bottom:2.5mm;gap:3mm}}
  .metrics {{gap:1.5mm;margin:1.5mm 0 2.5mm}}
  .metrics.six {{grid-template-columns:repeat(6,minmax(0,1fr))}}
  .metric {{min-height:12mm;padding:1.2mm 1.5mm;border-radius:2mm;box-shadow:none}}
  .metric-label {{font-size:6.4pt}}
  .metric-value {{font-size:13.5pt;margin-top:.8mm}}
  .dashboard-sections {{grid-template-columns:minmax(0,1.03fr) minmax(0,.97fr);gap:3mm}}
  .dashboard-column {{gap:2.5mm}}
  .status-grid {{display:flex;flex-direction:column;gap:.6mm}}
  .status-grid .progress-row,.stage-card {{grid-template-columns:minmax(28mm,.95fr) minmax(35mm,1.9fr) 14mm 11mm;gap:1.5mm;padding:1.45mm .8mm;border:0;border-bottom:.2mm solid #e8eef4;border-radius:0;min-height:8mm}}
  .status-grid .progress-head,.stage-card .progress-head {{display:contents}}
  .status-grid .progress-head span,.stage-card .progress-head span {{font-size:7pt;grid-column:1;grid-row:1}}
  .status-grid .progress-head b,.stage-card .progress-head b {{font-size:7pt;grid-column:3;grid-row:1}}
  .status-grid .progress-head small,.stage-card .progress-head small {{font-size:6.5pt;grid-column:4;grid-row:1}}
  .status-grid .bar-svg,.stage-card .bar-svg {{grid-column:2;grid-row:1;height:2.5mm}}
  .geo-stage-grid {{display:flex;flex-direction:column;gap:.6mm}}
  .stage-card .progress-head {{display:contents}}
  section {{margin:1.5mm 0 2mm}}
  h2 {{font-size:9pt;padding:1.5mm 2.5mm;margin-bottom:1.5mm;border-radius:1.2mm}}
  .progress-row {{margin:1.2mm 0 1.5mm}}
  .progress-head {{font-size:7pt;grid-template-columns:minmax(0,1fr) 14mm 11mm;gap:1.5mm;margin-bottom:.7mm}}
  .bar-svg {{height:2.4mm}}
  table {{font-size:6.8pt}}
  th {{padding:1mm 1.5mm}}
  td {{padding:.8mm 1.5mm}}
  .notice {{font-size:6.4pt;padding:1.4mm 1.8mm;margin-top:1.5mm;line-height:1.22}}
  .finance-grid {{gap:1.6mm}}
  .compact-finance {{grid-template-columns:repeat(3,minmax(0,1fr));gap:1.5mm}}
  .finance {{padding:1.8mm 2mm;min-height:12mm;border-radius:1.5mm}}
  .finance small {{font-size:6.5pt}}
  .finance b {{font-size:11pt;margin-top:1mm;white-space:nowrap}}
  .mini-kpis {{font-size:7pt;gap:5mm;margin:1mm 0 1.5mm}}
  .footer {{font-size:6pt;padding-top:1mm;margin-top:1mm}}
  .page-break {{break-before:page;page-break-before:always}}
}}
@media screen and (max-width:1100px) {{.dashboard-sections {{grid-template-columns:1fr;gap:16px}} .dashboard-column {{gap:14px}}}}
@media screen and (max-width:950px) {{.sheet {{padding:16px;margin:8px auto;border-radius:10px}} .header {{margin:-16px -16px 14px;border-radius:10px 10px 0 0}} .brand-row {{flex-wrap:wrap;gap:10px}} .logo-panel {{height:58px}} .nmrda-panel {{width:168px}} .pmay-panel {{width:116px}} .brand-heading {{flex-basis:100%;border-left:0;padding-left:0}} .header h1 {{font-size:21px}} .metrics {{grid-template-columns:repeat(2,1fr)}} .status-grid {{display:flex}} .status-grid .progress-row,.stage-card {{grid-template-columns:minmax(98px,.85fr) minmax(70px,1.2fr) 58px 44px;gap:6px;padding:8px 2px}} .geo-stage-grid {{display:flex}} .finance-grid {{grid-template-columns:repeat(2,1fr)}}}}
</style></head><body>
{toolbar_html}
<main class="sheet"><div class="header"><div class="brand-row"><div class="logo-cluster">{logo_cluster}</div><div class="brand-heading"><h1>{html.escape(title)}</h1><div class="sub">NAGPUR METROPOLITAN REGION DEVELOPMENT AUTHORITY • NMRDA NAGPUR</div><div class="nagpur-line">NAGPUR • MAHARASHTRA &nbsp; | &nbsp; PMAY 2.0 • BLC</div></div></div></div>
<div class="meta"><span>{t("Reporting Scope","अहवाल व्याप्ती")}: {dpr_label}</span><span>{t("Generated on","निर्मिती दिनांक")}: {generated}</span><span>{t("Source","स्रोत")}: PMAY portal Excel imports</span></div>
<div class="{metric_grid_class}">{cards}</div>{dashboard_content}{dpr_section}
{photo_html}<div class="footer"><span>NMRDA • NAGPUR</span></div></main></body></html>'''
