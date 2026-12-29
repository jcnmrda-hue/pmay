from __future__ import annotations

import hashlib
import hmac
import html as html_lib
import io
import json
import os
import re
import sqlite3
import time
import uuid
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="PMAY 2.0 | NMRDA Nagpur", page_icon="🏠", layout="wide", initial_sidebar_state="expanded")

from report_builder import build_report_html
from pmay_engine import connect, get_current_status, import_file, import_files, import_dataframe, init_db, preflight_uploads, resolve_preflight_files
from master_engine import mask_aadhaar, mask_mobile, reveal_aadhaar
from status_rules import status_case_sql
from taluka_analytics import build_taluka_dashboard
from gps_daily_taluka_update import render_gps_daily_update_page
from dpr_location_baseline import (
    render_dpr_baseline_section, ensure_dpr_location_baseline_once,
    sync_dpr_gram_panchayat_reference,
)
from taluka_village_beneficiary_register import (
    render_taluka_village_beneficiary_upload,
    render_taluka_village_beneficiary_reports,
)
from workflow_status import build_application_workflow, workflow_display_frame
from noc_tracking import (
    init_noc_tracking, get_noc_records, update_noc_records, import_noc_status_dataframe,
    build_noc_summary, make_noc_template,
)
from payment_installment_workflow import (
    init_installment_workflow, sync_completed_payment_sheet_to_noc,
    get_installment_records, build_installment_summary, verify_installment,
    bulk_verify_installments, get_assistance_cap, release_payment_file_reservation,
    record_installment_payment, build_geotag_taluka_summary,
)
from operational_drilldown import build_taluka_operational_data, append_operational_total_row, STAGES as OPERATIONAL_STAGES
from operational_report_pdf import build_taluka_operational_pdf
from payment_generation_export import build_payment_generation_workbook

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "pmay_integrated.db"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

@st.cache_resource(show_spinner=False)
def _initialize_application_once(db_path: str, root_path: str) -> dict:
    """Run migrations, one-time source syncs and master setup once per app process.

    Streamlit reruns this file after every widget interaction. Keeping the
    expensive startup path in a resource cache prevents full DB scans/master
    rebuilds on every click while preserving normal one-time startup checks.
    """
    db = Path(db_path)
    root = Path(root_path)
    init_db(db)
    try:
        baseline = ensure_dpr_location_baseline_once(
            db, root / "data" / "reference" / "dpr_taluka_village_reference.csv"
        )
        if not baseline.get("already_imported"):
            print(
                "DPR LOCATION BASELINE: "
                f"updated={baseline.get('updated_rows', 0)}, "
                f"unchanged={baseline.get('unchanged_rows', 0)}, "
                f"conflicts={baseline.get('conflict_rows', 0)}, "
                f"skipped={baseline.get('skipped_rows', 0)}, "
                f"backup={baseline.get('backup_path', '')}", flush=True,
            )
    except Exception as exc:
        baseline = {"error": f"{type(exc).__name__}: {exc}"}
        print(f"DPR LOCATION BASELINE WARNING: {baseline['error']}", flush=True)

    init_noc_tracking(db)
    try:
        gp_sync = sync_dpr_gram_panchayat_reference(
            db, root / "data" / "reference" / "dpr_taluka_village_reference.csv"
        )
        if not gp_sync.get("already_imported"):
            print(
                "DPR GRAM PANCHAYAT REFERENCE: "
                f"inserted={gp_sync.get('inserted_rows', 0)}, "
                f"conflicts={gp_sync.get('conflict_rows', 0)}, "
                f"skipped={gp_sync.get('skipped_rows', 0)}", flush=True,
            )
    except Exception as exc:
        gp_sync = {"error": f"{type(exc).__name__}: {exc}"}
        print(f"DPR GRAM PANCHAYAT REFERENCE WARNING: {gp_sync['error']}", flush=True)

    init_installment_workflow(db)
    payment_sync = sync_completed_payment_sheet_to_noc(db)
    return {"taluka_baseline": baseline, "gp_sync": gp_sync, "payment_sync": payment_sync}


_STARTUP_STATE = _initialize_application_once(str(DB_PATH), str(ROOT))
DPR_LOCATION_BASELINE_STARTUP = _STARTUP_STATE["taluka_baseline"]
DPR_GRAM_PANCHAYAT_SYNC = _STARTUP_STATE["gp_sync"]
PAYMENT_SHEET_NOC_SYNC = _STARTUP_STATE["payment_sync"]


def _db_cache_signature() -> tuple:
    """Cheap cache token that changes when the SQLite DB/WAL or sidecar changes."""
    paths = [DB_PATH, Path(str(DB_PATH) + "-wal"), Path(str(DB_PATH) + "-shm"),
             DB_PATH.parent / "taluka_village_beneficiary_register.db"]
    signature = []
    for path in paths:
        try:
            stat = path.stat()
            signature.append((path.name, stat.st_mtime_ns, stat.st_size))
        except FileNotFoundError:
            signature.append((path.name, 0, 0))
    return tuple(signature)


@st.cache_data(ttl=20, show_spinner=False)
def _cached_operational_data(db_path: str, cache_signature: tuple):
    return build_taluka_operational_data(db_path)


@st.cache_data(ttl=20, show_spinner=False)
def _cached_noc_records(db_path: str, cache_signature: tuple):
    return get_noc_records(db_path)


@st.cache_data(ttl=20, show_spinner=False)
def _cached_installment_records(db_path: str, cache_signature: tuple):
    return get_installment_records(db_path)


@st.cache_data(ttl=20, show_spinner=False)
def _cached_application_workflow(db_path: str, cache_signature: tuple):
    return build_application_workflow(db_path)


@st.cache_data(ttl=25, show_spinner=False)
def _cached_operational_pdf(db_path: str, cache_signature: tuple):
    return build_taluka_operational_pdf(db_path)


@st.cache_data(ttl=30, show_spinner=False)
def _cached_executive_dashboard_html(db_path: str, root_path: str, cache_signature: tuple, language: str):
    return build_report_html(db_path, root_path, "Executive Dashboard", language=language, show_toolbar=False)

# NMRDA Nagpur civic theme: navy, saffron and green. Officially supplied NMRDA and PMAY 2.0 logos
# are included as local assets and embedded into the Dashboard / Officer PDF report header.
st.markdown("""
<style>
:root { --navy:#102b46; --navy2:#174a68; --saffron:#f59e0b; --green:#16845b; --ink:#172b42; --muted:#64748b; }
html, body, [class*="css"] { font-family: 'Inter','Nirmala UI','Noto Sans Devanagari','Mangal','Segoe UI',sans-serif; }
.stApp { background: linear-gradient(180deg,#f4f7fb 0%,#f8fafc 58%,#f2f6fa 100%); color:var(--ink); }
.block-container { max-width: 1880px; padding-top: .65rem; padding-bottom: 1.25rem; padding-left: 1rem; padding-right: 1rem; }
[data-testid="stSidebar"] { background: linear-gradient(180deg,#0d243b 0%,#123b59 62%,#102b46 100%); border-right: 1px solid rgba(255,255,255,.10); }
[data-testid="stSidebar"] * { color:#edf5fb !important; }
[data-testid="stSidebar"] [data-testid="stRadio"] label { background:rgba(255,255,255,.055); border:1px solid rgba(255,255,255,.08); padding:.52rem .7rem; border-radius:10px; margin:.17rem 0; transition:.18s ease; }
[data-testid="stSidebar"] [data-testid="stRadio"] label:hover { background:rgba(255,255,255,.13); border-color:rgba(255,255,255,.22); }
[data-testid="stSidebar"] [data-testid="stSelectbox"] div[data-baseweb="select"] > div { background:#193d59; border-color:#416078; }
.sidebar-brand { padding: 1rem .8rem 1.1rem; border-radius:16px; margin:.2rem 0 1rem; background:linear-gradient(135deg,rgba(255,255,255,.13),rgba(255,255,255,.035)); border:1px solid rgba(255,255,255,.13); }
.brand-mark { display:inline-flex; align-items:center; justify-content:center; width:46px; height:46px; border-radius:14px; color:#fff; font-size:24px; background:linear-gradient(135deg,#f59e0b,#e47b12); box-shadow:0 8px 20px rgba(245,158,11,.25); margin-right:10px; vertical-align:middle; }
.brand-name { display:inline-block; vertical-align:middle; font-size:1.04rem; font-weight:800; letter-spacing:.04em; }
.brand-sub { color:#c4d5e3 !important; font-size:.73rem; margin:.5rem 0 0 .1rem; line-height:1.45; }
.nmrda-hero { position:relative; overflow:hidden; padding:1.45rem 1.65rem 1.35rem; border-radius:22px; color:#fff; margin:.2rem 0 1.35rem; background:radial-gradient(circle at 88% 8%,rgba(245,158,11,.28),transparent 24%),radial-gradient(circle at 78% 110%,rgba(22,132,91,.3),transparent 30%),linear-gradient(115deg,#0b2239 0%,#174768 58%,#17664f 100%); box-shadow:0 16px 35px rgba(16,43,70,.17); }
.nmrda-hero:after { content:""; position:absolute; right:-55px; top:-85px; width:260px; height:260px; border:1px solid rgba(255,255,255,.12); border-radius:50%; box-shadow:0 0 0 24px rgba(255,255,255,.025),0 0 0 52px rgba(255,255,255,.02); }
.hero-kicker { font-size:.72rem; font-weight:700; letter-spacing:.15em; text-transform:uppercase; color:#fbd38d; }
.hero-title { color:#fff !important; font-size:clamp(1.45rem,2.4vw,2.15rem); line-height:1.2; font-weight:800; margin:.38rem 0 .4rem; }
.hero-subtitle { color:#d9e8f2 !important; font-size:.94rem; margin:0; line-height:1.55; }
.accent-rule { height:5px; border-radius:99px; margin:-.45rem 0 1.2rem; background:linear-gradient(90deg,#f59e0b 0 32%,#fff 32% 35%,#16845b 35% 67%,#fff 67% 70%,#174a68 70% 100%); opacity:.9; }
[data-testid="stMetric"] { background:linear-gradient(180deg,#fff,#f9fbfe); border:1px solid #e2eaf2; padding:1rem 1.05rem; border-radius:16px; box-shadow:0 5px 16px rgba(22,48,76,.045); }
[data-testid="stMetricLabel"] { color:#51667a; font-weight:600; }
[data-testid="stMetricValue"] { color:#102b46; font-weight:800; }
.stTabs [data-baseweb="tab-list"] { gap:.35rem; background:#eaf0f6; padding:.35rem; border-radius:13px; }
.stTabs [data-baseweb="tab"] { border-radius:9px; padding:.55rem .85rem; }
.stTabs [aria-selected="true"] { background:#fff !important; box-shadow:0 2px 7px rgba(16,43,70,.08); }
.stButton > button, .stDownloadButton > button { border-radius:11px; border:0; background:linear-gradient(110deg,#123957,#17664f); color:#fff; font-weight:700; padding:.58rem 1rem; box-shadow:0 5px 13px rgba(18,57,87,.14); }
.stButton > button:hover, .stDownloadButton > button:hover { color:#fff; border:0; background:linear-gradient(110deg,#174768,#16845b); transform:translateY(-1px); }
.stButton > button[kind="primary"] { background:linear-gradient(110deg,#0f5b52,#16845b); border:1px solid rgba(12,94,68,.35); font-weight:800; box-shadow:0 6px 16px rgba(16,116,78,.20); }
.stButton > button[kind="primary"]:focus-visible { outline:3px solid rgba(245,158,11,.75); outline-offset:2px; }
[data-testid="stFileUploader"] section { border:1.5px dashed #9db3c6; border-radius:15px; background:#f8fbfe; }
[data-testid="stDataFrame"] { border:1px solid #e0e8f0; border-radius:13px; overflow:hidden; }
.stAlert { border-radius:13px; }
h1,h2,h3,h4 { color:#102b46; letter-spacing:-.02em; }
hr { border-color:#e2eaf2; }
.small-note { font-size:.82rem; color:#64748b; }
.citizen-card { padding:1rem 1.1rem; border:1px solid #dce7ef; border-radius:16px; background:linear-gradient(145deg,#fff,#f7fafc); box-shadow:0 7px 20px rgba(16,43,70,.05); }
.status-pill { display:inline-block; padding:.32rem .75rem; border-radius:999px; background:#e5f5ed; color:#116344; font-size:.82rem; font-weight:700; }
/* Citizen Application Status – page-scoped visual system. */
.citizen-page-banner { position:relative; overflow:hidden; padding:1.45rem 1.6rem; margin:.15rem 0 1rem; border-radius:20px; color:#fff; background:radial-gradient(circle at 92% 8%,rgba(245,158,11,.25),transparent 24%),linear-gradient(115deg,#0b2239 0%,#174768 68%,#17664f 100%); box-shadow:0 12px 28px rgba(16,43,70,.13); }
.citizen-page-banner:after { content:'⌕'; position:absolute; right:1.8rem; top:-1.8rem; color:rgba(255,255,255,.075); font-size:9rem; font-weight:800; line-height:1; }
.citizen-eyebrow { color:#fbd38d; font-size:.7rem; font-weight:800; letter-spacing:.16em; text-transform:uppercase; }
.citizen-page-title { color:#fff !important; font-size:clamp(1.45rem,2.3vw,2rem); font-weight:850; line-height:1.2; margin:.35rem 0 .45rem; }
.citizen-page-subtitle { color:#d9e8f2 !important; max-width:780px; font-size:.91rem; line-height:1.55; margin:0; }
.citizen-section-kicker { color:#174768; font-size:.72rem; font-weight:850; letter-spacing:.12em; text-transform:uppercase; margin:.3rem 0 .35rem; }
.citizen-search-helper { color:#64748b; font-size:.84rem; line-height:1.5; margin:0 0 .5rem; }
.citizen-result-shell { border:1px solid #dbe6ef; border-radius:20px; background:linear-gradient(145deg,#fff,#f8fbfe); padding:1.25rem 1.35rem; box-shadow:0 9px 24px rgba(16,43,70,.055); margin:.75rem 0 .95rem; }
.citizen-result-head { display:flex; justify-content:space-between; align-items:flex-start; gap:1rem; flex-wrap:wrap; }
.citizen-result-name { color:#102b46 !important; font-size:1.45rem; line-height:1.25; font-weight:850; margin:.25rem 0 .3rem; }
.citizen-result-meta { color:#64748b; font-size:.84rem; overflow-wrap:anywhere; }
.citizen-current-label { color:#64748b; font-size:.68rem; font-weight:850; letter-spacing:.12em; text-transform:uppercase; margin-bottom:.35rem; }
.citizen-status-badge { display:inline-flex; align-items:center; gap:.4rem; padding:.48rem .85rem; border-radius:999px; font-size:.82rem; font-weight:800; white-space:normal; }
.citizen-status-badge:before { content:''; width:8px; height:8px; border-radius:50%; background:currentColor; flex:0 0 8px; }
.citizen-status-verified { background:#e5f5ed; color:#116344; }
.citizen-status-pending { background:#fff4d9; color:#9a5b00; }
.citizen-status-rejected { background:#fde8e8; color:#a52828; }
.citizen-status-withdrawn { background:#edf1f5; color:#526273; }
.citizen-status-received { background:#e7f1fb; color:#245d91; }
.citizen-status-unknown { background:#eef1f4; color:#526273; }
.citizen-detail-panel { border:1px solid #e0e8f0; border-radius:16px; background:#fff; padding:1rem 1.05rem; height:100%; margin:.25rem 0 .65rem; }
.citizen-detail-panel-title { color:#174768; font-weight:850; font-size:.9rem; margin:0 0 .8rem; display:flex; align-items:center; gap:.45rem; }
.citizen-detail-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:.7rem .85rem; }
.citizen-detail-item { min-width:0; padding:.15rem 0 .45rem; border-bottom:1px solid #edf1f5; }
.citizen-detail-label { color:#77879a; font-size:.69rem; font-weight:750; text-transform:uppercase; letter-spacing:.045em; margin-bottom:.18rem; }
.citizen-detail-value { color:#1b3147; font-size:.85rem; font-weight:650; line-height:1.45; overflow-wrap:anywhere; }
.citizen-status-track { display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:.55rem; margin:.45rem 0 .8rem; }
.citizen-status-step { border:1px solid #e0e8f0; background:#f8fafc; border-radius:12px; padding:.7rem .65rem; min-width:0; }
.citizen-status-step.is-found { border-color:#b9dfcb; background:#f0faf4; }
.citizen-step-top { display:flex; align-items:center; gap:.4rem; margin-bottom:.35rem; }
.citizen-step-dot { width:9px; height:9px; border-radius:50%; background:#aab7c4; flex:0 0 9px; }
.citizen-status-step.is-found .citizen-step-dot { background:#16845b; box-shadow:0 0 0 3px rgba(22,132,91,.12); }
.citizen-step-name { color:#526273; font-size:.72rem; font-weight:800; line-height:1.3; }
.citizen-status-step.is-found .citizen-step-name { color:#116344; }
.citizen-step-state { color:#8290a0; font-size:.68rem; font-weight:650; }
.citizen-status-step.is-found .citizen-step-state { color:#16845b; }
.citizen-subsection { margin:.95rem 0 .25rem; }
.citizen-subsection-title { color:#102b46; font-size:1rem; font-weight:850; margin:0 0 .2rem; }
.citizen-subsection-note { color:#718096; font-size:.8rem; margin:0 0 .55rem; }
.citizen-empty { border:1px dashed #cbd8e4; border-radius:16px; background:#f8fbfe; padding:1.1rem; color:#64748b; text-align:center; }
@media(max-width:850px){ .citizen-status-track{grid-template-columns:repeat(2,minmax(0,1fr));} .citizen-detail-grid{grid-template-columns:1fr;} .citizen-page-banner{padding:1.2rem 1.1rem;} }
@media(max-width:520px){ .citizen-status-track{grid-template-columns:1fr;} .citizen-result-shell{padding:1rem;} }
.footer-note { color:#718096; font-size:.76rem; text-align:center; padding:.6rem 0 .2rem; }
@media(max-width:800px){ .nmrda-hero{padding:1.1rem 1rem;border-radius:16px;} .block-container{padding-left:1rem;padding-right:1rem;} }
</style>
""", unsafe_allow_html=True)

LANG_OPTIONS = {"English": "English", "मराठी": "मराठी"}

def tr(en: str, mr: str) -> str:
    return mr if st.session_state.get("pmay_language", "English") == "मराठी" else en


def _configured_pii_password() -> str:
    """Read the officer-only reveal password from environment or Streamlit secrets."""
    configured = os.environ.get("PMAY_PII_ACCESS_PASSWORD", "").strip()
    if configured:
        return configured
    try:
        return str(st.secrets.get("pmay_pii_access_password", "") or "").strip()
    except Exception:
        return ""


def _pii_access_unlocked() -> bool:
    unlocked_at = float(st.session_state.get("pmay_pii_unlocked_at", 0) or 0)
    if not st.session_state.get("pmay_pii_unlocked"):
        return False
    if time.time() - unlocked_at > 900:
        st.session_state["pmay_pii_unlocked"] = False
        st.session_state.pop("pmay_pii_unlocked_at", None)
        return False
    return True


def _render_pii_access_control(context_key: str) -> bool:
    """Require a configured officer password before showing full Aadhaar/mobile values."""
    with st.expander(tr("Authorized Officer Access – Full Mobile & Aadhaar", "अधिकृत अधिकारी प्रवेश – पूर्ण मोबाईल व Aadhaar"), expanded=False):
        configured = _configured_pii_password()
        if not configured:
            st.warning(tr(
                "Full personal numbers are locked. Set PMAY_PII_ACCESS_PASSWORD in Windows before launching the app, or configure pmay_pii_access_password in .streamlit/secrets.toml. No default password is provided.",
                "पूर्ण वैयक्तिक क्रमांक लॉक आहेत. अॅप सुरू करण्यापूर्वी Windows मध्ये PMAY_PII_ACCESS_PASSWORD सेट करा किंवा .streamlit/secrets.toml मध्ये pmay_pii_access_password सेट करा. कोणताही default password दिलेला नाही."
            ))
        elif _pii_access_unlocked():
            st.success(tr("Officer view unlocked for 15 minutes in this browser session.", "या browser session मध्ये अधिकारी view १५ मिनिटांसाठी सुरू आहे."))
            if st.button(tr("Lock personal details now", "वैयक्तिक माहिती आता लॉक करा"), key=f"pii_lock_{context_key}"):
                st.session_state["pmay_pii_unlocked"] = False
                st.session_state.pop("pmay_pii_unlocked_at", None)
                st.rerun()
        else:
            entered = st.text_input(tr("Officer access password", "अधिकारी प्रवेश पासवर्ड"), type="password", key=f"pii_password_{context_key}")
            if st.button(tr("Unlock full details", "पूर्ण तपशील उघडा"), key=f"pii_unlock_{context_key}"):
                if hmac.compare_digest(entered.encode("utf-8"), configured.encode("utf-8")):
                    st.session_state["pmay_pii_unlocked"] = True
                    st.session_state["pmay_pii_unlocked_at"] = time.time()
                    st.rerun()
                else:
                    st.error(tr("Incorrect officer password.", "अधिकारी पासवर्ड चुकीचा आहे."))
    return _pii_access_unlocked()


def _log_pii_access(action: str, application_no: str = "", note: str = "") -> None:
    """Audit only the access event; never write Aadhaar or mobile values to the log."""
    operator = os.environ.get("PMAY_PII_ACCESS_USER", "OFFICER").strip()[:80] or "OFFICER"
    with connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO pii_access_log(accessed_at,operator_label,action,application_no,note) VALUES(?,?,?,?,?)",
            (datetime.now().astimezone().isoformat(timespec="seconds"), operator, action, application_no, note[:240]),
        )


PAGE_KEYS = ["overview", "taluka", "noc", "import", "geo", "financial", "downloads", "pdf_reports", "citizen"]
PAGE_LABELS = {
    "overview": ("Dashboard", "डॅशबोर्ड"),
    "taluka": ("Taluka-wise Progress", "तालुकानिहाय प्रगती"),
    "noc": ("NOC Tracking", "ना-हरकत प्रमाणपत्र नोंद"),
    "import": ("Automatic Excel Sync", "स्वयंचलित Excel समक्रमण"),
    "geo": ("Geo-tagging", "जिओ-टॅगिंग"),
    "financial": ("Payment & Fund Monitoring", "पेमेंट व निधी आढावा"),
    "downloads": ("Data Downloads", "डेटा डाउनलोड"),
    "pdf_reports": ("Officer PDF Reports", "अधिकारी PDF अहवाल"),
    "citizen": ("Citizen Status Lookup", "नागरिक अर्ज स्थिती शोध"),
}

def _set_main_navigation(page_key: str, state_updates: dict | None = None) -> None:
    """Widget callback: update the navigation key before Streamlit recreates its radio."""
    for state_key, value in (state_updates or {}).items():
        st.session_state[state_key] = value
    st.session_state["main_navigation"] = page_key


_SENSITIVE_READ_TABLES = {
    "applications", "beneficiary_master", "payment_sheet_register",
    "cpsms_payment_records", "noc_tracking", "noc_status_history",
    "beneficiary_bank_details", "pii_access_log",
}
_SENSITIVE_READ_FIELDS = ("aadhaar", "mobile", "account_number", "ifsc_code", "bank_account")


@st.cache_data(ttl=15, max_entries=192, show_spinner=False)
def _cached_safe_read_df(db_path: str, sql: str, params: tuple, cache_signature: tuple) -> pd.DataFrame:
    """Cache non-PII read-only queries for short periods; DB signature invalidates writes."""
    with connect(db_path) as conn:
        return pd.read_sql_query(sql, conn, params=params)


def read_df(sql: str, params: tuple = ()) -> pd.DataFrame:
    """Read a DataFrame, caching safe queries but never caching identity/PII tables."""
    query = str(sql)
    upper = query.upper()
    touches_sensitive_table = any(
        re.search(rf"\b(?:FROM|JOIN)\s+[\"`]?{re.escape(table)}[\"`]?\b", query, re.IGNORECASE)
        for table in _SENSITIVE_READ_TABLES
    )
    touches_sensitive_field = any(field in upper for field in _SENSITIVE_READ_FIELDS)
    if touches_sensitive_table or touches_sensitive_field or re.search(r"\bSELECT\s+\*", query, re.IGNORECASE):
        with connect(DB_PATH) as conn:
            return pd.read_sql_query(query, conn, params=params)
    try:
        safe_params = tuple(params)
    except TypeError:
        with connect(DB_PATH) as conn:
            return pd.read_sql_query(query, conn, params=params)
    return _cached_safe_read_df(str(DB_PATH), query, safe_params, _db_cache_signature())


def fetch_one(sql: str, params: tuple = ()):
    with connect(DB_PATH) as conn:
        return conn.execute(sql, params).fetchone()


def scalar(sql: str, params: tuple = ()) -> int:
    row = fetch_one(sql, params)
    return int(row[0] or 0) if row else 0


def all_application_data() -> pd.DataFrame:
    """Per-session cache for the full application register, including protected fields."""
    signature = _db_cache_signature()
    cached = st.session_state.get("_pmay_application_register_cache")
    if cached and cached.get("signature") == signature:
        return cached["data"].copy()
    df = read_df("SELECT * FROM applications ORDER BY application_no")
    if df.empty:
        df["current_status"] = pd.Series(dtype=str)
    else:
        df["current_status"] = df.apply(lambda r: get_current_status(r.to_dict()), axis=1)
    st.session_state["_pmay_application_register_cache"] = {"signature": signature, "data": df.copy()}
    return df


def status_label(row: pd.Series) -> str:
    return get_current_status(row.to_dict())


@st.cache_data(ttl=45, show_spinner=False)
def _cached_taluka_dashboard(db_path: str, db_mtime_ns: int, db_size: int,
                            wal_mtime_ns: int, wal_size: int):
    # Include the SQLite WAL signature so imports invalidate the cache before a checkpoint.
    return build_taluka_dashboard(db_path)


def _get_taluka_dashboard():
    stat = DB_PATH.stat()
    wal_path = Path(str(DB_PATH) + "-wal")
    try:
        wal_stat = wal_path.stat()
        wal_mtime_ns, wal_size = wal_stat.st_mtime_ns, wal_stat.st_size
    except FileNotFoundError:
        wal_mtime_ns, wal_size = 0, 0
    return _cached_taluka_dashboard(str(DB_PATH), stat.st_mtime_ns, stat.st_size, wal_mtime_ns, wal_size)


def _render_application_workflow_queues(workflow: pd.DataFrame, key_prefix: str = "workflow") -> None:
    """Show status-separated verified follow-up queues without changing source facts."""
    if workflow is None or workflow.empty:
        st.info(tr("No application workflow records are available.", "अर्ज प्रक्रिया नोंदी उपलब्ध नाहीत."))
        return
    verified = workflow[workflow["citizen_status"].eq("Verified")].copy()
    pending_geo = verified[verified["application_geotag_status"].ne("Application Geo-tagged")].copy()
    not_in_dpr = verified[verified["dpr_status"].eq("Not in DPR")].copy()
    geo_not_dpr = not_in_dpr[not_in_dpr["application_geotag_status"].eq("Application Geo-tagged")].copy()
    construction_pending = verified[
        verified["application_geotag_status"].eq("Application Geo-tagged")
        & verified["stage_count"].eq(0)
    ].copy()
    payment_pending = verified[
        verified["stage_count"].gt(0)
        & verified["payment_process_status"].isin([
            "Pending for Payment & Process", "Payment Process Pending / In Process"
        ])
    ].copy()

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric(tr("Verified but Not in DPR", "Verified पण DPR मध्ये नाही"), f"{len(not_in_dpr):,}")
    k2.metric(tr("Pending for Application Geotagging", "अर्ज जिओ-टॅगिंग प्रलंबित"), f"{len(pending_geo):,}")
    k3.metric(tr("Geo-tagged but Not in DPR", "जिओ-टॅग झाले; DPR बाकी"), f"{len(geo_not_dpr):,}")
    k4.metric(tr("Pending Construction Geotag", "बांधकाम जिओ-टॅग बाकी"), f"{len(construction_pending):,}")
    k5.metric(tr("Pending Payment & Process", "पेमेंट व प्रक्रिया प्रलंबित"), f"{len(payment_pending):,}")

    tab_geo, tab_dpr, tab_stage, tab_payment = st.tabs([
        tr("Pending for Geotagging", "जिओ-टॅगिंग प्रलंबित"),
        tr("Not in DPR", "DPR मध्ये समाविष्ट नाही"),
        tr("Pending Construction Stage", "बांधकाम टप्पा जिओ-टॅग बाकी"),
        tr("Pending Payment & Process", "पेमेंट व प्रक्रिया प्रलंबित"),
    ])
    with tab_geo:
        st.caption(tr(
            "Verified applications with no valid application-level geo-tag. Excel matching is by exact Application Number.",
            "वैध अर्ज-स्तरीय जिओ-टॅग नसलेले Verified अर्ज. Excel मधील जोडणी अचूक Application Number वर केली जाते."
        ))
        view = workflow_display_frame(pending_geo)
        st.dataframe(view, use_container_width=True, hide_index=True)
        show_downloads(view, f"PMAY_{key_prefix}_Pending_Geotagging.xlsx")
    with tab_dpr:
        st.caption(tr(
            "Geo-tagging does not automatically make an application part of a DPR. DPR status changes only when the official DPR beneficiary register contains the same Application Number.",
            "जिओ-टॅगिंग झाल्याने अर्ज आपोआप DPR मध्ये समाविष्ट होत नाही. अधिकृत DPR लाभार्थी यादीत तोच Application Number असल्यासच DPR स्थिती बदलेल."
        ))
        view = workflow_display_frame(not_in_dpr)
        st.dataframe(view, use_container_width=True, hide_index=True)
        show_downloads(view, f"PMAY_{key_prefix}_Verified_Not_in_DPR.xlsx")
        if not geo_not_dpr.empty:
            st.info(tr(
                f"{len(geo_not_dpr):,} applications are already geo-tagged but are still not present in an imported DPR beneficiary list.",
                f"{len(geo_not_dpr):,} अर्जांचे जिओ-टॅग झाले आहेत; मात्र ते आयात केलेल्या DPR लाभार्थी यादीत अद्याप नाहीत."
            ))
    with tab_stage:
        view = workflow_display_frame(construction_pending)
        st.dataframe(view, use_container_width=True, hide_index=True)
        show_downloads(view, f"PMAY_{key_prefix}_Pending_Construction_Geotag.xlsx")
    with tab_payment:
        view = workflow_display_frame(payment_pending)
        st.dataframe(view, use_container_width=True, hide_index=True)
        show_downloads(view, f"PMAY_{key_prefix}_Pending_Payment_Process.xlsx")




def _render_noc_application_drilldown(records: pd.DataFrame, filter_spec: dict | None, key_prefix: str) -> None:
    """Open individual NOC applications from a clicked dashboard count."""
    if not filter_spec or records is None or records.empty:
        return
    view = records.copy()
    status = filter_spec.get("status")
    taluka = filter_spec.get("taluka")
    if status in {"Pending", "Received"}:
        view = view[view["noc_status"].eq(status)]
    if taluka and taluka not in {"All Talukas", "All"}:
        view = view[view["taluka"].eq(taluka)]
    village = filter_spec.get("village")
    if village:
        view = view[view["village"].eq(village)]
    if filter_spec.get("record_type"):
        view = view[view["record_type"].eq(filter_spec["record_type"])]
    if filter_spec.get("dpr"):
        wanted = filter_spec["dpr"]
        view = view[view["dpr_list"].astype(str).str.split(", ").apply(lambda items: wanted in items)]

    title_status = status or "All"
    st.markdown(f"#### {tr('Opened application list', 'उघडलेली अर्ज यादी')} — {taluka or 'All Talukas'} / {title_status}")
    st.caption(tr(
        f"Click result: {len(view):,} individual Application Number(s). Select one below to view its details. To change NOC status, use the Mark Individual NOC tab.",
        f"क्लिक केलेला निकाल: {len(view):,} वैयक्तिक अर्ज क्रमांक. तपशील पाहण्यासाठी खाली अर्ज निवडा. NOC स्थिती बदलण्यासाठी Mark Individual NOC टॅब वापरा."
    ))
    display_cols = ["application_no", "applicant_name", "taluka", "village", "gram_panchayat", "dpr_list", "application_status", "noc_status", "received_date", "reference_no"]
    display_cols = [c for c in display_cols if c in view.columns]
    st.dataframe(view[display_cols], use_container_width=True, hide_index=True, height=220)
    if view.empty:
        return
    names = {
        str(row.application_no): f"{row.application_no} — {str(row.applicant_name or '').strip()}"
        for row in view.itertuples(index=False)
    }
    selected_app = st.selectbox(
        tr("Open Application Number", "अर्ज क्रमांक उघडा"),
        options=view["application_no"].astype(str).tolist(),
        format_func=lambda value: names.get(str(value), str(value)),
        key=f"{key_prefix}_open_application",
    )
    selected = view[view["application_no"].astype(str).eq(str(selected_app))].iloc[0]
    st.markdown(f"**{tr('Selected application details', 'निवडलेल्या अर्जाचा तपशील')}**")
    detail_cols = st.columns(4)
    detail_cols[0].metric(tr("PMAY Status", "PMAY स्थिती"), str(selected.get("application_status", "")))
    detail_cols[1].metric(tr("NOC Status", "NOC स्थिती"), str(selected.get("noc_status", "Pending")))
    detail_cols[2].metric(tr("Taluka / Village", "तालुका / गाव"), f"{selected.get('taluka','')} / {selected.get('village','')}")
    detail_cols[3].metric(tr("DPR", "DPR"), str(selected.get("dpr_list", "")))
    st.caption(tr(
        "This report is for viewing and drill-down only. NOC edits are available in one place: Mark Individual NOC.",
        "हा अहवाल फक्त पाहण्यासाठी व अर्ज तपशील उघडण्यासाठी आहे. NOC बदल करण्याची सुविधा फक्त Mark Individual NOC या एकाच ठिकाणी उपलब्ध आहे."
    ))


def _render_installment_payment_workflow() -> None:
    """Interactive Verify -> Payment to Make -> Record Payment workflow."""
    records = _cached_installment_records(str(DB_PATH), _db_cache_signature())
    st.markdown(f"#### {tr('Construction-stage Installment Verification & Payment to Make', 'बांधकाम टप्प्यानुसार हप्ता पडताळणी व Payment to Make')}")
    st.caption(tr(
        "Installment 1: Grounding + Foundation = ₹1,00,000. Installment 2: Lintel = ₹1,00,000. Final installment: Roof = amount as per approved sanction. Roof-completed beneficiaries appear in the red Verify queue until the sanctioned amount is entered. Only Verified PMAY beneficiaries present in a DPR can be added to Payment to Make.",
        "हप्ता १: Grounding + Foundation = ₹१,००,०००. हप्ता २: Lintel = ₹१,००,०००. अंतिम हप्ता: Roof = मंजूर Sanction प्रमाणे रक्कम. Roof पूर्ण लाभार्थींसाठी मंजूर रक्कम भरून पडताळणी होईपर्यंत लाल Verify यादी दिसेल. Verified PMAY स्थिती व DPR मध्ये असलेले लाभार्थीच Payment to Make मध्ये जोडता येतील."
    ))
    if records.empty:
        st.info(tr("No beneficiaries have the required approved construction-stage Geo-tags yet.", "आवश्यक Approved Construction-stage Geo-tag असलेले लाभार्थी अद्याप उपलब्ध नाहीत."))
        return

    summary = build_installment_summary(records)
    st.dataframe(summary, use_container_width=True, hide_index=True)
    st.markdown(f"**{tr('Click a count to open the exact beneficiary list. Red counts require review; green counts are paid.', 'अचूक लाभार्थी यादी उघडण्यासाठी आकड्यावर क्लिक करा. लाल आकडे पडताळणीसाठी; हिरवे आकडे अदा झालेले आहेत.')}**")
    for idx, code in enumerate(["I1", "I2", "IF"]):
        row = summary.iloc[idx] if idx < len(summary) else None
        if row is None:
            continue
        cols = st.columns([1.25, 1, 1, 1, 1, 1, 1, 1])
        cols[0].markdown(f"**{row['Installment']}**")
        if cols[1].button(f"🟠 Mapping: {int(row.get('Mapping / Identity Review', 0)):,}", key=f"installment_mapping_review_count_{code}", use_container_width=True, type="primary"):
            st.session_state["installment_click_filter"] = {"installment_code": code, "queue_status": "Mapping / Identity Review"}
        if cols[2].button(f"🔴 Over ₹2.5L: {int(row.get('Assistance Ceiling Review', 0)):,}", key=f"installment_cap_review_count_{code}", use_container_width=True, type="primary"):
            st.session_state["installment_click_filter"] = {"installment_code": code, "queue_status": "Assistance Ceiling Review"}
        if cols[3].button(f"🔴 Verify: {int(row['Pending Verification']):,}", key=f"installment_verify_count_{code}", use_container_width=True, type="primary"):
            st.session_state["installment_click_filter"] = {"installment_code": code, "queue_status": "Pending Verification"}
        if cols[4].button(f"🟠 To Make: {int(row['Payment to Make']):,}", key=f"installment_pay_count_{code}", use_container_width=True, type="primary"):
            st.session_state["installment_click_filter"] = {"installment_code": code, "queue_status": "Payment to Make"}
        if cols[5].button(f"🟡 File Ready: {int(row.get('Payment File Prepared', 0)):,}", key=f"installment_prepared_count_{code}", use_container_width=True, type="primary"):
            st.session_state["installment_click_filter"] = {"installment_code": code, "queue_status": "Payment File Prepared"}
        if cols[6].button(f"🟢 Paid: {int(row['Paid']):,}", key=f"installment_paid_count_{code}", use_container_width=True, type="primary"):
            st.session_state["installment_click_filter"] = {"installment_code": code, "queue_status": "Payment Completed"}
        cols[7].write(tr("As per sanction" if code == "IF" else f"₹{float(row['Balance Due (₹)']):,.0f}", "मंजूर Sanction प्रमाणे" if code == "IF" else f"₹{float(row['Balance Due (₹)']):,.0f}"))

    bulk_operator = st.text_input(tr("Verifying Officer for bulk action", "एकत्रित पडताळणी अधिकारी"), value=os.environ.get("PMAY_PII_ACCESS_USER", "OFFICER"), key="bulk_verify_operator")
    bulk_share = st.number_input(tr("Centre Share (%) for generated Excel", "तयार Excel साठी केंद्र हिस्सा (%)"), min_value=0.0, max_value=100.0, value=60.0, step=1.0, key="bulk_payment_centre_share")
    st.caption(tr(
        f"One-click action verifies all mapped, Verified DPR beneficiaries in the selected installment's Verify queue, checks the cumulative ₹{get_assistance_cap(DB_PATH):,.0f} ceiling, then prepares the payment workbook.",
        f"एक-क्लिक कृती निवडलेल्या हप्त्यातील मॅप केलेले, Verified DPR लाभार्थी पडताळते, एकूण ₹{get_assistance_cap(DB_PATH):,.0f} मर्यादा तपासते आणि पेमेंट Workbook तयार करते."
    ))
    final_bulk_amount = st.number_input(
        tr("Final approved sanction amount (₹) — use only when the same amount applies to every selected beneficiary",
           "अंतिम मंजूर Sanction रक्कम (₹) — निवडलेल्या सर्व लाभार्थ्यांना समान रक्कम लागू असल्यासच वापरा"),
        min_value=0.0, value=0.0, step=1000.0, key="bulk_final_sanction_amount",
        help=tr("Enter 0 when final sanctioned amounts differ. In that case, enter and verify each beneficiary's own approved amount in the individual Final queue before preparing the Final Excel.",
                "अंतिम मंजूर रक्कम वेगवेगळी असल्यास 0 ठेवा. अशावेळी Final यादीत प्रत्येक लाभार्थ्याची स्वतंत्र मंजूर रक्कम भरून पडताळणी करा आणि त्यानंतर Final Excel तयार करा."),
    )
    st.caption(tr(
        "Final Excel uses saved individual approved amounts. The bulk amount above is optional and is applied only to pending Final-stage records without a saved amount; use it only when all those sanctions are identical.",
        "Final Excel मध्ये जतन केलेल्या वैयक्तिक मंजूर रकमा वापरल्या जातात. वरील bulk रक्कम ऐच्छिक आहे आणि मंजूर रक्कम जतन नसलेल्या Final टप्प्यातील प्रलंबित अर्जांनाच लागू होईल; सर्व मंजुरी समान असल्यासच ती वापरा."
    ))
    bulk_cols = st.columns(3)
    for col, code, label in zip(bulk_cols, ["I1", "I2", "IF"], ["First", "Second", "Final"]):
        if col.button(f"Verify All Eligible + Create {label} Excel", key=f"bulk_verify_create_{code}", use_container_width=True, type="primary"):
            try:
                if code == "IF":
                    bulk_result = bulk_verify_installments(DB_PATH, code, bulk_operator, final_sanction_amount=final_bulk_amount or None)
                else:
                    bulk_result = bulk_verify_installments(DB_PATH, code, bulk_operator)
                template_path = ROOT / "data" / "reference" / "payment_generation_template.xlsx"
                payload, stats = build_payment_generation_workbook(
                    DB_PATH, template_path, code, centre_share_percent=bulk_share, include_aadhaar=False,
                )
                st.session_state["payment_generation_result"] = {
                    "payload": payload, "stats": stats, "installment_code": code,
                    "filename": f"PMAY_{code}_Payment_Generation_{date.today().strftime('%Y%m%d')}.xlsx",
                    "bulk_result": bulk_result,
                }
                st.session_state["payment_bulk_notice"] = bulk_result
                st.session_state["installment_click_filter"] = {"installment_code": code, "queue_status": "Payment File Prepared" if stats.get("reserved_rows") else "Payment to Make"}
                for cached_fn in (_cached_installment_records, _cached_operational_data, _cached_application_workflow):
                    try:
                        cached_fn.clear()
                    except Exception:
                        pass
                st.rerun()
            except Exception as exc:
                st.error(tr(f"Bulk verification / payment file generation failed: {exc}", f"एकत्रित पडताळणी / पेमेंट Excel तयार करण्यात त्रुटी: {exc}"))

    # Generate the official payment file only from verified, mapped beneficiaries
    # already present in the selected installment's Payment to Make queue.
    with st.expander(tr("Generate Payment Processing Excel", "पेमेंट प्रक्रियेसाठी Excel तयार करा"), expanded=bool(st.session_state.get("payment_generation_result"))):
        exp1, exp2 = st.columns([1.3, 1])
        export_code = exp1.selectbox(
            tr("Installment", "हप्ता"),
            options=["I1", "I2", "IF"],
            format_func=lambda value: {"I1": "First Installment", "I2": "Second Installment", "IF": "Final Installment"}[value],
            key="payment_generation_installment_code",
        )
        centre_share = exp2.number_input(
            tr("Centre Share (%)", "केंद्र हिस्सा (%)"), min_value=0.0, max_value=100.0,
            value=60.0, step=1.0, key="payment_generation_centre_share",
        )
        st.caption(tr(
            "The sample template shows a 60% Centre / 40% State split. Confirm the approved split with Accounts before using the generated workbook.",
            "नमुना Template मध्ये ६०% केंद्र / ४०% राज्य हिस्सा आहे. तयार केलेली Excel वापरण्यापूर्वी लेखा शाखेकडून मंजूर हिस्सा तपासा."
        ))
        pii_unlocked = _pii_access_unlocked()
        include_aadhaar = st.checkbox(
            tr("Include Aadhaar Number (authorized session only)", "Aadhaar क्रमांक समाविष्ट करा (फक्त अधिकृत session)"),
            value=False, disabled=not pii_unlocked, key="payment_generation_include_aadhaar",
        )
        if not pii_unlocked:
            st.caption(tr("Aadhaar stays blank. Unlock Authorized Officer Access first if the approved payment process requires it.", "Aadhaar रिकामा राहील. मंजूर पेमेंट प्रक्रियेसाठी आवश्यक असल्यास प्रथम Authorized Officer Access unlock करा."))
        if st.button(tr("Prepare Payment Generation Excel", "Payment Generation Excel तयार करा"), type="primary", key="prepare_payment_generation_excel", use_container_width=True):
            try:
                template_path = ROOT / "data" / "reference" / "payment_generation_template.xlsx"
                payload, stats = build_payment_generation_workbook(
                    DB_PATH, template_path, export_code,
                    centre_share_percent=centre_share, include_aadhaar=bool(include_aadhaar and pii_unlocked),
                )
                st.session_state["payment_generation_result"] = {
                    "payload": payload, "stats": stats, "installment_code": export_code,
                    "filename": f"PMAY_{export_code}_Payment_Generation_{date.today().strftime('%Y%m%d')}.xlsx",
                }
                if include_aadhaar and pii_unlocked:
                    _log_pii_access("PAYMENT_GENERATION_EXPORT_WITH_AADHAAR", note=f"Installment {export_code}; rows {stats.get('exported_rows', 0)}")
                st.success(tr("Payment workbook prepared. Review Preflight Review and Generation Notes before submission.", "पेमेंट Workbook तयार झाले. सबमिट करण्यापूर्वी Preflight Review आणि Generation Notes तपासा."))
            except Exception as exc:
                st.error(tr(f"Payment workbook could not be prepared: {exc}", f"पेमेंट Workbook तयार झाले नाही: {exc}"))
        generation = st.session_state.get("payment_generation_result")
        if generation:
            bulk_result = generation.get("bulk_result") or st.session_state.get("payment_bulk_notice")
            if bulk_result:
                st.info(tr(
                    f"Bulk verification: {bulk_result.get('verified', 0):,} verified; {bulk_result.get('skipped', 0):,} skipped; ceiling review {bulk_result.get('ceiling_review', 0):,}; individual sanction amount missing {bulk_result.get('sanction_amount_missing', 0):,}.",
                    f"एकत्रित पडताळणी: {bulk_result.get('verified', 0):,} पडताळले; {bulk_result.get('skipped', 0):,} वगळले; मर्यादा तपासणी {bulk_result.get('ceiling_review', 0):,}; वैयक्तिक Sanction रक्कम नसलेले {bulk_result.get('sanction_amount_missing', 0):,}."
                ))
            stats = generation["stats"]
            m1, m2, m3, m4 = st.columns(4)
            m1.metric(tr("Payment to Make records", "Payment to Make नोंदी"), f"{stats.get('eligible_payment_to_make', 0):,}")
            m2.metric(tr("Export rows", "Export नोंदी"), f"{stats.get('exported_rows', 0):,}")
            m3.metric(tr("Preflight review", "पूर्वतपासणी आवश्यक"), f"{stats.get('review_rows', 0):,}")
            m4.metric(tr("Missing bank details", "बँक तपशील अपूर्ण"), f"{stats.get('missing_bank_details_rows', 0):,}")
            if stats.get("payment_batch_id"):
                st.caption(tr(f"Payment batch reservation: {stats['payment_batch_id']} · Cumulative ceiling: ₹{stats.get('assistance_ceiling', 250000):,.0f}", f"पेमेंट बॅच आरक्षण: {stats['payment_batch_id']} · एकूण मर्यादा: ₹{stats.get('assistance_ceiling', 250000):,.0f}"))
            if stats.get("review_rows", 0):
                st.warning(tr("Some rows require manual review. Do not submit the file until missing CPSMS identity, approved amount and bank details have been resolved.", "काही नोंदींची हाताने पडताळणी आवश्यक आहे. CPSMS ओळख, मंजूर रक्कम व बँक तपशील पूर्ण होईपर्यंत फाईल सबमिट करू नका."))
            st.download_button(
                tr("Download Payment Generation Excel", "Payment Generation Excel डाउनलोड"),
                data=generation["payload"], file_name=generation["filename"],
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="download_payment_generation_excel", type="primary", use_container_width=True,
            )

    filter_spec = st.session_state.get("installment_click_filter")
    if not filter_spec:
        st.caption(tr("Select a red Verify / Payment to Make count above to open the individual record list. A verified record is added to Payment to Make; this screen does not transfer money.",
                      "वैयक्तिक नोंदी उघडण्यासाठी वरील लाल Verify / Payment to Make आकडा निवडा. Verified नोंद Payment to Make मध्ये जाते; या स्क्रीनवरून प्रत्यक्ष पैसे हस्तांतरित होत नाहीत."))
        return

    selected_code = filter_spec["installment_code"]
    selected_queue = filter_spec["queue_status"]
    view = records[(records["installment_code"].eq(selected_code)) & (records["queue_status"].eq(selected_queue))].copy()
    st.markdown(f"#### {filter_spec['installment_code']} — {selected_queue}")
    st.caption(tr(f"Open records: {len(view):,}", f"उघडलेल्या नोंदी: {len(view):,}"))
    cols = ["application_no", "beneficiary_name", "taluka", "village", "mapping_status", "identity_review_reason", "dpr", "stage_completed", "expected_amount", "paid_amount", "balance_due", "verification_status", "payment_status", "noc_status"]
    st.dataframe(view[[c for c in cols if c in view.columns]], use_container_width=True, hide_index=True, height=320)
    if view.empty:
        st.info(tr("There are no applications in this selected queue.", "निवडलेल्या Queue मध्ये अर्ज नाहीत."))
        return

    names = {str(row.application_no): f"{row.application_no} — {str(row.beneficiary_name or '').strip()}" for row in view.itertuples(index=False)}
    selected_app = st.selectbox(tr("Open Beneficiary Application", "लाभार्थी अर्ज उघडा"), view["application_no"].astype(str).tolist(),
                                format_func=lambda value: names.get(str(value), str(value)), key=f"installment_open_{selected_code}_{selected_queue.replace(' ','_')}")
    selected = view[view["application_no"].astype(str).eq(str(selected_app))].iloc[0]
    d1, d2, d3, d4 = st.columns(4)
    d1.metric(tr("Beneficiary", "लाभार्थी"), str(selected.get("beneficiary_name", "")))
    d2.metric(tr("Taluka / Village", "तालुका / गाव"), f"{selected.get('taluka','')} / {selected.get('village','')}")
    d3.metric(tr("PMAY Status", "PMAY स्थिती"), str(selected.get("citizen_status", "")))
    d4.metric(tr("NOC Status", "NOC स्थिती"), str(selected.get("noc_status", "")))
    d5, d6, d7 = st.columns(3)
    d5.metric(tr("Expected Amount", "अपेक्षित रक्कम"), "As per sanction" if pd.isna(selected.get("expected_amount")) else f"₹{float(selected['expected_amount']):,.0f}")
    d6.metric(tr("Paid Amount", "जमा रक्कम"), f"₹{float(selected.get('paid_amount') or 0):,.0f}")
    due = selected.get("balance_due")
    d7.metric(tr("Balance to Pay", "देय शिल्लक"), "Set sanction amount" if pd.isna(due) else f"₹{float(due):,.0f}")
    operator_default = os.environ.get("PMAY_PII_ACCESS_USER", "OFFICER")

    if selected_queue == "Mapping / Identity Review":
        identity_reason = str(selected.get("identity_review_reason") or "").strip()
        review_message = identity_reason or "Payment action is blocked. Taluka / Village mapping is missing or conflicting. Resolve the authoritative mapping first; this row cannot be verified or paid until the mapping is corrected."
        st.error(tr(review_message, "पेमेंट कृती रोखली आहे. तालुका / गाव मॅपिंग किंवा CPSMS ओळख अपूर्ण / परस्परविरोधी आहे. अधिकृत तपशील दुरुस्त करेपर्यंत पडताळणी किंवा पेमेंट करू नका."))
        st.button(tr("Open Taluka / Village Mapping Panel", "तालुका / गाव मॅपिंग पॅनल उघडा"), key=f"installment_fix_mapping_{selected_code}", on_click=_set_main_navigation, args=("taluka",))
    elif selected_queue == "Assistance Ceiling Review":
        cap = get_assistance_cap(DB_PATH)
        st.error(tr(f"Payment is blocked: cumulative paid + verified assistance would exceed ₹{cap:,.0f} for this beneficiary. Review the approved sanction and assistance history; do not prepare an Excel payment row until corrected.", f"पेमेंट रोखले आहे: या लाभार्थ्याची एकूण अदा + पडताळलेली मदत ₹{cap:,.0f} पेक्षा जास्त होईल. मंजूर Sanction व मदत इतिहास तपासा."))
    elif selected_queue == "Payment File Prepared":
        st.warning(tr("This beneficiary is already reserved in an active payment-generation workbook. Do not create another file for this Application Number and installment.", "हा लाभार्थी आधीच्या सक्रिय पेमेंट Excel मध्ये आरक्षित आहे. याच अर्ज क्रमांक व हप्त्यासाठी दुसरी फाईल तयार करू नका."))
        release_reason = st.text_input(tr("Reason to release prepared-file reservation", "पेमेंट फाईल आरक्षण मुक्त करण्याचे कारण"), key=f"payment_reservation_reason_{selected_code}")
        if st.button(tr("Release Reservation for Correction", "दुरुस्तीसाठी आरक्षण मुक्त करा"), key=f"release_payment_reservation_{selected_code}"):
            if not release_reason.strip():
                st.error(tr("Enter a reason before releasing the reservation.", "आरक्षण मुक्त करण्यापूर्वी कारण लिहा."))
            else:
                released = release_payment_file_reservation(DB_PATH, str(selected_app), selected_code, operator_default, release_reason)
                if released:
                    _cached_installment_records.clear()
                    st.success(tr("Reservation released. The row can be prepared again after checking the corrected details.", "आरक्षण मुक्त केले. दुरुस्त तपशील तपासून नोंद पुन्हा तयार करता येईल."))
                    st.rerun()
                else:
                    st.info(tr("No active reservation was found.", "सक्रिय आरक्षण आढळले नाही."))
    elif selected_queue == "Pending Verification":
        with st.form(f"verify_installment_form_{selected_code}"):
            operator = st.text_input(tr("Verifying Officer", "पडताळणी अधिकारी"), value=operator_default, key=f"verify_operator_{selected_code}")
            if selected_code == "IF" and pd.isna(selected.get("expected_amount")):
                expected_amount = st.number_input(tr("Approved Final Installment Amount (₹)", "मंजूर अंतिम हप्ता रक्कम (₹)"), min_value=0.0, value=0.0, step=1000.0, key="final_installment_amount")
            else:
                expected_amount = float(selected.get("expected_amount") or (100000.0 if selected_code in {"I1", "I2"} else 0.0))
                st.write(tr(f"Amount configured: ₹{expected_amount:,.0f}", f"निश्चित रक्कम: ₹{expected_amount:,.0f}"))
            verify_click = st.form_submit_button(tr("Verify & Add to Payment to Make List", "पडताळणी करून Payment to Make यादीत जोडा"), type="primary")
        if verify_click:
            try:
                verify_installment(DB_PATH, str(selected_app), selected_code, operator, expected_amount)
                st.success(tr("Verified. This application has been added to Payment to Make.", "पडताळणी झाली. हा अर्ज Payment to Make यादीत जोडला आहे."))
                st.session_state["installment_click_filter"] = {"installment_code": selected_code, "queue_status": "Payment to Make"}
                st.rerun()
            except Exception as exc:
                st.error(str(exc))

    elif selected_queue == "Payment to Make":
        with st.form(f"record_installment_payment_form_{selected_code}"):
            balance = float(selected.get("balance_due") or 0)
            pay_amount = st.number_input(tr("Amount to Pay Now (₹)", "आता अदा करावयाची रक्कम (₹)"), min_value=1.0, max_value=max(balance, 1.0), value=max(balance, 1.0), step=1000.0, key=f"installment_payment_amount_{selected_code}")
            pay_date = st.text_input(tr("Payment Date (YYYY-MM-DD)", "पेमेंट दिनांक (YYYY-MM-DD)"), value=date.today().isoformat(), key=f"installment_payment_date_{selected_code}")
            reference = st.text_input(tr("Transaction / UTR Reference", "व्यवहार / UTR क्रमांक"), key=f"installment_payment_ref_{selected_code}")
            operator = st.text_input(tr("Officer / Operator", "अधिकारी / ऑपरेटर"), value=operator_default, key=f"record_payment_operator_{selected_code}")
            remarks = st.text_input(tr("Remarks", "शेरा"), key=f"record_payment_remarks_{selected_code}")
            paid_click = st.form_submit_button(tr("Record Payment Completed", "पेमेंट पूर्ण नोंदवा"), type="primary")
        if paid_click:
            try:
                result = record_installment_payment(DB_PATH, str(selected_app), selected_code, pay_amount, pay_date, reference, operator, remarks)
                st.success(tr(f"Payment recorded. Total paid ₹{result['paid_amount']:,.0f}; balance ₹{result['balance_due']:,.0f}.",
                              f"पेमेंट नोंदवले. एकूण जमा ₹{result['paid_amount']:,.0f}; शिल्लक ₹{result['balance_due']:,.0f}."))
                st.session_state["installment_click_filter"] = {"installment_code": selected_code, "queue_status": "Payment to Make" if result["balance_due"] > 0 else "Payment Completed"}
                st.rerun()
            except Exception as exc:
                st.error(str(exc))

    else:
        st.success(tr("This installment is fully paid according to the recorded payment workflow.", "नोंदवलेल्या Payment Workflow नुसार हा हप्ता पूर्ण अदा झाला आहे."))
        if selected.get("source_file"):
            st.caption(f"Source: {selected.get('source_file')}")



def _render_operational_application_drilldown(data: dict, key_prefix: str) -> None:
    """Render exact Application Number drill-down for a clicked operational count."""
    spec = st.session_state.get("ops_followup_filter")
    if not spec:
        return
    apps = data.get("applications", pd.DataFrame())
    people = apps.copy() if apps is not None else pd.DataFrame()
    installments = data.get("installments", pd.DataFrame())
    kind = spec.get("kind")
    taluka = spec.get("taluka", "All Talukas")
    title = spec.get("title", "Operational follow-up")

    if kind == "verified":
        view = people.copy()
        if not view.empty:
            view = view[view["citizen_status"].eq("Verified")]
            if taluka != "All Talukas":
                view = view[view["taluka"].eq(taluka)]
        display_cols = ["application_no", "applicant_name", "record_type", "taluka", "village", "gram_panchayat", "dpr_list", "citizen_status", "noc_status", "application_geotag_status", "payment_process_status"]
    elif kind == "cpsms_payment":
        view = people.copy()
        if not view.empty:
            if taluka != "All Talukas":
                view = view[view["taluka"].eq(taluka)]
            view = view[view["payment_process_status"].eq(spec.get("payment_status"))]
        display_cols = ["application_no", "applicant_name", "record_type", "taluka", "village", "gram_panchayat", "dpr_list", "citizen_status", "payment_process_status", "payment_success_count", "payment_pending_count", "payment_failed_count"]
    elif kind == "payment":
        view = installments.copy()
        if not view.empty:
            if taluka != "All Talukas":
                view = view[view["taluka"].eq(taluka)]
            view = view[view["installment_code"].eq(spec.get("installment_code"))]
            view = view[view["queue_status"].eq(spec.get("queue_status"))]
            # Attach Gram Panchayat and the common PMAY application fields.
            join_cols = [c for c in ["application_no", "applicant_name", "record_type", "gram_panchayat", "application_geotag_status", "construction_stage_status"] if c in people.columns]
            if join_cols:
                view = view.merge(people[join_cols].drop_duplicates("application_no"), on="application_no", how="left", suffixes=("", "_app"))
        display_cols = ["application_no", "beneficiary_name", "taluka", "village", "gram_panchayat", "dpr", "installment", "stage_completed", "expected_amount", "paid_amount", "balance_due", "verification_status", "payment_status", "queue_status"]
    elif kind in {"geo_pending_overall", "payment_pending_overall", "noc_pending"}:
        view = people.copy()
        if not view.empty:
            if taluka != "All Talukas":
                view = view[view["taluka"].eq(taluka)]
            if kind == "geo_pending_overall":
                view = view[view["geo_tag_pending"]]
                display_cols = ["application_no", "applicant_name", "record_type", "taluka", "village", "gram_panchayat", "dpr_list", "citizen_status", "application_geotag_status", "coordinate_status"]
            elif kind == "payment_pending_overall":
                view = view[view["payment_pending"]]
                display_cols = ["application_no", "applicant_name", "record_type", "taluka", "village", "gram_panchayat", "dpr_list", "citizen_status", "payment_pending_details", "payment_process_status"]
            else:
                view = view[view["noc_pending"]]
                display_cols = ["application_no", "applicant_name", "record_type", "taluka", "village", "gram_panchayat", "dpr_list", "citizen_status", "noc_status", "received_date", "reference_no", "remarks"]
        else:
            display_cols = ["application_no", "applicant_name", "record_type", "taluka", "village", "gram_panchayat", "dpr_list", "citizen_status"]
    else:
        view = people.copy()
        if not view.empty:
            if taluka != "All Talukas":
                view = view[view["taluka"].eq(taluka)]
            if kind == "mapping":
                field_map = {
                    "taluka_mapping_pending": "taluka_mapping_pending",
                    "village_mapping_pending": "village_mapping_pending",
                    "dpr_mapping_pending": "dpr_mapping_pending",
                    "fully_mapped": None,
                }
                flag = field_map.get(spec.get("field"))
                if flag:
                    view = view[view[flag]]
                elif spec.get("field") == "fully_mapped":
                    view = view[(~view["taluka_mapping_pending"]) & (~view["village_mapping_pending"])]
            elif kind == "application_geo":
                flag = {
                    "pending": "application_geo_pending",
                    "review": "coordinate_review_pending",
                    "completed": "application_geo_completed",
                }.get(spec.get("state"))
                if flag:
                    view = view[view[flag]]
            elif kind == "stage":
                stage_col = "stage_" + str(spec.get("stage", "")).lower().replace("/", "_").replace(" ", "_")
                view = view[view["is_beneficiary"]]
                if stage_col in view.columns:
                    view = view[view[stage_col].eq(spec.get("state") == "Completed")]

        display_cols = ["application_no", "applicant_name", "record_type", "taluka", "village", "gram_panchayat", "dpr_list", "citizen_status", "noc_status", "application_geotag_status", "construction_stage_status", "payment_process_status"]

    st.divider()
    heading_cols = st.columns([5, 1])
    heading_cols[0].markdown(f"#### {title} — {taluka}")
    if heading_cols[1].button(tr("Close list", "यादी बंद करा"), key=f"{key_prefix}_close_drill", use_container_width=True):
        st.session_state.pop("ops_followup_filter", None)
        st.rerun()
    st.caption(tr(f"Exact individual records: {len(view):,}. Select an Application Number below to inspect its details.", f"अचूक वैयक्तिक नोंदी: {len(view):,}. तपशील पाहण्यासाठी खाली Application Number निवडा."))
    cols = [c for c in display_cols if c in view.columns]
    if view.empty:
        st.info(tr("No applications match this selection.", "या निवडीसाठी अर्ज आढळले नाहीत."))
        return
    st.dataframe(view[cols], use_container_width=True, hide_index=True, height=260)
    names_col = "beneficiary_name" if kind == "payment" else "applicant_name"
    name_map = {
        str(row["application_no"]): f"{row['application_no']} — {str(row.get(names_col, '') or '').strip()}"
        for _, row in view.iterrows()
    }
    filter_key = re.sub(r"[^a-z0-9]+", "_", f"{key_prefix}_{kind}_{taluka}_{spec.get('field','')}_{spec.get('state','')}_{spec.get('installment_code','')}_{spec.get('queue_status','')}_{spec.get('stage','')}".casefold()).strip("_")
    selected_app = st.selectbox(
        tr("Open Application Number", "अर्ज क्रमांक उघडा"),
        options=view["application_no"].astype(str).tolist(),
        format_func=lambda value: name_map.get(str(value), str(value)),
        key=f"{filter_key}_selected_application",
    )
    selected = view[view["application_no"].astype(str).eq(str(selected_app))].iloc[0]
    detail_cols = st.columns(4)
    detail_cols[0].metric(tr("Application Number", "अर्ज क्रमांक"), str(selected.get("application_no", "")))
    detail_cols[1].metric(tr("PMAY Status", "PMAY स्थिती"), str(selected.get("citizen_status", selected.get("application_status", ""))))
    detail_cols[2].metric(tr("Taluka / Village", "तालुका / गाव"), f"{selected.get('taluka','')} / {selected.get('village','')}")
    detail_cols[3].metric(tr("DPR", "DPR"), str(selected.get("dpr", selected.get("dpr_list", ""))))

    if kind == "cpsms_payment":
        st.caption(tr("CPSMS/payment process status is based on imported source registers. Verify the original transaction record before treating process-completed entries as bank credited.", "CPSMS/पेमेंट प्रक्रिया स्थिती आयात केलेल्या स्रोत नोंदींवर आधारित आहे. Process Completed नोंदी बँकेत जमा झाल्या असे मानण्यापूर्वी मूळ व्यवहार तपासा."))
        st.button(tr("Open Payment & Fund Monitoring", "Payment & Fund Monitoring उघडा"),
                  key=f"{filter_key}_open_cpsms_payment_panel", on_click=_set_main_navigation, args=("financial",))
    elif kind == "payment":
        pay_cols = st.columns(4)
        pay_cols[0].metric(tr("Installment", "हप्ता"), str(selected.get("installment", "")))
        pay_cols[1].metric(tr("Expected", "अपेक्षित"), "As per sanction" if pd.isna(selected.get("expected_amount")) else f"₹{float(selected.get('expected_amount') or 0):,.0f}")
        pay_cols[2].metric(tr("Paid", "जमा"), f"₹{float(selected.get('paid_amount') or 0):,.0f}")
        due = selected.get("balance_due")
        pay_cols[3].metric(tr("Balance Due", "देय शिल्लक"), "Set sanction" if pd.isna(due) else f"₹{float(due or 0):,.0f}")
        st.button(tr("Open Payment & Fund Monitoring for this queue", "या Queue साठी Payment & Fund Monitoring उघडा"),
                  key=f"{filter_key}_open_payment_panel", on_click=_set_main_navigation,
                  args=("financial", {"installment_click_filter": {"installment_code": spec.get("installment_code"), "queue_status": spec.get("queue_status")}}))
    elif kind == "geo_pending_overall":
        st.caption(tr("Geo-tag source records are view-only here. Upload the approved Geo-tag report in the Geo-tagging panel to update the source status.", "येथे Geo-tag नोंदी फक्त पाहण्यासाठी आहेत. स्थिती बदलण्यासाठी मंजूर Geo-tag अहवाल Geo-tagging पॅनलमध्ये अपलोड करा."))
        st.button(tr("Open Geo-tagging Panel", "Geo-tagging पॅनल उघडा"),
                  key=f"{filter_key}_open_geo_panel", on_click=_set_main_navigation, args=("geo",))
    elif kind == "payment_pending_overall":
        st.caption(tr("Payment Pending is calculated from stage-eligible installments and CPSMS follow-up records. Verify source payment proof / UTR before recording completion.", "Payment Pending मध्ये टप्प्यानुसार पात्र हप्ते आणि CPSMS पाठपुरावा नोंदी येतात. पेमेंट पूर्ण नोंदवण्यापूर्वी मूळ पुरावा / UTR तपासा."))
        st.button(tr("Open Payment & Fund Monitoring", "Payment & Fund Monitoring उघडा"),
                  key=f"{filter_key}_open_payment_pending_panel", on_click=_set_main_navigation, args=("financial",))
    elif kind == "noc_pending":
        st.caption(tr("This list is view-only. NOC changes are made only in Mark Individual NOC.", "ही यादी फक्त पाहण्यासाठी आहे. NOC बदल फक्त Mark Individual NOC मध्ये करा."))
        st.button(tr("Open Mark Individual NOC", "Mark Individual NOC उघडा"),
                  key=f"{filter_key}_open_noc_editor", on_click=_set_main_navigation,
                  args=("noc", {"noc_selected_application": str(selected_app)}))
    elif kind in {"stage", "application_geo"}:
        st.caption(tr("Geo-tag source records are not edited from this summary. Upload the approved Geo-tag report in the Geo-tagging panel to update source status.", "या आढाव्यातून Geo-tag स्रोत नोंदी बदलल्या जात नाहीत. स्रोत स्थिती अद्ययावत करण्यासाठी Geo-tagging पॅनलमध्ये मंजूर Geo-tag अहवाल अपलोड करा."))
        st.button(tr("Open Geo-tagging Panel", "Geo-tagging पॅनल उघडा"),
                  key=f"{filter_key}_open_geo_panel", on_click=_set_main_navigation, args=("geo",))
    else:
        st.caption(tr("Mapping is updated through the GPS Village / Taluka mapping upload. NOC status is edited only in Mark Individual NOC.", "मॅपिंग GPS Village / Taluka मॅपिंग अपलोडद्वारे अद्ययावत होते. NOC स्थिती फक्त Mark Individual NOC मध्ये बदलता येते."))
        a, b = st.columns(2)
        a.button(tr("Open Taluka-wise Mapping Panel", "तालुकानिहाय मॅपिंग पॅनल उघडा"),
                 key=f"{filter_key}_open_mapping_panel", on_click=_set_main_navigation, args=("taluka",))
        b.button(tr("Open NOC Tracking Panel", "NOC Tracking पॅनल उघडा"),
                 key=f"{filter_key}_open_noc_panel", on_click=_set_main_navigation, args=("noc",))


def _render_taluka_operational_followup(focus: str = "all", key_prefix: str = "ops") -> None:
    """Taluka-wise click-through matrix for mapping, geo-tagging and installments."""
    data = _cached_operational_data(str(DB_PATH), _db_cache_signature())
    summary = data.get("summary", pd.DataFrame())
    if summary is None or summary.empty:
        st.info(tr("No Verified application records are available for taluka-wise operational reporting.", "तालुकानिहाय कार्यवाही अहवालासाठी Verified अर्ज उपलब्ध नाहीत."))
        return

    st.caption(tr(
        "Every count below is clickable and opens the exact unique Application Number list. Application/DPR mapping, application geo-tags, construction stages and installment payments are counted separately. Reports are view-only; updates are made in their designated panels.",
        "खालील प्रत्येक आकडा क्लिक केल्यास अचूक स्वतंत्र Application Number यादी उघडते. अर्ज/DPR मॅपिंग, अर्ज Geo-tag, बांधकाम टप्पे आणि हप्ते पेमेंट स्वतंत्र मोजले जातात. अहवाल फक्त पाहण्यासाठी आहेत; बदल संबंधित मूळ पॅनलमध्ये करावेत."
    ))
    all_tabs = ["Mapping", "Application Geo-tag", "Construction Stage", "Installment Payment"]
    if focus == "geo":
        active_tabs = ["Application Geo-tag", "Construction Stage"]
    elif focus == "payment":
        active_tabs = ["Installment Payment"]
    else:
        active_tabs = all_tabs
    tabs = st.tabs([tr(x, {"Mapping":"मॅपिंग", "Application Geo-tag":"अर्ज Geo-tag", "Construction Stage":"बांधकाम टप्पा", "Installment Payment":"हप्ता पेमेंट"}[x]) for x in active_tabs])

    if "Mapping" in active_tabs:
        with tabs[active_tabs.index("Mapping")]:
            st.markdown(f"**{tr('Application / Taluka / Village / DPR Mapping', 'अर्ज / तालुका / गाव / DPR मॅपिंग')}**")
            mapping_headers = ["Taluka", "Verified", "Taluka Pending", "Village Pending", "DPR Pending", "Location Mapped", "Geo-tag Pending", "Payment Pending", "NOC Pending"]
            mapping_widths = [1.28, 0.78, 0.88, 0.88, 0.82, 0.9, 0.9, 0.9, 0.82]
            head = st.columns(mapping_widths)
            for col, label in zip(head, mapping_headers):
                col.markdown(f"**{tr(label, label)}**")
            display_summary = append_operational_total_row(summary)
            for idx, row in display_summary.iterrows():
                cols = st.columns(mapping_widths)
                is_total = str(row["Taluka"]) == "TOTAL - ALL VERIFIED APPLICATIONS"
                taluka_filter = "All Talukas" if is_total else str(row["Taluka"])
                cols[0].markdown(f"**{row['Taluka']}**" if is_total else str(row["Taluka"]))
                verified_count = int(row.get("Verified Applications", 0) or 0)
                if cols[1].button(f"🟢 {verified_count:,}", type="primary", key=f"{key_prefix}_verified_{idx}", use_container_width=True):
                    st.session_state["ops_followup_filter"] = {"kind": "verified", "taluka": taluka_filter, "title": "Verified Applications"}
                button_specs = [
                    (2, "mapping", "taluka_mapping_pending", "Taluka mapping pending", "🔴", "Taluka Mapping Pending"),
                    (3, "mapping", "village_mapping_pending", "Village mapping pending", "🔴", "Village Mapping Pending"),
                    (4, "mapping", "dpr_mapping_pending", "DPR inclusion pending", "🔴", "DPR Inclusion Pending"),
                    (5, "mapping", "fully_mapped", "Location mapped", "🟢", "Location Mapped"),
                    (6, "geo_pending_overall", "", "Geo-tag Pending", "🔴", "Geo-tag Pending"),
                    (7, "payment_pending_overall", "", "Payment Pending", "🔴", "Payment Pending"),
                    (8, "noc_pending", "", "NOC Pending", "🔴", "NOC Pending"),
                ]
                for col_idx, kind_value, field, label, symbol, summary_col in button_specs:
                    count = int(row.get(summary_col, 0) or 0)
                    if cols[col_idx].button(f"{symbol} {count:,}", type="primary", key=f"{key_prefix}_map_{idx}_{kind_value}_{field or summary_col}", use_container_width=True):
                        action = {"kind":kind_value, "taluka":taluka_filter, "title":label}
                        if field:
                            action["field"] = field
                        st.session_state["ops_followup_filter"] = action
            pdf_bytes = _cached_operational_pdf(str(DB_PATH), _db_cache_signature())
            st.download_button(
                tr("Download Taluka Operational PDF Report", "तालुकानिहाय कार्यवाही PDF अहवाल डाउनलोड करा"),
                data=pdf_bytes,
                file_name=f"PMAY_NMRDA_Taluka_Operational_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
                mime="application/pdf",
                key=f"{key_prefix}_download_taluka_operational_pdf",
                use_container_width=True,
            )
            st.caption(tr("The last row shows each KPI total independently. Mapping, Geo-tag, Payment and NOC columns overlap and must not be added together. The PDF contains taluka rows only and intentionally omits a grand-total row.", "एका अर्जासाठी एकापेक्षा अधिक मॅपिंग बाबी प्रलंबित असू शकतात; या कॉलमची बेरीज करून एकूण अर्ज काढू नयेत. PDF मध्ये फक्त तालुकानिहाय ओळी आहेत; एकूण बेरीज ओळ जाणूनबुजून ठेवलेली नाही."))

    if "Application Geo-tag" in active_tabs:
        with tabs[active_tabs.index("Application Geo-tag")]:
            st.markdown(f"**{tr('Application-level Geo-tag Status', 'अर्ज-स्तरीय Geo-tag स्थिती')}**")
            for idx, row in summary.iterrows():
                cols = st.columns([1.55, 1, 1, 1, 1])
                cols[0].write(str(row["Taluka"]))
                cols[1].write(f"{int(row['Verified Applications']):,} {tr('Verified', 'Verified')}")
                for col, field, label, icon, summary_col in [
                    (cols[2], "completed", "Geo-tagged", "🟢", "Application Geo-tagged"),
                    (cols[3], "pending", "Pending Geo-tag", "🔴", "Application Geo-tag Pending"),
                    (cols[4], "review", "Coordinate Review", "🟠", "Coordinate Review Required"),
                ]:
                    count = int(row[summary_col])
                    if col.button(f"{icon} {count:,}", key=f"{key_prefix}_appgeo_{idx}_{field}", use_container_width=True):
                        st.session_state["ops_followup_filter"] = {"kind":"application_geo", "taluka":str(row["Taluka"]), "state":field, "title":label}

    if "Construction Stage" in active_tabs:
        with tabs[active_tabs.index("Construction Stage")]:
            st.markdown(f"**{tr('DPR Beneficiary Construction Stage Progress', 'DPR लाभार्थी बांधकाम टप्पा प्रगती')}**")
            for idx, row in summary.iterrows():
                with st.container(border=True):
                    st.markdown(f"**{row['Taluka']} — {int(row['DPR Beneficiaries']):,} {tr('DPR beneficiaries', 'DPR लाभार्थी')}**")
                    stage_cols = st.columns(4)
                    for col, stage in zip(stage_cols, OPERATIONAL_STAGES):
                        completed = int(row[f"{stage} Completed"])
                        pending = int(row[f"Pending {stage}"])
                        col.markdown(f"**{stage}**")
                        if col.button(f"🟢 {completed:,} {tr('Done', 'पूर्ण')}", key=f"{key_prefix}_stage_done_{idx}_{stage}", use_container_width=True):
                            st.session_state["ops_followup_filter"] = {"kind":"stage", "taluka":str(row["Taluka"]), "stage":stage, "state":"Completed", "title":f"{stage} completed"}
                        if col.button(f"🔴 {pending:,} {tr('Pending', 'प्रलंबित')}", key=f"{key_prefix}_stage_pending_{idx}_{stage}", use_container_width=True):
                            st.session_state["ops_followup_filter"] = {"kind":"stage", "taluka":str(row["Taluka"]), "stage":stage, "state":"Pending", "title":f"Pending {stage}"}

    if "Installment Payment" in active_tabs:
        with tabs[active_tabs.index("Installment Payment")]:
            st.markdown(f"**{tr('Installment-wise Payment Follow-up', 'हप्तानिहाय पेमेंट पाठपुरावा')}**")
            st.caption(tr("Only DPR beneficiaries meeting the approved construction-stage requirement appear here. Pending Verification, Payment to Make and Paid are separate queues. A payment is not marked paid merely because a construction stage is complete.", "मंजूर बांधकाम टप्प्याची अट पूर्ण करणारे DPR लाभार्थीच येथे दिसतात. Pending Verification, Payment to Make आणि Paid या स्वतंत्र यादी आहेत. बांधकाम टप्पा पूर्ण झाला म्हणून पेमेंट आपोआप Paid होत नाही."))
            for idx, row in summary.iterrows():
                with st.container(border=True):
                    st.markdown(f"**{row['Taluka']}**")
                    for code, label in [("I1", "First Installment"), ("I2", "Second Installment"), ("IF", "Final Installment")]:
                        cols = st.columns([1.5, 1, 1, 1, 1])
                        cols[0].markdown(f"**{label}**")
                        for col, queue, col_suffix, icon in [
                            (cols[1], "Pending Verification", "Pending Verification", "🔴"),
                            (cols[2], "Payment to Make", "Payment to Make", "🟠"),
                            (cols[3], "Payment Completed", "Paid", "🟢"),
                        ]:
                            count = int(row.get(f"{code} {col_suffix}", 0))
                            if col.button(f"{icon} {count:,}", key=f"{key_prefix}_pay_{idx}_{code}_{col_suffix.replace(' ','_')}", use_container_width=True):
                                st.session_state["ops_followup_filter"] = {"kind":"payment", "taluka":str(row["Taluka"]), "installment_code":code, "queue_status":queue, "title":f"{label} — {queue}"}
                        amount = float(row.get(f"{code} Payment to Make Amount (₹)", 0) or 0)
                        cols[4].caption(tr(f"Ready to pay ₹{amount:,.0f}", f"अदा करण्यास तयार ₹{amount:,.0f}"))
                    st.markdown(f"**{tr('CPSMS / Transfer Process Status', 'CPSMS / ट्रान्सफर प्रक्रिया स्थिती')}**")
                    process_items = [
                        ("Pending for Payment & Process", "Payment Pending (No Process Record)", "🔴"),
                        ("Payment Process Pending / In Process", "CPSMS Process Pending", "🔴"),
                        ("Failed / Returned – Review Required", "CPSMS Failed / Returned", "🔴"),
                        ("Payment Success Recorded", "CPSMS Success Recorded", "🟢"),
                        ("Process Completed List – Bank Credit Not Verified", "CPSMS Completed List – Bank Credit Unverified", "🟠"),
                        ("Mixed Payment Results – Reconciliation Required", "CPSMS Mixed Payment Review", "🟠"),
                    ]
                    process_cols = st.columns(3)
                    for process_idx, (process_status, summary_col, icon) in enumerate(process_items):
                        if process_idx % 3 == 0:
                            process_cols = st.columns(3)
                        col = process_cols[process_idx % 3]
                        count = int(row.get(summary_col, 0))
                        if col.button(f"{icon} {count:,} · {summary_col}", key=f"{key_prefix}_cpsms_{idx}_{summary_col}", use_container_width=True):
                            st.session_state["ops_followup_filter"] = {"kind":"cpsms_payment", "taluka":str(row["Taluka"]), "payment_status":process_status, "title":summary_col}

    _render_operational_application_drilldown(data, key_prefix)

def _fmt_count(value) -> str:
    try:
        return f"{int(value or 0):,}"
    except (TypeError, ValueError):
        return "0"


def _fmt_crore(value) -> str:
    try:
        return f"₹{float(value or 0) / 10000000:,.3f} Cr"
    except (TypeError, ValueError):
        return "₹0.000 Cr"


def _taluka_detail_dialog(taluka: str, _dashboard=None):
    data = _dashboard or _get_taluka_dashboard()
    summary = data["summary"]
    selected = summary[summary["Taluka"].eq(taluka)]
    if selected.empty:
        st.warning(tr("No records are available for this selection.", "या निवडीसाठी नोंदी उपलब्ध नाहीत."))
        return
    row = selected.iloc[0]
    detail = data["details"].get(taluka, {})
    st.caption(tr("Aggregated records only. Personal mobile and Aadhaar details are not displayed in this taluka dashboard.", "केवळ एकत्रित नोंदी. या तालुका डॅशबोर्डमध्ये वैयक्तिक मोबाईल व Aadhaar माहिती दाखवली जात नाही."))

    k1, k2, k3, k4 = st.columns(4)
    k1.metric(tr("Verified Applications", "पडताळलेले अर्ज"), _fmt_count(row["Applications"]))
    k2.metric(tr("Taluka Mapped", "तालुका मॅप"), _fmt_count(row["Taluka Mapped Applications"]))
    k3.metric(tr("Village Mapped", "गाव मॅप"), _fmt_count(row["Village Mapped Applications"]))
    k4.metric(tr("Complete Taluka + Village", "पूर्ण तालुका + गाव मॅपिंग"), _fmt_count(row["Complete Location Mapped"]))

    k5, k6, k7, k8 = st.columns(4)
    k5.metric(tr("DPR Beneficiaries", "DPR लाभार्थी"), _fmt_count(row["DPR Beneficiaries"]))
    k6.metric(tr("Application Geo-tagged", "अर्ज जिओ-टॅग"), _fmt_count(row["Application Geo-tagged"]))
    k7.metric(tr("Construction Stage Apps", "बांधकाम टप्पा अर्ज"), _fmt_count(row["Construction Stage Apps"]))
    k8.metric(tr("Payment Sheet Rows", "पेमेंट शीट नोंदी"), _fmt_count(row["Payment Sheet Rows"]))

    k9, k10 = st.columns(2)
    k9.metric(tr("Special Focus Group", "विशेष लक्ष गट"), _fmt_count(row["Special Focus Group"]))
    k10.metric(tr("Distinct Villages Mapped", "मॅप झालेली स्वतंत्र गावे"), _fmt_count(row["Villages Mapped"]))

    tab_app, tab_geo, tab_payment = st.tabs([
        tr("Applications & DPR", "अर्ज व DPR"),
        tr("Geo-tagging & Construction", "जिओ-टॅगिंग व बांधकाम"),
        tr("Payment & Finance", "पेमेंट व वित्त"),
    ])
    with tab_app:
        left, right = st.columns(2)
        with left:
            st.markdown(f"**{tr('Application category-wise', 'प्रवर्गनिहाय अर्ज')}**")
            st.dataframe(detail.get("categories", pd.DataFrame()), use_container_width=True, hide_index=True)
        with right:
            st.markdown(f"**{tr('Gender-wise applications', 'लिंगनिहाय अर्ज')}**")
            st.dataframe(detail.get("gender", pd.DataFrame()), use_container_width=True, hide_index=True)
        st.markdown(f"**{tr('Verified application scope', 'पडताळलेले अर्ज')}**")
        st.dataframe(detail.get("status", pd.DataFrame()), use_container_width=True, hide_index=True)
        st.markdown(f"**{tr('DPR-wise beneficiary coverage', 'DPR निहाय लाभार्थी समावेश')}**")
        st.dataframe(detail.get("dpr", pd.DataFrame()), use_container_width=True, hide_index=True)
        st.markdown(f"**{tr('Village-wise application count', 'गावनिहाय अर्ज संख्या')}**")
        villages = detail.get("villages", pd.DataFrame())
        if villages is not None and not villages.empty:
            st.dataframe(villages, use_container_width=True, hide_index=True)
        else:
            st.info(tr("Village mapping is not available for these application records. They remain included in the taluka total where a taluka is known.", "या अर्जांसाठी गाव मॅपिंग उपलब्ध नाही. तालुका उपलब्ध असल्यास ते तालुका एकूण संख्येत समाविष्ट आहेत."))

    with tab_geo:
        st.markdown(f"**{tr('Application geo-tag coordinate quality', 'अर्ज जिओ-टॅग निर्देशांक गुणवत्ता')}**")
        st.dataframe(detail.get("application_geo", pd.DataFrame()), use_container_width=True, hide_index=True)
        st.markdown(f"**{tr('Construction stage progress', 'बांधकाम टप्पानिहाय प्रगती')}**")
        st.dataframe(detail.get("stages", pd.DataFrame()), use_container_width=True, hide_index=True)
        st.caption(tr("Construction-stage counts are unique applications by stage; the same beneficiary may appear in more than one stage.", "बांधकाम टप्प्यांची संख्या ही प्रत्येक टप्प्यातील स्वतंत्र अर्जांची आहे; एकच लाभार्थी एकापेक्षा अधिक टप्प्यांत असू शकतो."))

    with tab_payment:
        p1, p2, p3, p4 = st.columns(4)
        p1.metric(tr("Payment Sheet Listed Amount", "पेमेंट शीटवरील नोंद रक्कम"), _fmt_crore(row["Payment Sheet Amount (₹)"]))
        p2.metric(tr("CPSMS Process Completed List", "CPSMS Process Completed यादी"), _fmt_count(row["CPSMS Process Completed"]))
        p3.metric(tr("CPSMS Listed Amount", "CPSMS यादीतील रक्कम"), _fmt_crore(row["CPSMS Listed Amount (₹)"]))
        p4.metric(tr("Payment Sheet – CPSMS Difference", "Payment Sheet – CPSMS फरक"), _fmt_crore(row["Payment Register Difference (₹)"]))
        st.markdown(f"**{tr('CPSMS source status comparison', 'CPSMS स्रोत स्थिती तुलना')}**")
        st.dataframe(detail.get("cpsms", pd.DataFrame()), use_container_width=True, hide_index=True)
        st.markdown(f"**{tr('Payment Sheet data-quality status', 'पेमेंट शीट माहिती गुणवत्ता स्थिती')}**")
        st.dataframe(detail.get("payment_sheet_quality", pd.DataFrame()), use_container_width=True, hide_index=True)
        st.markdown(f"**{tr('Application-linked payment ledger', 'अर्जाशी जोडलेली पेमेंट लेजर नोंद')}**")
        ledger = detail.get("ledger", pd.DataFrame())
        if ledger is not None and not ledger.empty:
            st.dataframe(ledger, use_container_width=True, hide_index=True)
        else:
            st.info(tr("No application-linked confirmed payment ledger rows are currently recorded for this taluka.", "या तालुक्यासाठी अर्जाशी जोडलेल्या पुष्टी केलेल्या पेमेंट लेजर नोंदी सध्या उपलब्ध नाहीत."))
        unallocated = detail.get("fund_unallocated", pd.DataFrame())
        if unallocated is not None and not unallocated.empty:
            unallocated_receipts = unallocated[
                unallocated["transaction_type"].astype(str).str.upper().eq("RECEIPT")
            ]
            unallocated_amount = pd.to_numeric(unallocated_receipts.get("amount", pd.Series(dtype=float)), errors="coerce").fillna(0).sum()
            if unallocated_amount:
                st.caption(tr(
                    f"Global fund receipt not allocated to talukas: {_fmt_crore(unallocated_amount)}. This is not repeated as a taluka receipt.",
                    f"तालुकानिहाय वाटप नसलेली एकत्रित निधी प्राप्ती: {_fmt_crore(unallocated_amount)}. ही रक्कम प्रत्येक तालुक्याला स्वतंत्रपणे दाखवलेली नाही."
                ))


@st.dialog("Taluka-wise Progress Details", width="large")
def _show_taluka_detail(taluka: str):
    _taluka_detail_dialog(taluka)


@st.dialog("Compare Taluka-wise Progress", width="large")
def _show_taluka_comparison():
    data = _get_taluka_dashboard()
    summary = data["summary"].copy()
    all_options = summary["Taluka"].astype(str).tolist()
    chosen = st.multiselect(tr("Select talukas to compare", "तुलनेसाठी तालुके निवडा"), all_options, default=all_options, key="taluka_compare_selection")
    if chosen:
        view = summary[summary["Taluka"].isin(chosen)].copy()
    else:
        view = summary.iloc[0:0].copy()
    if view.empty:
        st.info(tr("Select at least one taluka to display the comparison.", "तुलना पाहण्यासाठी किमान एक तालुका निवडा."))
        return
    tab1, tab2, tab3, tab4 = st.tabs([
        tr("Applications & DPR", "अर्ज व DPR"),
        tr("Demographics", "लोकसंख्यात्मक तपशील"),
        tr("Geo-tagging", "जिओ-टॅगिंग"),
        tr("Payments & Finance", "पेमेंट व वित्त"),
    ])
    with tab1:
        cols = ["Taluka", "Applications", "Taluka Mapped Applications", "Village Mapped Applications", "Complete Location Mapped", "Location Coverage %", "DPR Beneficiaries", "DPR Coverage %"]
        st.dataframe(view[cols], use_container_width=True, hide_index=True)
    with tab2:
        cols = ["Taluka", "Applications", "General", "OBC", "SC", "ST", "Male", "Female", "Other Gender", "Special Focus Group", "Villages Mapped"]
        st.dataframe(view[cols], use_container_width=True, hide_index=True)
    with tab3:
        cols = ["Taluka", "Applications", "Application Geo-tagged", "Geo Valid", "Geo Invalid", "Geo Coverage %", "Construction Stage Apps", "Stage Events", "Grounding/Excavation", "Foundation", "Lintel", "Roof"]
        st.dataframe(view[cols], use_container_width=True, hide_index=True)
    with tab4:
        cols = ["Taluka", "Payment Sheet Rows", "Payment Sheet Amount (₹)", "CPSMS Process Completed", "CPSMS Transfer Rejected", "CPSMS Transfer Returned", "CPSMS Transfer Pending", "CPSMS No Status", "CPSMS Process Amount (₹)", "CPSMS Listed Amount (₹)", "Payment Register Difference (₹)", "Linked Ledger Rows", "Ledger Amount (₹)"]
        st.dataframe(view[cols], use_container_width=True, hide_index=True)
        st.caption(tr("Unallocated aggregate fund receipts are excluded from taluka comparisons.", "यादीतील पेमेंट रक्कम ही बँक-जमा पुष्टी नाही. तालुकानिहाय वाटप नसलेली एकत्रित निधी प्राप्ती या तुलनेत वगळली आहे."))
    chart_view = view[view["Taluka"].ne("Not Mapped")]
    if not chart_view.empty:
        st.markdown(f"**{tr('Relative progress indicators', 'तुलनात्मक प्रगती निर्देशक')}**")
        fig = px.bar(chart_view, x="Taluka", y=["Location Coverage %", "DPR Coverage %", "Geo Coverage %"], barmode="group", title=tr("Location, DPR and geo-tag coverage among verified applications (%)", "पडताळलेल्या अर्जांमधील स्थान, DPR व जिओ-टॅग समावेश (%)"))
        st.plotly_chart(fig, use_container_width=True)
    st.download_button(
        tr("Download full taluka comparison Excel", "संपूर्ण तालुकानिहाय तुलना Excel डाउनलोड करा"),
        data=export_excel(view, "Taluka Comparison"),
        file_name="PMAY_NMRDA_Taluka_Wise_Progress_Comparison.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
        key="taluka_compare_download",
    )


def export_excel(df: pd.DataFrame, sheet_name: str = "Report") -> bytes:
    """Export a readable XLSX without requiring the optional XlsxWriter package."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    output = io.BytesIO()
    safe_sheet_name = sheet_name[:31] or "Report"
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=safe_sheet_name)
        ws = writer.sheets[safe_sheet_name]
        ws.freeze_panes = "A2"
        last_col = max(len(df.columns), 1)
        last_row = max(len(df) + 1, 1)
        ws.auto_filter.ref = f"A1:{get_column_letter(last_col)}{last_row}"
        for idx, col in enumerate(df.columns, start=1):
            width = min(max(len(str(col)) + 3, 14), 34)
            if len(df):
                q90 = int(df[col].astype(str).str.len().quantile(.9))
                width = min(max(width, q90 + 2), 38)
            ws.column_dimensions[get_column_letter(idx)].width = width
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="173B5E")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[1].height = 30
    return output.getvalue()


def show_downloads(df: pd.DataFrame, filename: str, label: str | None = None):
    c1, c2 = st.columns([1, 1])
    label = label or tr("Download Excel", "Excel डाउनलोड करा")
    with c1:
        st.download_button(label, export_excel(df), file_name=filename, mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", use_container_width=True)
    with c2:
        st.download_button(tr("Download CSV", "CSV डाउनलोड करा"), df.to_csv(index=False).encode("utf-8-sig"), file_name=filename.replace(".xlsx", ".csv"), mime="text/csv", use_container_width=True)


def cr(value: float) -> str:
    if value is None or pd.isna(value):
        return tr("Not available", "उपलब्ध नाही")
    amount_cr = (Decimal(str(value)) / Decimal("10000000")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"₹{amount_cr:,.2f} Cr"


def _build_fund_snapshot_uncached() -> dict:
    rate_row = fetch_one("SELECT setting_value FROM fund_settings WHERE setting_key='assistance_per_beneficiary'")
    rate = float(rate_row[0]) if rate_row and rate_row[0] else 250000.0
    dpr_counts = read_df("SELECT dpr_no,COUNT(DISTINCT application_no) AS approved_beneficiaries FROM beneficiary_dpr GROUP BY dpr_no ORDER BY CAST(dpr_no AS INTEGER)")
    approved_count = int(dpr_counts["approved_beneficiaries"].sum()) if not dpr_counts.empty else 0
    requirement = approved_count * rate
    ledger = read_df("SELECT * FROM fund_transactions ORDER BY transaction_date,created_at")
    cpsms = read_df("SELECT * FROM cpsms_payment_records ORDER BY category,beneficiary_name")
    if ledger.empty:
        receipts = pd.DataFrame(columns=ledger.columns)
        disb = pd.DataFrame(columns=ledger.columns)
    else:
        status = ledger["transaction_status"].fillna("").astype(str).str.lower()
        receipt_ok = status.str.contains(r"received|credited|success|released|transferred", regex=True)
        disb_ok = status.str.contains(r"paid|success|credited|transferred|completed", regex=True)
        receipts = ledger[(ledger["transaction_type"] == "RECEIPT") & receipt_ok].copy()
        disb = ledger[(ledger["transaction_type"] == "DISBURSEMENT") & disb_ok].copy()
    pending_mask = ledger["transaction_status"].fillna("").astype(str).str.lower().str.contains(r"pending|process", regex=True) if not ledger.empty else pd.Series(dtype=bool)
    failed_mask = ledger["transaction_status"].fillna("").astype(str).str.lower().str.contains(r"fail|reject|return", regex=True) if not ledger.empty else pd.Series(dtype=bool)
    def amount_total(df: pd.DataFrame) -> float:
        return float(pd.to_numeric(df.get("amount", pd.Series(dtype=float)), errors="coerce").fillna(0).sum())
    opening_receipt_rows = receipts[receipts["transaction_id"].astype(str) == "MANUAL-CUMULATIVE-RECEIPT"] if not receipts.empty else receipts
    opening_receipt_amount = amount_total(opening_receipt_rows)
    opening_receipt_row = opening_receipt_rows.iloc[0].to_dict() if not opening_receipt_rows.empty else {}
    additional_receipts = receipts[receipts["transaction_id"].astype(str) != "MANUAL-CUMULATIVE-RECEIPT"] if not receipts.empty else receipts
    received = amount_total(receipts)
    mapped_expenditure = amount_total(disb)
    process_rows = cpsms[cpsms["status_group"].isin(["PROCESS_COMPLETED_LIST", "SUCCESS_CONFIRMED"])] if not cpsms.empty else cpsms
    fail_rows = cpsms[cpsms["status_group"].isin(["REJECTED", "RETURNED"])] if not cpsms.empty else cpsms
    pending_file_rows = cpsms[cpsms["status_group"] == "PENDING"] if not cpsms.empty else cpsms
    no_status_rows = cpsms[cpsms["status_group"] == "NO_STATUS"] if not cpsms.empty else cpsms
    processed_file_amount = float(pd.to_numeric(process_rows.get("total_amount", pd.Series(dtype=float)), errors="coerce").fillna(0).sum())
    failed_file_amount = float(pd.to_numeric(fail_rows.get("total_amount", pd.Series(dtype=float)), errors="coerce").fillna(0).sum())
    pending_file_amount = float(pd.to_numeric(pending_file_rows.get("total_amount", pd.Series(dtype=float)), errors="coerce").fillna(0).sum())
    no_status_file_amount = float(pd.to_numeric(no_status_rows.get("total_amount", pd.Series(dtype=float)), errors="coerce").fillna(0).sum())
    # The operator confirmed that category-wise PAY workbooks are completed
    # payment-process lists. They are included in processed expenditure but
    # labelled separately because they have no application number / UTR/date.
    expenditure = mapped_expenditure + processed_file_amount
    pending = (amount_total(ledger[pending_mask]) if not ledger.empty else 0.0) + pending_file_amount
    failed = (amount_total(ledger[failed_mask]) if not ledger.empty else 0.0) + failed_file_amount
    dpr_rows = []
    mapped_process = process_rows[(process_rows["application_no"].fillna("").astype(str).str.strip() != "") | (process_rows["dpr_no"].fillna("").astype(str).str.strip() != "")] if not process_rows.empty else process_rows
    for _, r in dpr_counts.iterrows():
        dpr = str(r["dpr_no"])
        dpr_count = int(r["approved_beneficiaries"])
        dpr_apps = set(read_df("SELECT application_no FROM beneficiary_dpr WHERE dpr_no=?", (dpr,))["application_no"].astype(str).tolist())
        dpr_receipts = receipts[receipts["dpr_no"].fillna("").astype(str) == dpr]
        dpr_disb = disb[
            (disb["dpr_no"].fillna("").astype(str) == dpr) |
            ((disb["dpr_no"].fillna("").astype(str) == "") & disb["application_no"].fillna("").astype(str).isin(dpr_apps))
        ]
        dpr_process = mapped_process[
            (mapped_process["dpr_no"].fillna("").astype(str) == dpr) |
            ((mapped_process["dpr_no"].fillna("").astype(str) == "") & mapped_process["application_no"].fillna("").astype(str).isin(dpr_apps))
        ] if not mapped_process.empty else mapped_process
        dpr_rows.append({
            "DPR": f"DPR {dpr}", "Approved Applications": dpr_count,
            "Fund Requirement (₹)": dpr_count * rate,
            "Fund Received (₹)": amount_total(dpr_receipts),
            "Expenditure (₹)": amount_total(dpr_disb) + amount_total(dpr_process),
            "Balance (₹)": (amount_total(dpr_receipts) - amount_total(dpr_disb) - amount_total(dpr_process)) if not dpr_receipts.empty else None,
        })
    unallocated = receipts[receipts["dpr_no"].fillna("").astype(str).str.strip() == ""] if not receipts.empty else receipts
    cpsms_by_category = pd.DataFrame(columns=["Category", "Processed Records", "Processed Amount (₹)", "Rejected", "Returned", "Failed Amount (₹)", "Pending", "Pending Amount (₹)", "No Status", "No Status Amount (₹)"])
    if not cpsms.empty:
        summary_rows = []
        for category, part in cpsms.groupby("category", dropna=False):
            proc_part = part[part["status_group"].isin(["PROCESS_COMPLETED_LIST", "SUCCESS_CONFIRMED"])]
            rejected_part = part[part["status_group"] == "REJECTED"]
            returned_part = part[part["status_group"] == "RETURNED"]
            pending_part = part[part["status_group"] == "PENDING"]
            blank_part = part[part["status_group"] == "NO_STATUS"]
            summary_rows.append({
                "Category": category or "Not specified",
                "Processed Records": len(proc_part),
                "Processed Amount (₹)": float(pd.to_numeric(proc_part["total_amount"], errors="coerce").fillna(0).sum()),
                "Rejected": len(rejected_part),
                "Returned": len(returned_part),
                "Failed Amount (₹)": float(pd.to_numeric(pd.concat([rejected_part, returned_part])["total_amount"], errors="coerce").fillna(0).sum()),
                "Pending": len(pending_part),
                "Pending Amount (₹)": float(pd.to_numeric(pending_part["total_amount"], errors="coerce").fillna(0).sum()),
                "No Status": len(blank_part),
                "No Status Amount (₹)": float(pd.to_numeric(blank_part["total_amount"], errors="coerce").fillna(0).sum()),
            })
        cpsms_by_category = pd.DataFrame(summary_rows)
    has_receipts = not receipts.empty
    cpsms_total_count = int(len(cpsms)) if not cpsms.empty else 0
    repeated_codes = int(read_df("SELECT COUNT(*) AS n FROM (SELECT cpsms_beneficiary_code FROM cpsms_payment_records WHERE cpsms_beneficiary_code IS NOT NULL AND TRIM(cpsms_beneficiary_code) <> '' GROUP BY cpsms_beneficiary_code HAVING COUNT(*) > 1) AS duplicate_codes").iloc[0, 0]) if cpsms_total_count else 0
    return {
        "rate": rate, "approved_count": approved_count, "requirement": requirement,
        "received": received if has_receipts else None, "opening_receipt_amount": opening_receipt_amount,
        "opening_receipt_row": opening_receipt_row, "additional_receipts": additional_receipts, "expenditure": expenditure,
        "balance": received - expenditure if has_receipts else None,
        "funding_gap": max(requirement - received, 0.0) if has_receipts else None,
        "pending": pending, "failed": failed,
        "unallocated_receipts": amount_total(unallocated), "dpr_df": pd.DataFrame(dpr_rows),
        "ledger": ledger, "receipts": receipts, "disbursements": disb,
        "cpsms_records": cpsms_total_count,
        "processed_file_records": len(process_rows), "processed_file_amount": processed_file_amount,
        "unallocated_processed_records": len(process_rows) - len(mapped_process),
        "unallocated_processed_amount": max(processed_file_amount - float(pd.to_numeric(mapped_process.get("total_amount", pd.Series(dtype=float)), errors="coerce").fillna(0).sum()), 0.0),
        "failed_file_records": len(fail_rows), "failed_file_amount": failed_file_amount,
        "pending_file_records": len(pending_file_rows), "pending_file_amount": pending_file_amount,
        "no_status_records": len(no_status_rows), "no_status_file_amount": no_status_file_amount,
        "all_payment_file_records": len(fail_rows) + len(no_status_rows),
        "all_payment_file_amount": failed_file_amount + no_status_file_amount,
        "repeated_cpsms_codes": repeated_codes,
        "cpsms_by_category": cpsms_by_category, "cpsms_data": cpsms,
        "cpsms_daily": (process_rows[process_rows["payment_date"].fillna("").astype(str).str.strip() != ""].copy() if not process_rows.empty else process_rows),
        "has_receipts": has_receipts,
    }


def get_fund_snapshot() -> dict:
    """Cache fund calculations per officer browser session until the DB changes."""
    signature = _db_cache_signature()
    cached = st.session_state.get("_pmay_fund_snapshot_cache")
    if cached and cached.get("signature") == signature:
        return cached["data"]
    data = _build_fund_snapshot_uncached()
    st.session_state["_pmay_fund_snapshot_cache"] = {"signature": signature, "data": data}
    return data


def make_fund_template() -> bytes:
    from openpyxl.styles import Alignment, Font, PatternFill

    columns = ["Transaction Type", "Transaction Date", "Amount", "Application Number", "DPR No", "Installment", "Transaction Status", "Transaction ID", "Bank Reference", "Funding Source", "Sanction Order", "Remarks"]
    sample = pd.DataFrame(columns=columns)
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        sample.to_excel(writer, index=False, sheet_name="Fund Ledger")
        ws = writer.sheets["Fund Ledger"]
        ws.freeze_panes = "A2"
        for column, width in {"A":22, "B":18, "C":18, "D":25, "E":15, "F":15, "G":22, "H":26, "I":26, "J":28, "K":28, "L":28}.items():
            ws.column_dimensions[column].width = width
        guide = pd.DataFrame({"Field": columns, "Instructions": [
            "RECEIPT or DISBURSEMENT", "DD-MM-YYYY or YYYY-MM-DD", "Amount in INR", "Required for DISBURSEMENT", "1 to 8, when known", "For beneficiary transfer", "Received / Paid / Pending / Failed", "Unique transaction ID or UTR (recommended)", "Bank / treasury reference", "Central / State / Other source", "Sanction / release order number", "Optional remarks"
        ]})
        guide.to_excel(writer, index=False, sheet_name="Instructions")
        guide_ws = writer.sheets["Instructions"]
        guide_ws.freeze_panes = "A2"
        guide_ws.column_dimensions["A"].width = 27
        guide_ws.column_dimensions["B"].width = 66
        for ws_item in (ws, guide_ws):
            for cell in ws_item[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="173B5E")
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws_item.row_dimensions[1].height = 30
    return out.getvalue()



def _configured_officer_credentials() -> tuple[str, str]:
    """Load officer login credentials from environment or Streamlit secrets."""
    username = os.environ.get("PMAY_OFFICER_USERNAME", "").strip()
    password = os.environ.get("PMAY_OFFICER_PASSWORD", "").strip()
    if username and password:
        return username, password
    try:
        secrets = st.secrets
        username = str(secrets.get("pmay_officer_username", "") or "").strip()
        password = str(secrets.get("pmay_officer_password", "") or "").strip()
    except Exception:
        pass
    return username, password


def _render_access_landing() -> None:
    """Public landing page; officer pages remain gated behind credentials."""
    st.markdown("""
    <div style="background:linear-gradient(115deg,#102b46,#174768 68%,#17664f);
      color:#fff;padding:24px 28px;border-bottom:4px solid #f59e0b;border-radius:14px;margin:12px 0 20px;">
      <div style="font-size:12px;letter-spacing:2px;color:#fbd38d;font-weight:800;">NMRDA • NAGPUR • PMAY 2.0 BLC</div>
      <div style="font-size:28px;font-weight:850;margin:8px 0;">Application, Approval & Progress Status</div>
      <div style="font-size:14px;color:#d9e8f2;">Choose your access mode</div>
    </div>
    """, unsafe_allow_html=True)
    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("🔐 Officer Login")
        st.caption("Authorized officers only. Login is required for dashboard, NOC, mapping, geo-tagging, payment and reports.")
        configured_user, configured_password = _configured_officer_credentials()
        if not configured_user or not configured_password:
            st.error("Officer login is not configured. Set PMAY_OFFICER_USERNAME and PMAY_OFFICER_PASSWORD in Windows environment variables, or configure pmay_officer_username and pmay_officer_password in .streamlit/secrets.toml. No default credentials are provided.")
        with st.form("pmay_officer_login_form", clear_on_submit=False):
            username_input = st.text_input("Username", key="pmay_officer_login_username")
            password_input = st.text_input("Password", type="password", key="pmay_officer_login_password")
            submitted = st.form_submit_button("Login", type="primary", use_container_width=True)
        if submitted:
            if configured_user and configured_password and hmac.compare_digest(username_input.strip().encode("utf-8"), configured_user.encode("utf-8")) and hmac.compare_digest(password_input.encode("utf-8"), configured_password.encode("utf-8")):
                st.session_state["pmay_officer_authenticated"] = True
                st.session_state["pmay_access_mode"] = "officer"
                st.session_state["pmay_officer_username"] = configured_user
                st.rerun()
            else:
                st.error("Invalid username or password.")
    with right:
        st.subheader("👥 Citizen Services")
        st.caption("Citizens can check their own application status without officer login. Administrative dashboard and internal reports remain unavailable.")
        if st.button("Open Citizen Application Status", key="pmay_public_citizen_mode", use_container_width=True):
            st.session_state["pmay_access_mode"] = "citizen"
            st.session_state["pmay_officer_authenticated"] = False
            st.rerun()


# First launch must show the access landing page. The citizen lookup is public;
# every administrative page is gated by the officer authentication session.
# Initialize language before the access-mode branch: public Citizen mode skips
# the officer sidebar (where the language selector normally assigns `lang`).
lang = st.session_state.get("pmay_language", "English")
_access_mode = st.session_state.get("pmay_access_mode", "")
_officer_authenticated = bool(st.session_state.get("pmay_officer_authenticated", False))

if _access_mode == "citizen" and not _officer_authenticated:
    page_key = "citizen"
    page = "Citizen Status Lookup"
    if st.button("← Back to Access Selection", key="pmay_citizen_back_to_landing"):
        st.session_state["pmay_access_mode"] = ""
        st.session_state["pmay_officer_authenticated"] = False
        st.rerun()
else:
    if not _officer_authenticated:
        _render_access_landing()
        st.stop()

    with st.sidebar:
        st.markdown("""
        <div class="sidebar-brand">
          <span class="brand-mark">⌂</span><span class="brand-name">PMAY 2.0</span>
          <div class="brand-sub">NMRDA • NAGPUR</div>
        </div>
        """, unsafe_allow_html=True)
        if st.session_state.get("main_navigation") not in PAGE_KEYS:
            st.session_state["main_navigation"] = "overview"
        lang = st.selectbox("Language / भाषा", options=["English", "मराठी"], key="pmay_language")
        page_key = st.radio(
            tr("Menu", "मेन्यू"), PAGE_KEYS,
            format_func=lambda k: PAGE_LABELS[k][1] if lang == "मराठी" else PAGE_LABELS[k][0],
            label_visibility="visible", key="main_navigation"
        )
        page = {
            "overview": "Overview Dashboard",
            "taluka": "Taluka-wise Progress",
            "noc": "NOC Tracking",
            "import": "Excel Auto Import",
            "geo": "Geo-tagging Monitoring",
            "financial": "Financial Monitoring",
            "downloads": "Data Downloads",
            "pdf_reports": "Officer PDF Reports / Print",
            "citizen": "Citizen Status Lookup",
        }[page_key]
        st.divider()
        st.caption(f"Signed in: {st.session_state.get('pmay_officer_username', 'Officer')}")
        if st.button("Logout", key="pmay_officer_logout", use_container_width=True):
            for auth_key in ("pmay_officer_authenticated", "pmay_officer_username", "pmay_access_mode"):
                st.session_state.pop(auth_key, None)
            st.rerun()
        st.caption(tr("NMRDA • NAGPUR", "NMRDA • नागपूर"))
        st.caption(tr("PMAY 2.0 BLC", "PMAY 2.0 BLC"))

if page != "Overview Dashboard":
    st.markdown("""
    <div style="background:#102b46;color:#fff;padding:13px 20px;border-bottom:4px solid #f59e0b;margin:0 0 16px;border-radius:5px;">
      <div style="font-size:22px;font-weight:800;line-height:1.2;">PMAY 2.0</div>
      <div style="font-size:10px;letter-spacing:.3px;color:#d9e8f2;margin-top:4px;">NAGPUR METROPOLITAN REGION DEVELOPMENT AUTHORITY • NMRDA NAGPUR</div>
    </div>
    """, unsafe_allow_html=True)

if page == "Overview Dashboard":
    # Keep the Executive Dashboard focused on PMAY application, geo-tag and
    # financial status. NOC figures and editing are available only on the
    # dedicated NOC Tracking page in the sidebar.
    quick1, quick2 = st.columns([1, 1])
    with quick1:
        st.button(tr("Open Taluka-wise Progress", "तालुकानिहाय प्रगती उघडा"), use_container_width=True,
                  key="overview_open_taluka", on_click=_set_main_navigation, args=("taluka",))
    with quick2:
        if st.button(tr("Compare All Talukas", "सर्व तालुक्यांची तुलना करा"), use_container_width=True, key="overview_compare_taluka"):
            _show_taluka_comparison()
    # The website overview uses the same report template as the officer PDF.
    # This keeps the layout, labels, progress bars and financial summary in sync.
    dashboard_html = _cached_executive_dashboard_html(
        str(DB_PATH), str(ROOT), _db_cache_signature(),
        st.session_state.get("pmay_language", "English"),
    )
    components.html(dashboard_html, height=840, scrolling=False)

elif page == "Taluka-wise Progress":
    # Single location control panel: daily GPS upload and one-time DPR baseline.
    st.subheader(tr("Taluka & Village Data Update", "तालुका व गाव माहिती अद्ययावत करा"))
    st.caption(tr(
        "Use this panel for all Taluka/Village updates. Upload the latest GPS Village Excel here each day; the DPR 1–6 baseline is a one-time starting reference.",
        "तालुका/गाव अद्ययावत करण्यासाठी हेच एक पॅनल वापरा. दररोज नवीनतम GPS Village Excel येथे अपलोड करा; DPR १–६ माहिती ही एकदाच प्रारंभिक आधारासाठी आहे."
    ))
    with st.container():
        with st.expander(tr("1. One-time Initial Taluka/Village Data — DPR 1 to DPR 6", "१. एकदाची प्रारंभिक तालुका/गाव माहिती — DPR १ ते ६"), expanded=False):
            render_dpr_baseline_section(st, ROOT)
        with st.expander(tr("2. Daily GPS Village Excel Upload", "२. दररोज GPS Village Excel अपलोड"), expanded=True):
            render_gps_daily_update_page(st, ROOT)
        # The beneficiary register renderer owns its own expander. Do not wrap
        # it in another expander: Streamlit does not support nested expanders.
        render_taluka_village_beneficiary_upload(st, ROOT)

    st.divider()
    st.subheader(tr("Taluka-wise Progress — Verified Applications Only", "तालुकानिहाय प्रगती — फक्त पडताळलेले अर्ज"))
    st.caption(tr(
        "All application totals, mapped/unmapped counts, village counts, comparisons and progress percentages include only applications whose current resolved status is Verified. Rejected, Withdrawn, Pending, Not Verified and other statuses are excluded.",
        "सर्व अर्ज संख्या, मॅप/नॉन-मॅप संख्या, गावनिहाय संख्या, तुलना व प्रगती टक्केवारीमध्ये सध्याची निश्चित स्थिती Verified असलेले अर्जच समाविष्ट आहेत. Rejected, Withdrawn, Pending, Not Verified व इतर स्थिती वगळल्या आहेत."
    ))
    with st.spinner(tr("Preparing verified Taluka-wise progress…", "पडताळलेल्या अर्जांची तालुकानिहाय प्रगती तयार होत आहे…")):
        taluka_data = _get_taluka_dashboard()
    taluka_summary = taluka_data["summary"]
    mapping = taluka_data["mapping"]
    mapped_pct = (mapping["mapped_applications"] / mapping["applications"] * 100) if mapping["applications"] else 0.0
    m1, m2, m3, m4 = st.columns(4)
    m1.metric(tr("Verified Applications", "पडताळलेले अर्ज"), _fmt_count(mapping["verified_applications"]))
    m2.metric(tr("Taluka Mapped", "तालुका मॅप झालेले"), _fmt_count(mapping["taluka_mapped_applications"]))
    m3.metric(tr("Village Mapped", "गाव मॅप झालेले"), _fmt_count(mapping["village_mapped_applications"]))
    m4.metric(tr("Complete Taluka + Village", "पूर्ण तालुका + गाव मॅपिंग"), f"{_fmt_count(mapping['mapped_applications'])} · {mapped_pct:.1f}%")
    with st.expander(tr("Verification, DPR, Geo-tagging & Payment Follow-up Queues", "पडताळणी, DPR, जिओ-टॅगिंग व पेमेंट प्रलंबित यादी"), expanded=True):
        workflow_data = _cached_application_workflow(str(DB_PATH), _db_cache_signature())
        _render_application_workflow_queues(workflow_data, "Taluka_Village")
    with st.expander(tr("Taluka-wise Clickable Operational Mapping & Payment Matrix", "तालुकानिहाय क्लिक करण्यायोग्य मॅपिंग व पेमेंट आढावा"), expanded=True):
        _render_taluka_operational_followup("all", "taluka_ops")
    if mapping["unmapped_applications"]:
        st.warning(tr(
            f"{mapping['unmapped_applications']:,} of {mapping['verified_applications']:,} Verified applications do not yet have both Taluka and Village. Use the GPS upload panel above to review and update them.",
            f"{mapping['verified_applications']:,} पैकी {mapping['unmapped_applications']:,} पडताळलेल्या अर्जांमध्ये तालुका व गाव दोन्ही अद्याप उपलब्ध नाहीत. अद्ययावत करण्यासाठी वरील GPS अपलोड पॅनल वापरा."
        ))
    st.caption(tr(
        f"This page reports only currently Verified applications. DPR linked: {mapping['dpr_mapped']:,}/{mapping['dpr_records']:,}; application geo-tagged: {mapping['application_geo_mapped']:,}/{mapping['application_geo_records']:,}; construction-stage events: {mapping['stage_events']:,} across {mapping['stage_mapped']:,} Verified applications.",
        f"या पानावरील मोजणीमध्ये सध्या Verified असलेले अर्जच समाविष्ट आहेत. DPR जोडलेले: {mapping['dpr_mapped']:,}/{mapping['dpr_records']:,}; अर्ज जिओ-टॅग: {mapping['application_geo_mapped']:,}/{mapping['application_geo_records']:,}; बांधकाम टप्पा नोंदी: {mapping['stage_events']:,}, {mapping['stage_mapped']:,} Verified अर्जांशी संबंधित."
    ))
    action_left, action_right = st.columns([1, 2])
    with action_left:
        if st.button(tr("Compare Talukas", "तालुक्यांची तुलना"), type="primary", use_container_width=True, key="taluka_page_compare"):
            _show_taluka_comparison()
    with action_right:
        st.caption(tr("Comparison and details use the same Verified-only application scope. Payment-source statuses remain separate from PMAY application verification status.", "तुलना व तपशील यामध्येही फक्त Verified अर्ज आहेत. पेमेंट स्रोतांची स्थिती PMAY अर्ज पडताळणी स्थितीपासून स्वतंत्र आहे."))

    st.markdown(f"### {tr('Click a taluka to open details', 'तपशील पाहण्यासाठी तालुक्यावर क्लिक करा')}")
    cards = taluka_summary.sort_values(["Taluka"], key=lambda col: col.eq("Not Mapped"))
    card_columns = st.columns(3)
    for index, record in cards.iterrows():
        taluka_name = str(record["Taluka"])
        with card_columns[index % 3]:
            with st.container(border=True):
                st.markdown(f"#### {taluka_name}")
                st.metric(tr("Verified Applications", "पडताळलेले अर्ज"), _fmt_count(record["Applications"]))
                st.caption(tr(
                    f"Taluka mapped {int(record['Taluka Mapped Applications']):,} · Village mapped {int(record['Village Mapped Applications']):,} · Complete {int(record['Complete Location Mapped']):,}",
                    f"तालुका मॅप {int(record['Taluka Mapped Applications']):,} · गाव मॅप {int(record['Village Mapped Applications']):,} · पूर्ण {int(record['Complete Location Mapped']):,}"
                ))
                st.caption(tr(
                    f"Location coverage {float(record['Location Coverage %']):.1f}% · DPR {float(record['DPR Coverage %']):.1f}% · Geo {float(record['Geo Coverage %']):.1f}%",
                    f"स्थान समावेश {float(record['Location Coverage %']):.1f}% · DPR {float(record['DPR Coverage %']):.1f}% · Geo {float(record['Geo Coverage %']):.1f}%"
                ))
                st.caption(tr(
                    f"DPR {int(record['DPR Beneficiaries']):,} · Geo {int(record['Application Geo-tagged']):,} · Stages {int(record['Construction Stage Apps']):,}",
                    f"DPR {int(record['DPR Beneficiaries']):,} · Geo {int(record['Application Geo-tagged']):,} · टप्पे {int(record['Construction Stage Apps']):,}"
                ))
                slug = re.sub(r"[^a-z0-9]+", "_", taluka_name.casefold()).strip("_")
                if st.button(tr("Open full details", "संपूर्ण तपशील उघडा"), key=f"open_taluka_{slug}", use_container_width=True):
                    _show_taluka_detail(taluka_name)

    st.markdown(f"### {tr('Taluka comparison overview', 'तालुकानिहाय तुलनात्मक आढावा')}")
    short_cols = ["Taluka", "Applications", "Taluka Mapped Applications", "Village Mapped Applications", "Complete Location Mapped", "Location Coverage %", "DPR Beneficiaries", "Application Geo-tagged", "Villages Mapped", "Construction Stage Apps", "Payment Sheet Rows"]
    st.dataframe(taluka_summary[short_cols], use_container_width=True, hide_index=True)
    st.caption(tr("All counts in this section are Verified PMAY applications only. Unallocated aggregate fund receipts are not distributed across talukas. Payment Sheet/CPSMS figures are shown separately from application-status counts.", "या विभागातील सर्व संख्या फक्त Verified PMAY अर्जांच्या आहेत. तालुकानिहाय वाटप नसलेली एकत्रित निधी प्राप्ती विभागली जात नाही. Payment Sheet/CPSMS आकडे अर्ज-स्थितीच्या मोजणीपासून स्वतंत्र दाखवले आहेत."))

    render_taluka_village_beneficiary_reports(st, ROOT)

elif page == "NOC Tracking":
    st.markdown("### " + tr("Individual NOC Register — Applicants & Beneficiaries", "वैयक्तिक NOC नोंदवही — अर्जदार व लाभार्थी"))
    st.caption(tr(
        "One NOC record per Application Number. Applicant and beneficiary records sharing the same Application Number are combined into one row to prevent double counting. NOC status is separate from PMAY application status.",
        "प्रत्येक Application Number साठी एकच NOC नोंद. अर्जदार व लाभार्थी यांचा Application Number समान असल्यास दुहेरी मोजणी टाळण्यासाठी एकच नोंद ठेवली जाते. NOC स्थिती ही PMAY अर्ज स्थितीपासून स्वतंत्र आहे."
    ))

    noc_records = _cached_noc_records(str(DB_PATH), _db_cache_signature())
    total_noc = int(noc_records["application_no"].nunique()) if not noc_records.empty else 0
    received_noc = int((noc_records["noc_status"] == "Received").sum()) if not noc_records.empty else 0
    pending_noc = int((noc_records["noc_status"] == "Pending").sum()) if not noc_records.empty else 0
    beneficiary_records = int(noc_records["record_type"].isin(["Applicant + Beneficiary", "Beneficiary"]).sum()) if not noc_records.empty else 0
    applicant_only = int((noc_records["record_type"] == "Applicant").sum()) if not noc_records.empty else 0
    pct = (received_noc / total_noc * 100) if total_noc else 0.0
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric(tr("Unique Application Numbers", "एकूण अर्ज क्रमांक"), f"{total_noc:,}")
    k2.metric(tr("NOC Received", "NOC प्राप्त"), f"{received_noc:,}")
    k3.metric(tr("NOC Pending", "NOC प्रलंबित"), f"{pending_noc:,}")
    k4.metric(tr("Beneficiary-linked", "लाभार्थी जोडलेले"), f"{beneficiary_records:,}")
    k5.metric(tr("Received %", "प्राप्त टक्केवारी"), f"{pct:.1f}%")
    st.progress(pct / 100 if total_noc else 0)
    # The NOC register has a single edit surface (Mark Individual NOC). Do not
    # leave a second persistent "Opened application list" panel under the KPIs.
    st.session_state.pop("noc_kpi_click_filter", None)
    save_notice = st.session_state.pop("noc_save_result_notice", None)
    if save_notice:
        st.success(save_notice)
    if PAYMENT_SHEET_NOC_SYNC.get("exact_matched_applications", 0):
        st.info(tr(
            f"Payment Sheet sync: {PAYMENT_SHEET_NOC_SYNC['exact_matched_applications']:,} exact Master-matched applications are treated as NOC Received. First installment evidence: {PAYMENT_SHEET_NOC_SYNC['first_installment_paid']:,} full ₹1 lakh, {PAYMENT_SHEET_NOC_SYNC['first_installment_partial']:,} partial, {PAYMENT_SHEET_NOC_SYNC['first_installment_unpaid']:,} with no amount. Identity review: {PAYMENT_SHEET_NOC_SYNC['identity_review_rows']:,}; unmatched: {PAYMENT_SHEET_NOC_SYNC['unmatched_rows']:,}; reused code: {PAYMENT_SHEET_NOC_SYNC['reused_code_rows']:,} — these are not auto-marked.",
            f"पेमेंट शीट समक्रमण: {PAYMENT_SHEET_NOC_SYNC['exact_matched_applications']:,} अचूक Master-जुळलेले अर्ज NOC Received मानले आहेत. पहिला हप्ता पुरावा: {PAYMENT_SHEET_NOC_SYNC['first_installment_paid']:,} पूर्ण ₹१ लाख, {PAYMENT_SHEET_NOC_SYNC['first_installment_partial']:,} अंशतः, {PAYMENT_SHEET_NOC_SYNC['first_installment_unpaid']:,} रक्कम नसलेले. Identity review: {PAYMENT_SHEET_NOC_SYNC['identity_review_rows']:,}; न जुळलेले: {PAYMENT_SHEET_NOC_SYNC['unmatched_rows']:,}; reused code: {PAYMENT_SHEET_NOC_SYNC['reused_code_rows']:,} — या नोंदी आपोआप Received केलेल्या नाहीत."
        ))
    st.caption(tr(
        f"Applicant-only records: {applicant_only:,}. Every application currently defaults to Pending until a received NOC is explicitly marked or imported by Application Number.",
        f"फक्त अर्जदार नोंदी: {applicant_only:,}. Application Number नुसार NOC प्राप्त असल्याची स्पष्ट नोंद किंवा आयात होईपर्यंत प्रत्येक अर्जाची स्थिती Pending राहते."
    ))

    tab_mark, tab_reports, tab_import = st.tabs([
        tr("Mark Individual NOC", "प्रत्येक NOC नोंदवा"),
        tr("Taluka / Village / GP / DPR Reports", "तालुका / गाव / ग्रामपंचायत / DPR अहवाल"),
        tr("Bulk Excel Update", "एकत्रित Excel अद्ययावत"),
    ])

    with tab_mark:
        st.markdown("#### " + tr("Simple NOC Entry", "सोप्या पद्धतीने NOC नोंदवा"))
        st.caption(tr(
            "Search one applicant, select Received or Pending, and save. The application details and Gram Panchayat are filled from the register. Reference number and remarks are optional.",
            "एक अर्जदार शोधा, Received किंवा Pending निवडा आणि जतन करा. अर्जाचा तपशील व ग्रामपंचायत नोंदवहीतून आपोआप भरली जाते. संदर्भ क्रमांक व शेरा ऐच्छिक आहेत."
        ))

        # Keep the common action surface short: search + status filter first;
        # less-used geography/DPR filters remain available only on demand.
        search_col, status_col = st.columns([3, 1])
        search_text = search_col.text_input(
            tr("Search Application Number / Applicant Name", "अर्ज क्रमांक / अर्जदाराचे नाव शोधा"),
            key="noc_simple_search",
            placeholder=tr("Enter application number or name", "अर्ज क्रमांक किंवा नाव टाका"),
        )
        status_filter = status_col.selectbox(
            tr("Show NOC Records", "NOC नोंदी दाखवा"),
            ["Pending", "Received", "All Statuses"],
            index=0,
            key="noc_simple_status_filter",
        )

        filtered = noc_records.copy()
        if search_text.strip():
            pat = re.escape(search_text.strip())
            filtered = filtered[
                filtered["application_no"].astype(str).str.contains(pat, case=False, regex=True)
                | filtered["applicant_name"].astype(str).str.contains(pat, case=False, regex=True)
            ]
        if status_filter != "All Statuses":
            filtered = filtered[filtered["noc_status"].eq(status_filter)]

        with st.expander(tr("Additional filters (optional)", "अतिरिक्त फिल्टर (ऐच्छिक)"), expanded=False):
            filter_cols = st.columns(4)
            taluka_values = sorted(v for v in noc_records["taluka"].dropna().astype(str).unique() if v)
            chosen_taluka = filter_cols[0].selectbox(
                tr("Taluka", "तालुका"), ["All Talukas"] + taluka_values, key="noc_simple_taluka"
            )
            if chosen_taluka == "All Talukas":
                village_source = noc_records
            else:
                village_source = noc_records[noc_records["taluka"].eq(chosen_taluka)]
                filtered = filtered[filtered["taluka"].eq(chosen_taluka)]
            village_values = sorted(v for v in village_source["village"].dropna().astype(str).unique() if v)
            chosen_village = filter_cols[1].selectbox(
                tr("Village", "गाव"), ["All Villages"] + village_values, key="noc_simple_village"
            )
            chosen_dpr = filter_cols[2].selectbox(
                tr("DPR", "DPR"), ["All DPRs"] + [f"DPR-{i}" for i in range(1, 9)] + ["Not in DPR"],
                key="noc_simple_dpr",
            )
            chosen_role = filter_cols[3].selectbox(
                tr("Record Type", "नोंद प्रकार"),
                ["All Types", "Applicant", "Beneficiary", "Applicant + Beneficiary"],
                key="noc_simple_record_type",
            )
            if chosen_village != "All Villages":
                filtered = filtered[filtered["village"].eq(chosen_village)]
            if chosen_dpr != "All DPRs":
                if chosen_dpr == "Not in DPR":
                    filtered = filtered[filtered["dpr_list"].eq("Not in DPR")]
                else:
                    filtered = filtered[filtered["dpr_list"].astype(str).str.split(", ").apply(lambda items: chosen_dpr in items)]
            if chosen_role != "All Types":
                filtered = filtered[filtered["record_type"].eq(chosen_role)]

        st.caption(tr(
            f"{len(filtered):,} matching unique application(s). Rejected and Withdrawn applications are excluded from NOC entry.",
            f"{len(filtered):,} जुळलेले स्वतंत्र अर्ज. Rejected आणि Withdrawn अर्ज NOC नोंदीतून वगळले आहेत."
        ))

        if filtered.empty:
            st.info(tr("No matching application found. Change the search or filters.", "जुळणारा अर्ज सापडला नाही. शोध किंवा फिल्टर बदला."))
        else:
            options = filtered["application_no"].astype(str).tolist()
            # Set a valid selection before the selectbox is instantiated.
            prior_selection = st.session_state.get("noc_simple_selected_application")
            if prior_selection not in options:
                st.session_state["noc_simple_selected_application"] = options[0]
            app_labels = {
                str(row.application_no): f"{row.application_no}  —  {str(row.applicant_name or '').strip()}"
                for row in filtered.itertuples(index=False)
            }
            selected_app = st.selectbox(
                tr("Select Applicant / Beneficiary", "अर्जदार / लाभार्थी निवडा"),
                options=options,
                format_func=lambda value: app_labels.get(str(value), str(value)),
                key="noc_simple_selected_application",
            )
            selected_rows = filtered[filtered["application_no"].astype(str).eq(str(selected_app))]
            selected = selected_rows.iloc[0]

            summary_cols = st.columns(4)
            summary_cols[0].metric(tr("PMAY Status", "PMAY स्थिती"), str(selected.get("application_status", "")))
            summary_cols[1].metric(tr("Current NOC", "सध्याची NOC स्थिती"), str(selected.get("noc_status", "Pending")))
            summary_cols[2].metric(tr("Taluka / Village", "तालुका / गाव"), f"{selected.get('taluka', '')} / {selected.get('village', '')}")
            summary_cols[3].metric(tr("DPR", "DPR"), str(selected.get("dpr_list", "")))

            revision = int(st.session_state.get("noc_simple_revision", 0))
            app_key = hashlib.sha1(str(selected_app).encode("utf-8")).hexdigest()[:12]
            status_key = f"noc_simple_status_{app_key}_{revision}"
            current_status = str(selected.get("noc_status", "Pending"))
            status_index = 1 if current_status == "Received" else 0
            chosen_status = st.radio(
                tr("Mark NOC Status", "NOC स्थिती नोंदवा"),
                ["Pending", "Received"],
                index=status_index,
                horizontal=True,
                key=status_key,
            )
            if chosen_status == "Received":
                st.success(tr("NOC Received — received date will default to today.", "NOC प्राप्त — प्राप्त दिनांक आजचा आपोआप घेतला जाईल."))
                existing_date = pd.to_datetime(selected.get("received_date", ""), errors="coerce")
                default_received_date = existing_date.date() if not pd.isna(existing_date) else date.today()
                received_date_value = st.date_input(
                    tr("NOC Received Date", "NOC प्राप्त दिनांक"),
                    value=default_received_date,
                    key=f"noc_simple_received_date_{app_key}_{revision}",
                )
                received_date = received_date_value.isoformat()
            else:
                st.warning(tr("NOC Pending — received date will be cleared when saved.", "NOC प्रलंबित — जतन करताना प्राप्त दिनांक रिकामा केला जाईल."))
                received_date = ""

            with st.expander(tr("Optional details (reference, Gram Panchayat, remarks)", "ऐच्छिक तपशील (संदर्भ, ग्रामपंचायत, शेरा)"), expanded=False):
                gp_value = st.text_input(
                    tr("Gram Panchayat", "ग्रामपंचायत"),
                    value=str(selected.get("gram_panchayat", "") or ""),
                    key=f"noc_simple_gp_{app_key}_{revision}",
                )
                reference_value = st.text_input(
                    tr("NOC Reference Number (optional)", "NOC संदर्भ क्रमांक (ऐच्छिक)"),
                    value=str(selected.get("reference_no", "") or ""),
                    key=f"noc_simple_reference_{app_key}_{revision}",
                )
                remarks_value = st.text_area(
                    tr("Remarks (optional)", "शेरा (ऐच्छिक)"),
                    value=str(selected.get("remarks", "") or ""),
                    key=f"noc_simple_remarks_{app_key}_{revision}",
                    height=70,
                )

            officer_name = os.environ.get("PMAY_PII_ACCESS_USER", "OFFICER") or "OFFICER"
            st.caption(tr(f"Saved under operator: {officer_name}", f"नोंद करणारे अधिकारी: {officer_name}"))
            if st.button(tr("Save NOC Entry", "NOC नोंद जतन करा"), type="primary", key=f"save_simple_noc_{app_key}", use_container_width=True):
                payload = [{
                    "application_no": str(selected_app).strip(),
                    "noc_status": chosen_status,
                    "received_date": received_date,
                    "gram_panchayat": gp_value,
                    "reference_no": reference_value,
                    "remarks": remarks_value,
                }]
                result = update_noc_records(DB_PATH, payload, officer_name)
                saved_records = get_noc_records(DB_PATH)
                saved_row = saved_records.loc[saved_records["application_no"].astype(str).eq(str(selected_app))]
                if saved_row.empty:
                    st.error(tr("The application could not be read back after saving. Please retry.", "जतन केल्यानंतर अर्जाची नोंद पुन्हा वाचता आली नाही. कृपया पुन्हा प्रयत्न करा."))
                else:
                    saved = saved_row.iloc[0]
                    expected_date = received_date if chosen_status == "Received" else ""
                    persisted = (
                        str(saved.get("noc_status", "")) == chosen_status
                        and str(saved.get("received_date", "") or "") == expected_date
                        and str(saved.get("gram_panchayat", "") or "") == str(gp_value or "")
                        and str(saved.get("reference_no", "") or "") == str(reference_value or "")
                        and str(saved.get("remarks", "") or "") == str(remarks_value or "")
                    )
                    if result["errors"]:
                        st.error("\n".join(result["errors"][:10]))
                    elif not persisted:
                        st.error(tr("NOC save verification failed. The database values did not match the requested entry.", "NOC नोंद जतन पडताळणी अयशस्वी. डेटाबेसमधील मूल्ये नोंदीशी जुळत नाहीत."))
                    else:
                        st.session_state["noc_save_result_notice"] = tr(
                            f"NOC entry saved and verified: {selected_app} — {chosen_status}.",
                            f"NOC नोंद जतन व पडताळली: {selected_app} — {chosen_status}."
                        )
                        for cached_fn in (_cached_noc_records, _cached_operational_data,
                                          _cached_installment_records, _cached_application_workflow,
                                          _cached_operational_pdf):
                            try:
                                cached_fn.clear()
                            except Exception:
                                pass
                        # Incrementing a separate revision creates fresh widget keys
                        # after rerun without mutating any already-instantiated widget state.
                        st.session_state["noc_simple_revision"] = revision + 1
                        st.rerun()

    with tab_reports:
        report_taluka, report_village, report_gp, report_dpr, report_records = st.tabs([
            tr("Taluka-wise", "तालुकानिहाय"), tr("Village-wise", "गावनिहाय"), tr("Gram Panchayat-wise", "ग्रामपंचायतनिहाय"), tr("DPR-wise", "DPR निहाय"), tr("Application Lists", "अर्ज यादी"),
        ])
        taluka_report = build_noc_summary(noc_records, "Taluka")
        village_report = build_noc_summary(noc_records, "Village")
        gp_report = build_noc_summary(noc_records, "Gram Panchayat")
        dpr_report = build_noc_summary(noc_records, "DPR")
        role_report = build_noc_summary(noc_records, "Record Type")
        with report_taluka:
            st.caption(tr("Click any Received or red Pending count to open the exact Application Number list. Select an application below to edit its NOC status.",
                          "Received किंवा लाल Pending आकड्यावर क्लिक केल्यास संबंधित Application Number यादी उघडेल. खाली अर्ज निवडून NOC स्थिती बदलता येईल."))
            head = st.columns([2.0, 1.0, 1.0, 1.0, 1.0])
            for col, label in zip(head, ["Taluka", "Total", "Received", "Pending", "Received %"]):
                col.markdown(f"**{tr(label, label)}**")
            for row_index, row in taluka_report.iterrows():
                taluka_name = str(row["Taluka"])
                cols = st.columns([2.0, 1.0, 1.0, 1.0, 1.0])
                cols[0].write(taluka_name)
                cols[1].write(f"{int(row['Total Records']):,}")
                if cols[2].button(f"🟢 {int(row['NOC Received']):,}", type="primary", key=f"noc_taluka_received_{row_index}", use_container_width=True):
                    st.session_state["noc_taluka_click_filter"] = {"status": "Received", "taluka": taluka_name}
                if cols[3].button(f"🔴 {int(row['NOC Pending']):,}", type="primary", key=f"noc_taluka_pending_{row_index}", use_container_width=True):
                    st.session_state["noc_taluka_click_filter"] = {"status": "Pending", "taluka": taluka_name}
                cols[4].write(f"{float(row['Received %']):.1f}%")
            st.download_button(tr("Download Taluka-wise NOC Excel", "तालुकानिहाय NOC Excel डाउनलोड"), export_excel(taluka_report, "Taluka NOC"), "PMAY_NOC_Taluka_Wise.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="noc_taluka_xlsx")
            _render_noc_application_drilldown(noc_records, st.session_state.get("noc_taluka_click_filter"), "noc_taluka_drill")
        with report_village:
            st.dataframe(village_report, use_container_width=True, hide_index=True)
            st.download_button(tr("Download Village-wise NOC Excel", "गावनिहाय NOC Excel डाउनलोड"), export_excel(village_report, "Village NOC"), "PMAY_NOC_Village_Wise.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="noc_village_xlsx")
        with report_gp:
            st.dataframe(gp_report, use_container_width=True, hide_index=True, height=460)
            st.download_button(tr("Download Gram Panchayat-wise NOC Excel", "ग्रामपंचायतनिहाय NOC Excel डाउनलोड"), export_excel(gp_report, "GP NOC"), "PMAY_NOC_Gram_Panchayat_Wise.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="noc_gp_xlsx")
        with report_dpr:
            st.dataframe(dpr_report, use_container_width=True, hide_index=True)
            st.download_button(tr("Download DPR-wise NOC Excel", "DPR निहाय NOC Excel डाउनलोड"), export_excel(dpr_report, "DPR NOC"), "PMAY_NOC_DPR_Wise.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="noc_dpr_xlsx")
            st.dataframe(role_report, use_container_width=True, hide_index=True)
        with report_records:
            list_status = st.selectbox(tr("Application list status", "अर्ज यादीची स्थिती"), ["Pending", "Received", "All"], key="noc_report_list_status")
            list_taluka = st.selectbox(tr("Application list taluka", "अर्ज यादी तालुका"), ["All Talukas"] + sorted(noc_records["taluka"].dropna().astype(str).unique().tolist()), key="noc_report_list_taluka")
            list_villages = sorted(noc_records.loc[noc_records["taluka"].eq(list_taluka), "village"].dropna().astype(str).unique().tolist()) if list_taluka != "All Talukas" else sorted(noc_records["village"].dropna().astype(str).unique().tolist())
            list_village = st.selectbox(tr("Application list village", "अर्ज यादी गाव"), ["All Villages"] + list_villages, key="noc_report_list_village")
            gp_source = noc_records if list_taluka == "All Talukas" else noc_records[noc_records["taluka"].eq(list_taluka)]
            if list_village != "All Villages":
                gp_source = gp_source[gp_source["village"].eq(list_village)]
            list_gp_values = sorted(v for v in gp_source["gram_panchayat"].dropna().astype(str).unique().tolist() if v)
            list_gp = st.selectbox(tr("Application list Gram Panchayat", "अर्ज यादी ग्रामपंचायत"), ["All Gram Panchayats"] + list_gp_values, key="noc_report_list_gp")
            app_list = noc_records.copy()
            if list_status != "All":
                app_list = app_list[app_list["noc_status"] == list_status]
            if list_taluka != "All Talukas":
                app_list = app_list[app_list["taluka"] == list_taluka]
            if list_village != "All Villages":
                app_list = app_list[app_list["village"] == list_village]
            if list_gp != "All Gram Panchayats":
                app_list = app_list[app_list["gram_panchayat"] == list_gp]
            cols = ["application_no", "applicant_name", "record_type", "taluka", "village", "gram_panchayat", "dpr_list", "application_status", "noc_status", "received_date", "reference_no", "remarks"]
            st.caption(tr(f"Applications shown: {len(app_list):,}. Select Pending or Received to see the corresponding individual applications.", f"दाखविलेले अर्ज: {len(app_list):,}. संबंधित वैयक्तिक अर्ज पाहण्यासाठी Pending किंवा Received निवडा."))
            st.dataframe(app_list[cols], use_container_width=True, hide_index=True, height=480)
            st.download_button(tr("Download filtered application list", "फिल्टर केलेली अर्ज यादी डाउनलोड"), export_excel(app_list[cols], "NOC Applications"), "PMAY_NOC_Application_List.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="noc_application_list_xlsx")
        full_template = make_noc_template(noc_records)
        st.download_button(tr("Download full NOC register / offline update template", "संपूर्ण NOC नोंदवही / ऑफलाइन अद्ययावत नमुना डाउनलोड"), export_excel(full_template, "NOC Register"), "PMAY_NOC_Individual_Register_Template.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="noc_full_register_template")

    with tab_import:
        st.markdown("#### " + tr("Bulk mark NOC received / pending by Application Number", "Application Number नुसार NOC प्राप्त / प्रलंबित एकत्रित नोंदवा"))
        st.info(tr("The uploaded file must contain individual Application Number and NOC Status columns. Aggregate PDF totals cannot mark individual applicants as Received because they do not identify the Application Numbers.", "अपलोड केलेल्या फाइलमध्ये प्रत्येक अर्जाचा Application Number व NOC Status असणे आवश्यक आहे. एकत्रित PDF आकडे Application Number देत नसल्यामुळे त्यावरून वैयक्तिक अर्जदाराला Received म्हणून नोंदवता येत नाही."))
        st.download_button(tr("Download blank NOC update template", "रिकामा NOC अद्ययावत नमुना डाउनलोड"), export_excel(make_noc_template(noc_records.assign(noc_status="Pending", received_date="", reference_no="", remarks="")), "NOC Update"), "PMAY_NOC_Update_Template.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="noc_blank_template")
        noc_upload = st.file_uploader(tr("Upload individual NOC status Excel / CSV", "वैयक्तिक NOC स्थिती Excel / CSV अपलोड करा"), type=["xlsx", "xls", "csv"], key="noc_status_upload")
        if noc_upload is not None:
            try:
                if noc_upload.name.casefold().endswith(".csv"):
                    uploaded_df = pd.read_csv(io.BytesIO(noc_upload.getvalue()), dtype=str).fillna("")
                else:
                    uploaded_df = pd.read_excel(io.BytesIO(noc_upload.getvalue()), dtype=str).fillna("")
                st.dataframe(uploaded_df.head(20), use_container_width=True, hide_index=True)
                if st.button(tr("Import NOC statuses", "NOC स्थिती आयात करा"), type="primary", key="import_noc_statuses"):
                    result = import_noc_status_dataframe(DB_PATH, uploaded_df, officer_name if 'officer_name' in locals() else "OFFICER")
                    st.success(tr(f"Changed: {result['changed']:,}; unchanged: {result['unchanged']:,}; duplicate rows collapsed: {result.get('duplicates_collapsed', 0):,}; unmatched IDs: {len(result['unmatched']):,}.", f"बदललेल्या: {result['changed']:,}; बदल नसलेल्या: {result['unchanged']:,}; duplicate rows कमी केले: {result.get('duplicates_collapsed', 0):,}; न जुळलेले ID: {len(result['unmatched']):,}."))
                    if result["errors"]:
                        st.warning("\n".join(result["errors"][:20]))
                    if result["unmatched"]:
                        st.warning(tr("Unmatched Application Numbers: ", "न जुळलेले अर्ज क्रमांक: ") + ", ".join(result["unmatched"][:50]))
            except Exception as exc:
                st.error(tr(f"Could not read this file: {exc}", f"ही फाइल वाचता आली नाही: {exc}"))

elif page == "Excel Auto Import":
    st.subheader(tr("Smart Excel Import & Automatic Synchronization", "स्मार्ट Excel आयात व स्वयंचलित समक्रमण"))
    st.write(tr("Select the latest PMAY source workbooks. Review any competing snapshots, then import the selected files together. The system reads HTML-exported .xls, tab-delimited .xls, native .xls, .xlsx and CSV files.", "नवीनतम PMAY स्रोत Excel फाइल्स निवडा. एकाच नोंदवहीच्या वेगवेगळ्या आवृत्त्या असल्यास योग्य आवृत्ती निवडा आणि निवडलेल्या सर्व फाइल्स एकत्र आयात करा. HTML-export .xls, tab-delimited .xls, native .xls, .xlsx व CSV समर्थित आहेत."))
    st.info(tr("Import is now an explicit action. Selecting files or changing snapshot choices does not start the import. Cross-register reconciliation is run once after the whole selection, avoiding repeated full-master rebuilds.", "आयात प्रक्रिया आता स्पष्ट button दाबल्यावरच सुरू होते. फाइल निवडणे किंवा snapshot बदलणे यामुळे आयात आपोआप होत नाही. संपूर्ण निवडीनंतर cross-register reconciliation एकदाच होते."))
    uploaded_files = st.file_uploader(tr("Upload PMAY Excel Reports", "PMAY Excel अहवाल अपलोड करा"), type=["xls", "xlsx", "csv"], accept_multiple_files=True, key="pmay_excel_upload")
    if uploaded_files:
        upload_payloads = [(uploaded.name, uploaded.getvalue()) for uploaded in uploaded_files]
        preflight = preflight_uploads(upload_payloads)
        if preflight["duplicates"]:
            st.warning(tr("Identical file content was detected under different filenames. Only one copy of each file will be imported.", "वेगवेगळ्या नावांखाली एकसारख्या फाइल्स आढळल्या. प्रत्येक फाइलची एकच प्रत आयात होईल."))
            st.dataframe(pd.DataFrame(preflight["duplicates"]), use_container_width=True, hide_index=True)
        if preflight.get("read_errors"):
            st.warning(tr("Some files could not be pre-read. They will be reported individually; valid files can still import.", "काही फाइल्स pre-read करता आल्या नाहीत. त्यांचे स्वतंत्र errors दाखवले जातील; इतर वैध फाइल्स आयात होऊ शकतात."))
            st.dataframe(pd.DataFrame(preflight["read_errors"]), use_container_width=True, hide_index=True)

        selected_snapshots = {}
        ready = True
        if preflight["conflicts"]:
            st.warning(tr("Multiple different snapshots were selected for one or more registers. Choose one source file for each conflicting register. Other valid files will still be imported.", "एका किंवा अधिक नोंदवहीसाठी वेगवेगळ्या snapshots निवडल्या आहेत. प्रत्येक conflicting नोंदवहीसाठी एक फाइल निवडा. इतर वैध फाइल्स तरीही आयात होतील."))
            for source, names in sorted(preflight["conflicts"].items()):
                chosen = st.selectbox(
                    f"{source.replace('_', ' ').title()} – {tr('select the official snapshot', 'अधिकृत snapshot निवडा')}",
                    options=names, index=None, placeholder=tr("Choose one file…", "एक फाइल निवडा…"),
                    key=f"import_snapshot_choice_{source}"
                )
                if chosen:
                    selected_snapshots[source] = chosen
                else:
                    ready = False
        try:
            selected_preflight_files = resolve_preflight_files(preflight, selected_snapshots) if ready else []
        except ValueError as exc:
            st.error(str(exc))
            selected_preflight_files = []
            ready = False

        selected_count = len(selected_preflight_files)
        st.caption(tr(f"{selected_count} unique file(s) are ready to import after conflict resolution.", f"conflict तपासणीनंतर {selected_count} अद्वितीय फाइल्स आयातीसाठी तयार आहेत."))
        col_import, col_reprocess = st.columns(2)
        with col_import:
            import_clicked = st.button(tr("Import selected files", "निवडलेल्या फाइल्स आयात करा"), type="primary", use_container_width=True, disabled=(not ready or selected_count == 0), key="pmay_import_selected")
        with col_reprocess:
            reprocess_clicked = st.button(tr("Reprocess selected files", "निवडलेल्या फाइल्स पुन्हा आयात करा"), use_container_width=True, disabled=(not ready or selected_count == 0), key="pmay_reprocess_selected")

        if import_clicked or reprocess_clicked:
            processed = st.session_state.setdefault("processed_upload_hashes", set())
            selected_to_run = [item for item in selected_preflight_files if reprocess_clicked or item[2] not in processed]
            if not selected_to_run:
                st.info(tr("All selected file contents were already imported in this browser session. Use Reprocess selected files only when you intentionally need to retry them.", "निवडलेल्या सर्व फाइल्स या browser session मध्ये आधीच आयात झाल्या आहेत. पुन्हा तपासायचे असल्यास Reprocess वापरा."))
            else:
                results = []
                with st.spinner(tr("Importing files and reconciling the database once…", "फाइल्स आयात करून डेटाबेसचे एकत्रित reconciliation सुरू आहे…")):
                    results = import_files(DB_PATH, [(name, payload) for name, payload, _ in selected_to_run])
                    sync_completed_payment_sheet_to_noc(DB_PATH)
                processed.update(digest for _, _, digest in selected_to_run)
                st.session_state["last_import_results"] = results
                st.session_state["last_import_selection"] = [name for name, _, _ in selected_to_run]

        results = st.session_state.get("last_import_results", [])
        if results:
            st.markdown(f"#### {tr('Latest Import Result', 'नवीनतम आयात निकाल')}")
            result_df = pd.DataFrame(results)
            visible_cols = [c for c in ["file_name", "source_type", "total", "inserted", "updated", "unchanged", "skipped", "errors", "status", "notes"] if c in result_df.columns]
            st.dataframe(result_df[visible_cols], use_container_width=True, hide_index=True)
            total_inserted = int(result_df.get("inserted", pd.Series(dtype=int)).sum())
            total_updated = int(result_df.get("updated", pd.Series(dtype=int)).sum())
            total_errors = int(result_df.get("errors", pd.Series(dtype=int)).sum())
            total_skipped = int(result_df.get("skipped", pd.Series(dtype=int)).sum())
            a, b, c, d = st.columns(4)
            a.metric(tr("New Records", "नवीन नोंदी"), f"{total_inserted:,}")
            b.metric(tr("Updated Records", "अपडेट नोंदी"), f"{total_updated:,}")
            c.metric(tr("Safely Skipped", "सुरक्षितपणे वगळले"), f"{total_skipped:,}")
            d.metric(tr("Errors", "त्रुटी"), f"{total_errors:,}")
            if total_errors:
                st.error(tr("One or more files/rows failed. Read the Notes column for the exact file and row; successful files were retained.", "एक किंवा अधिक फाइल्स/ओळी अयशस्वी झाल्या. अचूक फाइल व row साठी Notes पहा; यशस्वी फाइल्स जतन केल्या आहेत."))

    else:
        st.info(tr("Select your PMAY source workbooks, review snapshot choices if shown, and click Import selected files.", "PMAY स्रोत Excel फाइल्स निवडा, snapshot निवड तपासा आणि Import selected files दाबा."))

    st.markdown(f"#### {tr('Supported PMAY Export Types', 'समर्थित PMAY अहवाल प्रकार')}")
    st.write(tr("Application Received / Verified / Pending / Rejected / Withdrawn • Beneficiaries DPR 1–8 • Project Summary / Annexure Generated / Special Focus Group snapshots • Application Geo-tag register • Construction-stage Geo-tagging • CPSMS payment status exports • Payment Sheet amount register • Additional beneficiary profile Excel • Village/Taluka GPS Excel update", "अर्ज प्राप्त / पडताळलेले / प्रलंबित / नामंजूर / मागे घेतलेले • DPR 1–8 लाभार्थी • Project Summary / Annexure / Special Focus Group • Application Geo-tag व construction-stage Geo-tagging • CPSMS पेमेंट स्थिती • Payment Sheet रक्कम नोंदवही • लाभार्थी प्रोफाइल • तालुका/गाव मॅपिंग"))
    reference_sources = read_df("SELECT report_type, source_file, COUNT(*) AS source_rows, MAX(imported_at) AS imported_at FROM source_reference_reports GROUP BY report_type, source_file ORDER BY report_type")
    if not reference_sources.empty:
        st.markdown(f"#### {tr('Imported aggregate reconciliation sources', 'आयात केलेले एकत्रित पडताळणी स्रोत')}")
        st.dataframe(reference_sources, use_container_width=True, hide_index=True)
    st.caption(tr("System-generated PMAY_NMRDA_* exports are ignored on re-upload, so downloaded dashboard registers cannot accidentally be classified as portal status sources. Use Reprocess only after choosing the correct snapshot.", "या प्रणालीतून तयार झालेल्या PMAY_NMRDA_* डाउनलोड फाइल्स पुन्हा अपलोड केल्यास वगळल्या जातात; त्यामुळे त्या चुकीने status source म्हणून ओळखल्या जाणार नाहीत."))

elif page == "Geo-tagging Monitoring":
    st.subheader(tr("Geo-tagging & Construction Stage Monitoring", "जिओ-टॅगिंग व बांधकाम टप्पा निरीक्षण"))
    geo_status_sql = status_case_sql("a")
    geo = read_df(f"""SELECT g.* FROM geo_tags g
        INNER JOIN applications a ON a.application_no=g.application_no
        WHERE ({geo_status_sql})='Verified'
        ORDER BY g.dpr_no, g.application_no, g.construction_stage""")
    if geo.empty:
        st.info(tr("Information will appear here after Geo-tagging reports are imported.", "जिओ-टॅगिंग अहवाल आयात केल्यानंतर माहिती येथे दिसेल."))
    else:
        c1, c2, c3 = st.columns(3)
        c1.metric(tr("Construction Stage Records", "बांधकाम टप्पा नोंदी"), f"{len(geo):,}")
        c2.metric(tr("Geo-tagged Applications", "जिओ-टॅग झालेले अर्ज"), f"{geo['application_no'].nunique():,}")
        c3.metric(tr("DPRs Covered", "समाविष्ट DPR"), f"{geo['dpr_no'].replace('', pd.NA).nunique():,}")
        left, right = st.columns(2)
        with left:
            stage_counts = geo.groupby("construction_stage", dropna=False)["application_no"].nunique().reset_index(name="Unique Applications")
            stage_order = {"Grounding/Excavation": 0, "Grounding": 0, "Foundation": 1, "Lintel": 2, "Roof": 3}
            stage_counts["_stage_order"] = stage_counts["construction_stage"].map(stage_order).fillna(99)
            stage_counts = stage_counts.sort_values(["_stage_order", "construction_stage"]).drop(columns="_stage_order")
            fig = px.bar(stage_counts, x="construction_stage", y="Unique Applications", text="Unique Applications")
            fig.update_layout(height=320, xaxis_title="Construction Stage", yaxis_title="Unique Geo-tagged Applications")
            st.plotly_chart(fig, use_container_width=True)
        per_application_stages = geo.groupby("application_no")["construction_stage"].nunique()
        multi_stage_apps = int((per_application_stages > 1).sum())
        all_four_stage_apps = int((per_application_stages >= 4).sum())
        st.caption(tr(
            f"{multi_stage_apps:,} applications have records in multiple construction stages; {all_four_stage_apps:,} have all four stages. These are progress records, not duplicate Application + Stage entries.",
            f"{multi_stage_apps:,} अर्जांची एकापेक्षा अधिक बांधकाम टप्प्यांमध्ये नोंद आहे; {all_four_stage_apps:,} अर्जांच्या चारही टप्प्यांच्या नोंदी आहेत. ही प्रगतीची नोंद आहे; Duplicate अर्ज + टप्पा नोंदी नाहीत."
        ))
        with right:
            dpr_counts = geo.groupby("dpr_no", dropna=False)["application_no"].nunique().reset_index(name="Unique Applications")
            fig2 = px.bar(dpr_counts, x="dpr_no", y="Unique Applications", text="Unique Applications")
            fig2.update_layout(height=320, xaxis_title="DPR", yaxis_title="Unique Applications")
            st.plotly_chart(fig2, use_container_width=True)
        dpr_choice = st.selectbox(tr("DPR", "DPR"), [tr("All", "सर्व")] + sorted(geo["dpr_no"].dropna().unique().tolist(), key=lambda x: int(x) if str(x).isdigit() else 999))
        stage_choice = st.selectbox(tr("Construction Stage", "बांधकाम टप्पा"), [tr("All", "सर्व")] + sorted(geo["construction_stage"].dropna().unique().tolist()))
        view = geo.copy()
        if dpr_choice != tr("All", "सर्व"): view = view[view["dpr_no"] == dpr_choice]
        if stage_choice != tr("All", "सर्व"): view = view[view["construction_stage"] == stage_choice]
        cols = ["application_no", "dpr_no", "name", "construction_stage", "flag", "geotagged_date", "action_date", "latitude1", "longitude1", "geo_tagger_name", "construction_site_address"]
        st.dataframe(view[cols], use_container_width=True, hide_index=True)
        show_downloads(view[cols], "PMAY_GeoTagging_Report.xlsx")
        coords = view.copy()
        coords["latitude1"] = pd.to_numeric(coords["latitude1"], errors="coerce")
        coords["longitude1"] = pd.to_numeric(coords["longitude1"], errors="coerce")
        coords = coords.dropna(subset=["latitude1", "longitude1"])
        if not coords.empty:
            with st.expander(tr("Geo-tag Map View", "जिओ-टॅग नकाशा")):
                st.map(coords.rename(columns={"latitude1": "latitude", "longitude1": "longitude"})[["latitude", "longitude"]])

    st.divider()
    st.markdown(f"#### {tr('Taluka-wise Application & Construction Geo-tag Follow-up', 'तालुकानिहाय अर्ज व बांधकाम Geo-tag पाठपुरावा')}")
    _render_taluka_operational_followup("geo", "geo_ops")

    app_geo_status_sql = status_case_sql("a")
    app_geo = read_df(f"""SELECT g.* FROM application_geo_tags g
        INNER JOIN applications a ON a.application_no=g.application_no
        WHERE ({app_geo_status_sql})='Verified'
        ORDER BY g.application_no""")
    st.markdown(f"#### {tr('Application-level Geo-tag Register', 'अर्जनिहाय जिओ-टॅग नोंदवही')}")
    if app_geo.empty:
        st.info(tr("No application-level Geo-tag register has been imported yet.", "अर्जनिहाय जिओ-टॅग नोंदवही अद्याप आयात केलेली नाही."))
    else:
        valid_geo = int((app_geo["coordinate_status"] == "VALID").sum())
        invalid_geo = len(app_geo) - valid_geo
        g1, g2, g3 = st.columns(3)
        g1.metric(tr("Application Geo-tag records", "अर्ज जिओ-टॅग नोंदी"), f"{len(app_geo):,}")
        g2.metric(tr("Valid coordinates", "वैध निर्देशांक"), f"{valid_geo:,}")
        g3.metric(tr("Missing / invalid coordinates", "गहाळ / अवैध निर्देशांक"), f"{invalid_geo:,}")
        display_cols = ["application_no", "applicant_name", "mission_component", "verified_by", "verified_date", "latitude", "longitude", "coordinate_status", "construction_site_address"]
        st.dataframe(app_geo[display_cols], use_container_width=True, hide_index=True)
        show_downloads(app_geo[display_cols], "PMAY_Application_GeoTag_Register.xlsx")

    st.divider()
    st.markdown(f"#### {tr('Verified Application Follow-up Queues', 'Verified अर्जांची पुढील कार्यवाही यादी')}")
    st.caption(tr(
        "Application geo-tags are matched by exact Application Number. Construction-stage events remain separate from the application geo-tag and do not change Citizen Status or DPR membership.",
        "अर्ज जिओ-टॅग अचूक Application Number ने जुळवले जातात. बांधकाम टप्प्यांच्या नोंदी अर्ज जिओ-टॅगपासून स्वतंत्र आहेत; त्यामुळे Citizen Status किंवा DPR सदस्यत्व आपोआप बदलत नाही."
    ))
    workflow_data = _cached_application_workflow(str(DB_PATH), _db_cache_signature())
    _render_application_workflow_queues(workflow_data, "GeoTag_Monitoring")

elif page == "Financial Monitoring":
    st.subheader(tr("Payment & Fund Monitoring", "पेमेंट व निधी आढावा"))
    financial_pii_unlocked = _render_pii_access_control("financial")
    _render_installment_payment_workflow()
    st.divider()
    with st.expander(tr("Taluka-wise Installment Payment Mapping & Pending Lists", "तालुकानिहाय हप्ता पेमेंट मॅपिंग व प्रलंबित यादी"), expanded=True):
        _render_taluka_operational_followup("payment", "payment_ops")
    st.divider()
    st.write(tr(
        "PAYMENT SHEET-2318(4).xls has been designated by the officer as completed-payment evidence for NOC Received and the first-installment workflow. Exact Master matches are used; identity-review rows are excluded. The sheet itself does not provide UTR / independent bank-statement proof, so financial reconciliation remains separately traceable.",
        "PAYMENT SHEET-2318(4).xls ही फाइल अधिकाऱ्याच्या निर्देशानुसार NOC Received व पहिल्या हप्त्याच्या कार्यवाहीसाठी पूर्ण पेमेंटचा स्रोत मानली आहे. फक्त अचूक Master जुळणी वापरली जाते; Identity Review नोंदी वगळल्या आहेत. शीटमध्ये UTR / स्वतंत्र Bank Statement पुरावा नाही; त्यामुळे आर्थिक ताळमेळ स्वतंत्रपणे तपासता येईल."
    ))
    with st.expander(tr("Upload CPSMS / Payment Sheet Files", "CPSMS / Payment Sheet फाइल अपलोड करा"), expanded=False):
        cpsms_upload = st.file_uploader(
            tr("Select PMAY ST PAY, OBC & GENERAL PAY, SC PAY, ALL PAYMENT FAILED or PAYMENT SHEET-2318 files", "PMAY ST PAY, OBC & GENERAL PAY, SC PAY, ALL PAYMENT FAILED किंवा PAYMENT SHEET-2318 फाइल निवडा"),
            type=["xlsx", "xls", "csv"], accept_multiple_files=True, key="cpsms_payment_upload"
        )
        if cpsms_upload:
            upload_payloads = [(uploaded.name, uploaded.getvalue()) for uploaded in cpsms_upload]
            payment_preflight = preflight_uploads(upload_payloads)
            if payment_preflight.get("duplicates"):
                st.warning(tr("Identical file content was uploaded more than once. Only one copy will be processed.", "एकसारखा file content एकापेक्षा अधिक वेळा अपलोड झाला आहे. एकच प्रत प्रक्रिया केली जाईल."))
                st.dataframe(pd.DataFrame(payment_preflight["duplicates"]), use_container_width=True, hide_index=True)
            if payment_preflight.get("read_errors"):
                st.warning(tr("Some files could not be pre-read. Their exact errors will be shown in the import result; valid files can still be imported.", "काही फाइल्स pre-read करता आल्या नाहीत. त्यांचे अचूक errors import result मध्ये दाखवले जातील; इतर वैध फाइल्स आयात होतील."))
                st.dataframe(pd.DataFrame(payment_preflight["read_errors"]), use_container_width=True, hide_index=True)

            payment_snapshot_choices = {}
            payment_ready = True
            if payment_preflight.get("conflicts"):
                st.warning(tr("Choose one official snapshot for each register that has multiple different versions. Unrelated valid files will still be imported.", "एका नोंदवहीच्या वेगवेगळ्या आवृत्त्या असल्यास प्रत्येकासाठी एक अधिकृत snapshot निवडा. इतर वैध फाइल्स तरीही आयात होतील."))
                for source_name, file_names in sorted(payment_preflight["conflicts"].items()):
                    chosen_name = st.selectbox(
                        f"{source_name.replace('_', ' ').title()} – {tr('select one snapshot', 'एक snapshot निवडा')}",
                        options=file_names, index=None, placeholder=tr("Choose one file…", "एक फाइल निवडा…"),
                        key=f"financial_snapshot_choice_{source_name}"
                    )
                    if chosen_name:
                        payment_snapshot_choices[source_name] = chosen_name
                    else:
                        payment_ready = False
            try:
                payment_selected = resolve_preflight_files(payment_preflight, payment_snapshot_choices) if payment_ready else []
            except ValueError as exc:
                st.error(str(exc))
                payment_selected = []
                payment_ready = False

            st.caption(tr(f"{len(payment_selected)} unique payment source file(s) are ready.", f"{len(payment_selected)} अद्वितीय पेमेंट स्रोत फाइल्स आयातीसाठी तयार आहेत."))
            payment_col1, payment_col2 = st.columns(2)
            with payment_col1:
                payment_import_clicked = st.button(
                    tr("Import selected payment files", "निवडलेल्या पेमेंट फाइल्स आयात करा"),
                    type="primary", use_container_width=True,
                    disabled=(not payment_ready or not payment_selected), key="financial_import_payment_files"
                )
            with payment_col2:
                payment_reprocess_clicked = st.button(
                    tr("Reprocess selected payment files", "निवडलेल्या पेमेंट फाइल्स पुन्हा आयात करा"),
                    use_container_width=True, disabled=(not payment_ready or not payment_selected),
                    key="financial_reprocess_payment_files"
                )

            if payment_import_clicked or payment_reprocess_clicked:
                processed_hashes = st.session_state.setdefault("cpsms_payment_upload_hashes", set())
                payment_to_run = [
                    item for item in payment_selected
                    if payment_reprocess_clicked or item[2] not in processed_hashes
                ]
                if not payment_to_run:
                    st.info(tr("These file contents were already imported in this browser session. Choose Reprocess only when you intentionally need to retry them.", "या file content ची या browser session मध्ये आधीच आयात झाली आहे. पुन्हा तपासायचे असल्यास Reprocess वापरा."))
                else:
                    with st.spinner(tr("Importing payment files and reconciling once…", "पेमेंट फाइल्स आयात करून एकत्रित ताळमेळ सुरू आहे…")):
                        payment_results = import_files(DB_PATH, [(name, payload) for name, payload, _ in payment_to_run])
                    processed_hashes.update(digest for _, _, digest in payment_to_run)
                    st.session_state["last_financial_payment_import_results"] = payment_results
                    st.session_state["last_financial_payment_import_names"] = [name for name, _, _ in payment_to_run]

            payment_results = st.session_state.get("last_financial_payment_import_results", [])
            if payment_results:
                st.markdown(f"**{tr('Latest Payment Import Result', 'नवीनतम पेमेंट आयात निकाल')}**")
                result_frame = pd.DataFrame(payment_results)
                visible_result_cols = [column for column in ["file_name", "source_type", "total", "inserted", "updated", "unchanged", "skipped", "errors", "status", "notes"] if column in result_frame.columns]
                st.dataframe(result_frame[visible_result_cols], use_container_width=True, hide_index=True)
                payment_errors = int(result_frame.get("errors", pd.Series(dtype=int)).sum())
                if payment_errors:
                    st.error(tr(f"{payment_errors:,} import row/file error(s) found. Review the Notes column above.", f"{payment_errors:,} import row/file errors आढळले. वरील Notes कॉलम तपासा."))
                else:
                    st.success(tr("Latest payment import completed without row errors.", "नवीनतम पेमेंट आयात row errors शिवाय पूर्ण झाली."))
        st.divider()
        st.markdown(f"**{tr('Optional Application / DPR Mapping', 'ऐच्छिक अर्ज / DPR मॅपिंग')}**")
        st.caption(tr(
            "To link CPSMS records to the PMAY beneficiary master, upload a mapping workbook with CPSMS Beneficiary Code + Application Number + optional DPR No. Do not include Aadhaar or bank-account columns. Reused CPSMS codes are blocked for manual review.",
            "CPSMS नोंदी PMAY लाभार्थी मास्टरशी जोडण्यासाठी CPSMS Beneficiary Code + Application Number + ऐच्छिक DPR No असलेली Mapping Excel अपलोड करा. Aadhaar किंवा बँक खाते कॉलम देऊ नका. पुनर्वापर झालेल्या CPSMS कोडचे मॅपिंग तपासणीसाठी रोखले जाते."
        ))
        cpsms_for_mapping = read_df("SELECT cpsms_beneficiary_code, beneficiary_name, category, status_group, total_amount FROM cpsms_payment_records ORDER BY category,beneficiary_name")
        if not cpsms_for_mapping.empty:
            mapping_template = cpsms_for_mapping.rename(columns={
                "cpsms_beneficiary_code": "CPSMS Beneficiary Code",
                "beneficiary_name": "Beneficiary Name (Reference)",
                "category": "Category (Reference)",
                "status_group": "Source Payment Status (Reference)",
                "total_amount": "Total Amount (₹) (Reference)",
            }).copy()
            mapping_template["Application Number"] = ""
            mapping_template["DPR No"] = ""
            mapping_template["Payment Date"] = ""
            mapping_template["Transaction ID / UTR"] = ""
            mapping_columns = ["CPSMS Beneficiary Code", "Beneficiary Name (Reference)", "Category (Reference)", "Source Payment Status (Reference)", "Total Amount (₹) (Reference)", "Application Number", "DPR No", "Payment Date", "Transaction ID / UTR"]
            mapping_template = mapping_template[mapping_columns]
            st.download_button(
                tr("Download CPSMS Mapping Template", "CPSMS Mapping Template डाउनलोड करा"),
                export_excel(mapping_template, "CPSMS Mapping"),
                file_name="PMAY_CPSMS_Application_DPR_Mapping_Template.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
            st.caption(tr("Fill Application Number, optional DPR No, Payment Date and Transaction ID / UTR, then upload below. Do not add Aadhaar, bank account or IFSC columns.", "Application Number, ऐच्छिक DPR No, Payment Date आणि Transaction ID / UTR भरा व खाली अपलोड करा. Aadhaar, बँक खाते किंवा IFSC कॉलम जोडू नका."))
        mapping_upload = st.file_uploader(tr("Upload CPSMS-to-Application Mapping Excel", "CPSMS ते अर्ज क्रमांक Mapping Excel अपलोड करा"), type=["xlsx", "xls", "csv"], key="cpsms_mapping_upload")
        if mapping_upload:
            mapping_payload = mapping_upload.getvalue()
            mapping_digest = hashlib.sha256(mapping_payload).hexdigest()
            mapping_processed = st.session_state.setdefault("cpsms_mapping_upload_hashes", set())
            if st.button(tr("Import mapping workbook", "Mapping workbook आयात करा"), key="import_cpsms_mapping_workbook"):
                if mapping_digest in mapping_processed:
                    st.info(tr("This exact mapping file content was already imported in this browser session.", "या mapping file content ची या browser session मध्ये आधीच आयात झाली आहे."))
                else:
                    with st.spinner(tr("Importing mapping workbook…", "Mapping workbook आयात सुरू आहे…")):
                        mapping_results = import_files(DB_PATH, [(mapping_upload.name, mapping_payload)])
                    st.session_state["last_cpsms_mapping_results"] = mapping_results
                    mapping_processed.add(mapping_digest)
            mapping_results = st.session_state.get("last_cpsms_mapping_results", [])
            if mapping_results:
                mapping_result_frame = pd.DataFrame(mapping_results)
                st.dataframe(mapping_result_frame, use_container_width=True, hide_index=True)
                mapping_errors = int(mapping_result_frame.get("errors", pd.Series(dtype=int)).sum())
                if mapping_errors:
                    st.error(tr("Mapping import has row errors. Review the result notes.", "Mapping आयातीमध्ये row errors आहेत. निकालातील Notes तपासा."))
                else:
                    st.success(tr("Latest mapping import completed without row errors.", "नवीनतम Mapping आयात row errors शिवाय पूर्ण झाली."))

    payment_sheet = read_df("SELECT * FROM payment_sheet_register ORDER BY category,cpsms_beneficiary_code")
    if not payment_sheet.empty:
        st.markdown(f"#### {tr('Payment Sheet Register', 'पेमेंट शीट नोंदवही')}")
        st.caption(tr(
            "This source is an amount register only. It has no UTR / transaction reference and no usable payment date; its amounts are not added to Process Completed or confirmed expenditure.",
            "ही फाइल केवळ रक्कम नोंदवही आहे. यात UTR / व्यवहार संदर्भ व वापरण्यायोग्य पेमेंट दिनांक नाही; त्यामुळे या रकमा Process Completed किंवा पुष्टी झालेल्या खर्चात जोडलेल्या नाहीत."
        ))
        reg_rows = len(payment_sheet)
        reg_codes = int(payment_sheet["cpsms_beneficiary_code"].nunique())
        reg_linked_rows = int(payment_sheet["application_no"].fillna("").astype(str).str.strip().ne("").sum())
        reg_linked = int(payment_sheet.loc[payment_sheet["application_no"].fillna("").astype(str).str.strip().ne(""), "application_no"].nunique())
        reg_amount = float(pd.to_numeric(payment_sheet["total_amount"], errors="coerce").fillna(0).sum())
        reg_missing = int((payment_sheet["quality_status"] == "AMOUNT_NOT_PROVIDED").sum())
        reg_partial = int((payment_sheet["quality_status"] == "PARTIAL_SHARE_ONLY").sum())
        reg_alignment = int((payment_sheet["quality_status"] == "ROW_ALIGNMENT_REVIEW").sum())
        reg_duplicate = int(read_df("SELECT COUNT(*) AS n FROM (SELECT cpsms_beneficiary_code FROM payment_sheet_register GROUP BY cpsms_beneficiary_code HAVING COUNT(*)>1)").iloc[0,0])
        r1,r2,r3,r4,r5,r6 = st.columns(6)
        r1.metric(tr("Source Rows", "स्रोत ओळी"), f"{reg_rows:,}")
        r2.metric(tr("Unique CPSMS Codes", "स्वतंत्र CPSMS कोड"), f"{reg_codes:,}")
        r3.metric(tr("Unique Linked Application IDs", "जोडलेले स्वतंत्र अर्ज क्रमांक"), f"{reg_linked:,}")
        r4.metric(
            tr("Amount Listed", "नोंदवलेली रक्कम"),
            f"₹{reg_amount / 10000000:,.3f} Cr",
            help=tr(f"Exact Total Amount column sum: ₹{reg_amount:,.0f}", f"Total Amount स्तंभाची अचूक बेरीज: ₹{reg_amount:,.0f}"),
        )
        r5.metric(tr("Amount Blank", "रक्कम रिकामी"), f"{reg_missing:,}")
        r6.metric(tr("Duplicate Code Groups", "पुनरावृत्ती कोड गट"), f"{reg_duplicate:,}")
        reg_full = int((payment_sheet["quality_status"] == "AMOUNTS_LISTED_NOT_PAYMENT_PROOF").sum())
        reg_identity_mismatch = int((payment_sheet["identity_review_status"] == "IDENTITY_MISMATCH_REVIEW").sum())
        reg_duplicate_review_amount = float(pd.to_numeric(
            payment_sheet.loc[payment_sheet["identity_review_status"].isin(["IDENTITY_MISMATCH_REVIEW", "DUPLICATE_CODE_REVIEW"]), "total_amount"],
            errors="coerce",
        ).fillna(0).sum())
        st.caption(tr(
            f"Exact Total Amount column sum: ₹{reg_amount:,.0f} (₹{reg_amount / 10000000:,.3f} Cr). Full amount rows: {reg_full:,} · Partial Centre-share-only rows: {reg_partial:,} · Amount-blank rows: {reg_missing:,} · Misaligned rows: {reg_alignment:,}. Exact-linked source rows: {reg_linked_rows:,}; unique linked Application IDs: {reg_linked:,}.",
            f"Total Amount स्तंभाची अचूक बेरीज: ₹{reg_amount:,.0f} (₹{reg_amount / 10000000:,.3f} Cr). पूर्ण रक्कम नोंदी: {reg_full:,} · केवळ Centre Share असलेल्या अंशतः नोंदी: {reg_partial:,} · रक्कम रिकामी: {reg_missing:,} · रकाने विस्कटलेले: {reg_alignment:,}. अचूक जोडलेल्या स्रोत ओळी: {reg_linked_rows:,}; स्वतंत्र जोडलेले अर्ज क्रमांक: {reg_linked:,}."
        ))
        centre_sum = float(pd.to_numeric(payment_sheet["centre_share_amount"], errors="coerce").fillna(0).sum())
        state_sum = float(pd.to_numeric(payment_sheet["state_share_amount"], errors="coerce").fillna(0).sum())
        share_gap = centre_sum + state_sum - reg_amount
        st.info(tr(
            f"Share reconciliation: Centre ₹{centre_sum:,.0f} + State ₹{state_sum:,.0f} = ₹{centre_sum+state_sum:,.0f}; Total Amount column ₹{reg_amount:,.0f}; difference ₹{share_gap:,.0f}. The difference is retained as a source-row alignment review, not auto-corrected.",
            f"हिस्सा ताळमेळ: केंद्र ₹{centre_sum:,.0f} + राज्य ₹{state_sum:,.0f} = ₹{centre_sum+state_sum:,.0f}; Total Amount कॉलम ₹{reg_amount:,.0f}; फरक ₹{share_gap:,.0f}. हा फरक स्रोत ओळ विसंगती म्हणून ठेवला आहे; आपोआप दुरुस्त केलेला नाही."
        ))
        reg_category = payment_sheet.groupby("category", dropna=False).agg(
            Rows=("register_row_id", "count"), Unique_CPSMS_Codes=("cpsms_beneficiary_code", "nunique"),
            Amount_Listed=("total_amount", "sum"),
        ).reset_index().rename(columns={"category":"Category", "Rows":"Source Rows", "Unique_CPSMS_Codes":"Unique CPSMS Codes", "Amount_Listed":"Amount Listed (₹)"})
        with st.expander(tr("Payment Sheet Category Summary", "पेमेंट शीट प्रवर्गनिहाय सारांश"), expanded=True):
            st.dataframe(reg_category, use_container_width=True, hide_index=True)
        duplicate_list = read_df("""SELECT cpsms_beneficiary_code AS 'CPSMS Beneficiary Code',
            COUNT(*) AS 'Source Rows', GROUP_CONCAT(DISTINCT category) AS 'Categories',
            COUNT(DISTINCT beneficiary_name) AS 'Different Beneficiary Names',
            GROUP_CONCAT(source_row) AS 'Excel Rows'
            FROM payment_sheet_register GROUP BY cpsms_beneficiary_code
            HAVING COUNT(*)>1 ORDER BY cpsms_beneficiary_code""")
        if not duplicate_list.empty:
            st.warning(tr(
                "Duplicate cross-check found a reused CPSMS Beneficiary Code. The importer compares each row with the exact Application Master identity; only an unambiguous matching row is linked. Conflicting rows remain unlinked and are not silently deleted.",
                "पुनरावृत्ती तपासणीत एक CPSMS Beneficiary Code पुन्हा वापरलेला आढळला. Importer प्रत्येक ओळ अचूक Application Master ओळखीशी तपासतो; फक्त स्पष्टपणे जुळणारी ओळ जोडली जाते. विसंगत ओळी जोडल्या जात नाहीत किंवा आपोआप delete होत नाहीत."
            ))
            st.dataframe(duplicate_list, use_container_width=True, hide_index=True)
            duplicate_rows_detail = read_df("""SELECT source_row AS 'Excel Row',
                cpsms_beneficiary_code AS 'CPSMS Beneficiary Code', beneficiary_name AS 'Payment Sheet Name',
                category AS 'Payment Sheet Category', total_amount AS 'Listed Amount (₹)',
                application_no AS 'Exact Application Match', identity_review_status AS 'Identity Cross-check'
                FROM payment_sheet_register
                WHERE cpsms_beneficiary_code IN (
                    SELECT cpsms_beneficiary_code FROM payment_sheet_register
                    GROUP BY cpsms_beneficiary_code HAVING COUNT(*)>1
                ) ORDER BY cpsms_beneficiary_code,source_row""")
            st.dataframe(duplicate_rows_detail, use_container_width=True, hide_index=True)
            st.caption(tr(
                f"Amount remaining under identity review: ₹{reg_duplicate_review_amount:,.0f}. This amount remains in the Payment Sheet Total Amount column pending source verification; it is not auto-deducted.",
                f"ओळख पडताळणीखालील रक्कम: ₹{reg_duplicate_review_amount:,.0f}. स्रोत पडताळणी होईपर्यंत ही रक्कम Payment Sheet च्या एकूणात राहते; आपोआप वजा केलेली नाही."
            ))
        if reg_identity_mismatch:
            st.warning(tr(
                f"{reg_identity_mismatch:,} payment row(s) do not match the beneficiary identity for their exact Application ID and have not been linked. Review before accepting the amount against that beneficiary.",
                f"{reg_identity_mismatch:,} पेमेंट ओळींची नावे/प्रवर्ग अचूक Application ID च्या लाभार्थी माहितीस जुळत नाहीत; त्या जोडलेल्या नाहीत. त्या लाभार्थ्याच्या नावे रक्कम स्वीकारण्यापूर्वी तपासा."
            ))
        review_rows = payment_sheet[
            (payment_sheet["quality_status"] != "AMOUNTS_LISTED_NOT_PAYMENT_PROOF") |
            (~payment_sheet["identity_review_status"].isin(["MATCHED_TO_MASTER", "MASTER_MATCH_IN_REUSED_CODE_GROUP", "APPLICATION_NOT_FOUND"]))
        ].copy()
        if not review_rows.empty:
            review_cols = ["source_row", "cpsms_beneficiary_code", "application_no", "beneficiary_name", "category", "centre_share_amount", "state_share_amount", "total_amount", "quality_status", "identity_review_status"]
            review_view = review_rows[review_cols].rename(columns={
                "source_row":"Source Row", "cpsms_beneficiary_code":"CPSMS Beneficiary Code",
                "application_no":"Exact Application Match", "beneficiary_name":"Beneficiary Name", "category":"Category",
                "centre_share_amount":"Centre Share (₹)", "state_share_amount":"State Share (₹)",
                "total_amount":"Total Amount (₹)", "quality_status":"Amount Review", "identity_review_status":"Identity Review"
            })
            with st.expander(tr("Payment Sheet Rows Requiring Review", "तपासणी आवश्यक पेमेंट शीट ओळी"), expanded=True):
                st.dataframe(review_view, use_container_width=True, hide_index=True)
                show_downloads(review_view, "PMAY_Payment_Sheet_Review_Rows.xlsx")
        else:
            st.success(tr("No Payment Sheet rows require review.", "पेमेंट शीटमध्ये तपासणी आवश्यक नोंदी नाहीत."))
        safe_cols = ["source_row", "cpsms_beneficiary_code", "application_no", "dpr_no", "beneficiary_name", "father_husband_name", "category", "district", "address_line_1", "address_line_2", "centre_share_amount", "state_share_amount", "total_amount", "quality_status", "identity_review_status"]
        with st.expander(tr("Open Payment Sheet Register", "पेमेंट शीट नोंदवही उघडा"), expanded=False):
            safe_view = payment_sheet[safe_cols].rename(columns={
                "source_row":"Source Row", "cpsms_beneficiary_code":"CPSMS Beneficiary Code",
                "application_no":"Exact Application Match", "dpr_no":"DPR", "beneficiary_name":"Beneficiary Name",
                "father_husband_name":"Father / Husband Name", "category":"Category", "district":"District",
                "address_line_1":"Address 1", "address_line_2":"Address 2",
                "centre_share_amount":"Centre Share (₹)", "state_share_amount":"State Share (₹)",
                "total_amount":"Total Amount (₹)", "quality_status":"Amount Review", "identity_review_status":"Identity Review"
            })
            st.dataframe(safe_view, use_container_width=True, hide_index=True)
            show_downloads(safe_view, "PMAY_Payment_Sheet_Register_Safe.xlsx")

        if financial_pii_unlocked:
            unlock_stamp = st.session_state.get("pmay_pii_unlocked_at")
            if st.session_state.get("pmay_pii_financial_view_logged_at") != unlock_stamp:
                _log_pii_access("FULL_PII_PAYMENT_SHEET_VIEW", "", "Financial Monitoring")
                st.session_state["pmay_pii_financial_view_logged_at"] = unlock_stamp
            st.markdown(f"#### {tr('Authorized Officer – Full Mobile & Aadhaar View', 'अधिकृत अधिकारी – पूर्ण मोबाईल व Aadhaar दृश्य')}")
            st.warning(tr(
                "Full numbers are shown only for Payment Sheet rows whose Application ID and beneficiary identity were safely matched to the master. Rows under identity review remain unlinked. Aadhaar is read from the encrypted, validated Master record; malformed Aadhaar cells in the Payment Sheet are not used or reconstructed.",
                "पूर्ण क्रमांक फक्त Application ID व लाभार्थी ओळख Master शी अचूक जुळलेल्या Payment Sheet नोंदींसाठी दाखवले जातात. ओळख तपासणीतील नोंदी जोडलेल्या नाहीत. Aadhaar हा encrypted व पडताळलेल्या Master मधून घेतला आहे; Payment Sheet मधील चुकीचे Aadhaar आकडे वापरले किंवा अंदाजाने तयार केलेले नाहीत."
            ))
            officer_pii = read_df("""SELECT p.source_row, p.cpsms_beneficiary_code, p.application_no,
                p.beneficiary_name, p.category, p.total_amount, p.identity_review_status,
                m.mobile_no, m.aadhaar_ciphertext, COALESCE(m.aadhaar_conflict,0) AS aadhaar_conflict
                FROM payment_sheet_register p
                LEFT JOIN beneficiary_master m
                  ON m.master_id = 'APP:' || p.application_no
                 AND p.identity_review_status = 'MATCHED_TO_MASTER'
                ORDER BY p.source_row""")
            officer_pii["Mobile Number"] = officer_pii["mobile_no"].fillna("").astype(str)
            aadhaar_values = []
            aadhaar_status = []
            for row in officer_pii.itertuples(index=False):
                encrypted = getattr(row, "aadhaar_ciphertext", "") or ""
                if int(getattr(row, "aadhaar_conflict", 0) or 0):
                    aadhaar_values.append("")
                    aadhaar_status.append("Conflict – verify")
                elif encrypted:
                    value = reveal_aadhaar(DB_PATH, encrypted)
                    if len(value) == 12 and value.isdigit():
                        aadhaar_values.append(value)
                        aadhaar_status.append("Validated Master value")
                    else:
                        aadhaar_values.append("")
                        aadhaar_status.append("Unavailable – re-verify")
                else:
                    aadhaar_values.append("")
                    aadhaar_status.append("Not available in Master")
            officer_pii["Aadhaar Number"] = aadhaar_values
            officer_pii["Aadhaar Verification"] = aadhaar_status
            officer_pii["Identity Review"] = officer_pii["identity_review_status"]
            officer_columns = [
                "source_row", "cpsms_beneficiary_code", "application_no", "beneficiary_name",
                "category", "total_amount", "Mobile Number", "Aadhaar Number",
                "Aadhaar Verification", "Identity Review"
            ]
            officer_view = officer_pii[officer_columns].rename(columns={
                "source_row":"Payment Sheet Row", "cpsms_beneficiary_code":"CPSMS Beneficiary Code",
                "application_no":"Application Number", "beneficiary_name":"Beneficiary Name",
                "category":"Category", "total_amount":"Amount Listed (₹)"
            })
            mobile_count = int(officer_view["Mobile Number"].astype(str).map(lambda value: len(value) == 10 and value.isdigit()).sum())
            st.caption(tr(
                f"Full Mobile available on {mobile_count:,} of {len(officer_view):,} Payment Sheet row(s) after exact identity matching. Aadhaar is shown only when a validated 12-digit encrypted Master value exists and no conflict is flagged.",
                f"अचूक ओळख जुळल्यानंतर {len(officer_view):,} पैकी {mobile_count:,} Payment Sheet नोंदींमध्ये पूर्ण मोबाईल उपलब्ध आहे. Aadhaar फक्त पडताळलेला १२ अंकी encrypted Master क्रमांक उपलब्ध व conflict नसल्यास दाखवला आहे."
            ))
            st.dataframe(officer_view, use_container_width=True, hide_index=True)
            st.download_button(
                tr("Download Officer Register – Full Mobile & Aadhaar", "अधिकारी नोंदवही डाउनलोड – पूर्ण मोबाईल व Aadhaar"),
                export_excel(officer_view, "Officer PII Register"),
                file_name="PMAY_Officer_Payment_Register_Full_PII.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
        st.divider()

    cpsms = read_df("SELECT * FROM cpsms_payment_records ORDER BY category,beneficiary_name")
    if not cpsms.empty:
        completed = cpsms[cpsms["status_group"].isin(["PROCESS_COMPLETED_LIST", "SUCCESS_CONFIRMED"])]
        rejected_rows = cpsms[cpsms["status_group"] == "REJECTED"]
        returned_rows = cpsms[cpsms["status_group"] == "RETURNED"]
        pending_rows = cpsms[cpsms["status_group"] == "PENDING"]
        no_status = cpsms[cpsms["status_group"] == "NO_STATUS"]
        amount = lambda df: float(pd.to_numeric(df.get("total_amount", pd.Series(dtype=float)), errors="coerce").fillna(0).sum())
        k1, k2, k3, k4, k5, k6 = st.columns(6)
        k1.metric(tr("Process Completed", "प्रक्रिया पूर्ण यादी"), f"{len(completed):,}", cr(amount(completed)))
        k2.metric(tr("Rejected", "नामंजूर"), f"{len(rejected_rows):,}", cr(amount(rejected_rows)))
        k3.metric(tr("Returned", "परत आलेले"), f"{len(returned_rows):,}", cr(amount(returned_rows)))
        k4.metric(tr("No Status in Source", "मूळ फाइलमध्ये स्थिती नाही"), f"{len(no_status):,}", cr(amount(no_status)))
        k5.metric(tr("Pending", "प्रलंबित"), f"{len(pending_rows):,}", cr(amount(pending_rows)))
        reused = int(read_df("SELECT COUNT(*) AS n FROM (SELECT cpsms_beneficiary_code FROM cpsms_payment_records WHERE cpsms_beneficiary_code IS NOT NULL AND TRIM(cpsms_beneficiary_code) <> '' GROUP BY cpsms_beneficiary_code HAVING COUNT(*) > 1) AS duplicate_codes").iloc[0, 0])
        k6.metric(tr("Repeated CPSMS Codes", "पुनरावृत्ती CPSMS कोड"), f"{reused:,}")
        if reused:
            st.warning(tr("One CPSMS Beneficiary Code is reused in more than one category row. Both rows are retained; verify this identifier before using an Application / DPR mapping.", "एक CPSMS Beneficiary Code एकापेक्षा जास्त प्रवर्ग नोंदीत वापरलेला आढळला. दोन्ही नोंदी जतन केल्या आहेत; Application / DPR मॅपिंगपूर्वी हा कोड पडताळा."))
            duplicate_codes = read_df("SELECT cpsms_beneficiary_code AS 'CPSMS Beneficiary Code', COUNT(*) AS 'Rows', GROUP_CONCAT(DISTINCT category) AS 'Categories' FROM cpsms_payment_records GROUP BY cpsms_beneficiary_code HAVING COUNT(*)>1")
            st.dataframe(duplicate_codes, use_container_width=True, hide_index=True)
        st.caption(tr(
            "The three category-wise PAY workbooks are treated as process-completed lists based on your confirmation. Their source sheets do not contain UTR, payment date or a bank-credit flag. The separate all-payment file has 1,915 rows with blank status; these are NOT automatically labelled as paid, pending or failed.",
            "तुमच्या पुष्टीवरून तीन प्रवर्गनिहाय PAY फाइल्स प्रक्रिया पूर्ण यादी म्हणून दाखवल्या आहेत. मूळ शीटमध्ये UTR, पेमेंट दिनांक किंवा बँक जमा पुष्टी नाही. स्वतंत्र All Payment फाइलमधील 1,915 नोंदींची स्थिती रिकामी आहे; त्यांना आपोआप Paid, Pending किंवा Failed समजलेले नाही."
        ))
        tab_summary, tab_completed, tab_failed, tab_pending, tab_unclassified = st.tabs([
            tr("Category Summary", "प्रवर्गनिहाय सारांश"), tr("Process Completed Lists", "प्रक्रिया पूर्ण यादी"),
            tr("Rejected / Returned", "नामंजूर / परत आलेले"), tr("Pending", "प्रलंबित"), tr("No Status Records", "स्थिती नसलेल्या नोंदी")
        ])
        with tab_summary:
            summary = get_fund_snapshot()["cpsms_by_category"]
            st.dataframe(summary, use_container_width=True, hide_index=True)
            show_downloads(summary, "PMAY_CPSMS_Payment_Category_Summary.xlsx")
        display_columns = ["cpsms_beneficiary_code", "application_no", "dpr_no", "beneficiary_name", "father_husband_name", "category", "district", "address_line_1", "address_line_2", "centre_share_amount", "state_share_amount", "total_amount", "status_group", "payment_date", "transaction_reference", "source_file"]
        labels = {
            "cpsms_beneficiary_code": "CPSMS Beneficiary Code", "beneficiary_name": "Beneficiary Name",
            "application_no": "PMAY Application Number", "dpr_no": "DPR No", "payment_date": "Payment Date", "transaction_reference": "Transaction / UTR Reference",
            "father_husband_name": "Father / Husband Name", "category": "Category", "district": "District",
            "address_line_1": "Address 1", "address_line_2": "Address 2", "centre_share_amount": "Centre Share (₹)",
            "state_share_amount": "State Share (₹)", "total_amount": "Total Amount (₹)",
            "status_group": "Payment File Status", "source_file": "Source File"
        }
        with tab_completed:
            view = completed[display_columns].rename(columns=labels)
            st.dataframe(view, use_container_width=True, hide_index=True)
            show_downloads(view, "PMAY_CPSMS_Process_Completed_List.xlsx")
        with tab_failed:
            view = cpsms[cpsms["status_group"].isin(["REJECTED", "RETURNED"])][display_columns].rename(columns=labels)
            st.dataframe(view, use_container_width=True, hide_index=True)
            show_downloads(view, "PMAY_CPSMS_Failed_Returned_List.xlsx")
        with tab_pending:
            view = pending_rows[display_columns].rename(columns=labels)
            st.dataframe(view, use_container_width=True, hide_index=True)
            show_downloads(view, "PMAY_CPSMS_Pending_List.xlsx")
        with tab_unclassified:
            view = no_status[display_columns].rename(columns=labels)
            st.dataframe(view, use_container_width=True, hide_index=True)
            show_downloads(view, "PMAY_CPSMS_No_Status_List.xlsx")
    else:
        st.info(tr("No CPSMS payment files have been imported yet. Upload the four payment workbooks above.", "CPSMS पेमेंट फाइल्स अद्याप आयात केलेल्या नाहीत. वरील चार पेमेंट वर्कबुक अपलोड करा."))

    payments = read_df("SELECT * FROM payments ORDER BY application_no, installment")
    if not payments.empty:
        st.markdown(f"#### {tr('Application-linked payment transactions', 'अर्ज क्रमांकाशी जोडलेले पेमेंट व्यवहार')}")
        st.dataframe(payments, use_container_width=True, hide_index=True)
        show_downloads(payments, "PMAY_Application_Linked_Payments.xlsx")

if page == "Financial Monitoring":
    st.markdown(f"### {tr('Fund Requirement, Receipt & Expenditure', 'निधी आवश्यकता, प्राप्ती व खर्च')}")
    st.write(tr(
        "Track DPR-based estimated fund requirement, actual fund receipts and day-to-day beneficiary transfers in one ledger.",
        "DPR नुसार अंदाजित निधी आवश्यकता, प्रत्यक्ष प्राप्त निधी आणि लाभार्थ्यांना दररोज केलेले हस्तांतरण एकाच नोंदवहीत पाहा."
    ))
    snap = get_fund_snapshot()
    top = st.columns(5)
    top[0].metric(tr("Total Fund Requirement", "एकूण निधी आवश्यकता"), cr(snap["requirement"]))
    top[1].metric(tr("Fund Received", "प्राप्त निधी"), cr(snap["received"]))
    top[2].metric(tr("Process Completed / Expenditure", "प्रक्रिया पूर्ण / खर्च"), cr(snap["expenditure"]))
    top[3].metric(tr("Available Fund Balance", "उपलब्ध निधी शिल्लक"), cr(snap["balance"]))
    top[4].metric(tr("Balance Requirement / Gap", "उर्वरित आवश्यकता / तूट"), cr(snap["funding_gap"]))
    st.caption(tr(
        f"Planning rate: ₹{snap['rate']:,.0f} per DPR-listed beneficiary. This is the configurable planning assumption you specified, not an independently verified sanction rate.",
        f"नियोजन दर: DPR मधील प्रति लाभार्थी ₹{snap['rate']:,.0f}. हा तुम्ही दिलेला बदलता येणारा नियोजन दर आहे; स्वतंत्रपणे पडताळलेला मंजुरी दर नाही."
    ))

    tab_dash, tab_entry, tab_ledger = st.tabs([
        tr("Fund Dashboard & DPR Statement", "निधी डॅशबोर्ड व DPR विवरण"),
        tr("Daily Entry / Excel Import", "दैनंदिन नोंद / Excel आयात"),
        tr("Fund Transaction Ledger", "निधी व्यवहार नोंदवही"),
    ])
    with tab_dash:
        left, right = st.columns([1.25, 1])
        with left:
            st.markdown(f"#### {tr('DPR-wise Fund Requirement', 'DPR निहाय निधी आवश्यकता')}")
            if not snap["dpr_df"].empty:
                show_df = snap["dpr_df"].copy()
                for col in ["Fund Requirement (₹)", "Fund Received (₹)", "Expenditure (₹)", "Balance (₹)"]:
                    show_df[col] = show_df[col].map(lambda v: f"₹{v:,.2f}" if pd.notna(v) else tr("Not available", "उपलब्ध नाही"))
                st.dataframe(show_df, use_container_width=True, hide_index=True)
                show_downloads(snap["dpr_df"], "PMAY_BLC_DPR_Fund_Requirement.xlsx")
            else:
                st.info(tr("No approved DPR beneficiary records found.", "मंजूर DPR लाभार्थी नोंदी उपलब्ध नाहीत."))
        with right:
            st.markdown(f"#### {tr('Financial Position', 'आर्थिक स्थिती')}")
            coverage = (snap["received"] / snap["requirement"] * 100) if snap["received"] is not None and snap["requirement"] else None
            paid_ratio = (snap["expenditure"] / snap["received"] * 100) if snap["received"] else None
            st.metric(tr("Requirement Covered by Receipts", "प्राप्त निधीने पूर्ण झालेली आवश्यकता"), f"{coverage:.1f}%" if coverage is not None else tr("Not available", "उपलब्ध नाही"))
            if coverage is not None:
                st.progress(min(max(coverage / 100, 0.0), 1.0))
            st.metric(tr("Utilisation of Received Fund", "प्राप्त निधीचा वापर"), f"{paid_ratio:.1f}%" if paid_ratio is not None else tr("Not available", "उपलब्ध नाही"))
            if paid_ratio is not None:
                st.progress(min(max(paid_ratio / 100, 0.0), 1.0))
            st.metric(tr("Unallocated Receipts", "DPR नुसार न वाटप झालेली प्राप्ती"), cr(snap["unallocated_receipts"]))
            st.metric(tr("Pending Transactions", "प्रलंबित व्यवहार"), cr(snap["pending"]))
            st.metric(tr("Failed / Returned Transactions", "अयशस्वी / परत व्यवहार"), cr(snap["failed"]))
        if snap["cpsms_records"]:
            st.markdown(f"#### {tr('CPSMS Payment File Reconciliation', 'CPSMS पेमेंट फाइल ताळमेळ')}")
            f1, f2, f3, f4 = st.columns(4)
            f1.metric(tr("Completed Process Lists", "प्रक्रिया पूर्ण यादी"), f"{snap['processed_file_records']:,}", cr(snap["processed_file_amount"]))
            f2.metric(tr("Rejected / Returned", "नामंजूर / परत"), f"{snap['failed_file_records']:,}", cr(snap["failed_file_amount"]))
            f3.metric(tr("No Status in Failed Workbook", "Failed फाइलमध्ये स्थिती नाही"), f"{snap['no_status_records']:,}", cr(snap["no_status_file_amount"]))
            f4.metric(tr("Main All-Payment File Value", "मुख्य All Payment फाइल मूल्य"), cr(snap["all_payment_file_amount"]))
            st.caption(tr(
                f"Unallocated completed-process list: {snap['unallocated_processed_records']:,} records / {cr(snap['unallocated_processed_amount'])}. These records will be assigned to a DPR only after a validated CPSMS-to-Application mapping is imported.",
                f"DPR शी मॅप न झालेली प्रक्रिया पूर्ण यादी: {snap['unallocated_processed_records']:,} नोंदी / {cr(snap['unallocated_processed_amount'])}. पडताळलेले CPSMS ते अर्ज क्रमांक मॅपिंग आयात केल्यानंतरच या नोंदी DPR ला जोडल्या जातील."
            ))
            st.dataframe(snap["cpsms_by_category"], use_container_width=True, hide_index=True)
            st.warning(tr(
                f"CPSMS payment lists have no PMAY Application Number / DPR number / transaction date / UTR. Therefore ₹{snap['processed_file_amount']/10000000:,.2f} Cr is included in total process expenditure but remains unallocated at DPR level. Upload an authorised CPSMS-code-to-Application-Number mapping and date/UTR transaction report for beneficiary-wise and day-wise linkage.",
                f"CPSMS पेमेंट यादीत PMAY अर्ज क्रमांक / DPR क्रमांक / व्यवहार दिनांक / UTR नाही. त्यामुळे ₹{snap['processed_file_amount']/10000000:,.2f} कोटी प्रक्रिया खर्चात समाविष्ट आहेत; मात्र DPR निहाय वाटप करता येत नाही. लाभार्थीनिहाय व दिवसनिहाय लिंकिंगसाठी अधिकृत CPSMS Code–Application Number Mapping आणि दिनांक/UTR व्यवहार अहवाल अपलोड करा."
            ))
        st.info(tr(
            f"Opening cumulative fund receipt manually recorded: {cr(snap['opening_receipt_amount'])}. Update this same opening figure in Daily Entry when the cumulative government receipt total changes. Add only subsequent incremental receipts as separate RECEIPT transactions. The opening amount is not allocated to an individual DPR.",
            f"प्रारंभिक एकत्रित प्राप्त निधी मॅन्युअली नोंदविला आहे: {cr(snap['opening_receipt_amount'])}. शासनाकडून प्राप्त झालेली एकूण संचयी रक्कम बदलल्यास Daily Entry मध्ये हीच प्रारंभिक नोंद अपडेट करा. त्यानंतरच्या नवीन प्राप्तीच स्वतंत्र RECEIPT व्यवहार म्हणून नोंदवा. प्रारंभिक रक्कम कोणत्याही एका DPR ला वाटप केलेली नाही."
        ))
        st.caption(tr(
            "Available balance is an indicative dashboard balance: cumulative receipt less payment-process completed lists and successful ledger transfers. The supplied PAY files do not contain UTR/bank-credit confirmation, so this is not a bank-statement balance.",
            "उपलब्ध शिल्लक ही सूचक डॅशबोर्ड गणना आहे: एकत्रित प्राप्त निधी वजा प्रक्रिया पूर्ण पेमेंट यादी आणि यशस्वी ledger हस्तांतरण. दिलेल्या PAY फाइल्समध्ये UTR/बँक जमा पुष्टी नाही; त्यामुळे ही बँक स्टेटमेंटमधील शिल्लक समजू नये."
        ))
        st.markdown(f"#### {tr('DPR-wise Requirement vs Expenditure', 'DPR निहाय आवश्यकता विरुद्ध खर्च')}")
        if not snap["dpr_df"].empty:
            chart_df = snap["dpr_df"].melt(id_vars=["DPR"], value_vars=["Fund Requirement (₹)", "Expenditure (₹)"], var_name="Measure", value_name="Amount")
            fig = px.bar(chart_df, x="DPR", y="Amount", color="Measure", barmode="group", text_auto=".2s")
            fig.update_layout(height=360, yaxis_title="Amount (₹)", xaxis_title="", legend_title="")
            st.plotly_chart(fig, use_container_width=True)
        if not snap["ledger"].empty:
            st.markdown(f"#### {tr('Day-wise Fund Movement', 'दिवसनिहाय निधी हालचाल')}")
            daily = snap["ledger"].copy()
            daily = daily[daily["transaction_id"].astype(str) != "MANUAL-CUMULATIVE-RECEIPT"]
            daily["amount"] = pd.to_numeric(daily["amount"], errors="coerce").fillna(0)
            daily["transaction_date"] = pd.to_datetime(daily["transaction_date"], errors="coerce", dayfirst=True)
            daily = daily.dropna(subset=["transaction_date"])
            if not daily.empty:
                status_low = daily["transaction_status"].fillna("").str.lower()
                success = status_low.str.contains(r"received|credited|success|released|transferred|paid|completed", regex=True)
                daily = daily[success]
                daily_group = daily.groupby([daily["transaction_date"].dt.date, "transaction_type"])["amount"].sum().reset_index(name="Amount")
                daily_group.rename(columns={"transaction_date": "Date", "transaction_type": "Movement"}, inplace=True)
                figd = px.bar(daily_group, x="Date", y="Amount", color="Movement", barmode="group")
                figd.update_layout(height=320, xaxis_title="Date", yaxis_title="Amount (₹)")
                st.plotly_chart(figd, use_container_width=True)
        if not snap["cpsms_daily"].empty:
            st.markdown(f"#### {tr('CPSMS Day-wise Transfers', 'CPSMS दिवसनिहाय हस्तांतरण')}")
            cps_daily = snap["cpsms_daily"].copy()
            cps_daily["payment_date"] = pd.to_datetime(cps_daily["payment_date"], errors="coerce", dayfirst=True)
            cps_daily["total_amount"] = pd.to_numeric(cps_daily["total_amount"], errors="coerce").fillna(0)
            cps_daily = cps_daily.dropna(subset=["payment_date"])
            if not cps_daily.empty:
                cps_daily = cps_daily.groupby(cps_daily["payment_date"].dt.date)["total_amount"].sum().reset_index(name="Amount")
                cps_daily.rename(columns={"payment_date": "Date"}, inplace=True)
                figc = px.bar(cps_daily, x="Date", y="Amount", text_auto=".2s")
                figc.update_layout(height=300, xaxis_title="Date", yaxis_title="Amount (₹)")
                st.plotly_chart(figc, use_container_width=True)
        elif snap["processed_file_records"]:
            st.caption(tr("The supplied category-wise PAY files do not include payment dates. Day-wise transfer charts will populate after a date/UTR transaction report or an approved mapping workbook with Payment Date is imported.", "दिलेल्या प्रवर्गनिहाय PAY फाइल्समध्ये पेमेंट दिनांक नाही. Payment Date असलेला व्यवहार अहवाल किंवा मंजूर mapping Excel आयात केल्यानंतर दिवसनिहाय हस्तांतरण आलेख दिसेल."))
        st.info(tr(
            "Fund requirement uses DPR beneficiary lists as the approved DPR count. Receipts without a DPR number are shown as unallocated. Pending and failed transactions are excluded from expenditure.",
            "निधी आवश्यकता मोजताना DPR लाभार्थी यादीतील संख्या मंजूर DPR संख्या म्हणून वापरली आहे. DPR क्रमांक नसलेली प्राप्ती न वाटप केलेली म्हणून दाखवली आहे. प्रलंबित व अयशस्वी व्यवहार खर्चात धरलेले नाहीत."
        ))

    with tab_entry:
        st.markdown(f"#### {tr('Manual Cumulative Fund Receipt / प्रारंभिक एकत्रित निधी प्राप्ती', 'मॅन्युअल एकत्रित निधी प्राप्ती / प्रारंभिक नोंद')}")
        st.caption(tr(
            "The current cumulative receipt is prefilled as ₹35.91 Cr based on your confirmation. Edit this single figure when your cumulative receipt position changes. Do not add the same cumulative total as a new receipt every time.",
            "तुमच्या पुष्टीवरून सध्याची एकत्रित प्राप्ती ₹35.91 कोटी पूर्वभरलेली आहे. एकूण संचयी प्राप्ती बदलल्यास हीच एक नोंद संपादित करा. तीच एकूण रक्कम प्रत्येक वेळी नवीन निधी प्राप्ती म्हणून पुन्हा नोंदवू नका."
        ))
        opening_row = snap.get("opening_receipt_row", {})
        opening_amount_cr = float(snap.get("opening_receipt_amount", 0.0)) / 10_000_000
        try:
            opening_asof = datetime.fromisoformat(str(opening_row.get("transaction_date", ""))).date()
        except Exception:
            opening_asof = datetime.now().date()
        with st.form("manual_cumulative_fund_receipt_form", clear_on_submit=False):
            oc1, oc2 = st.columns(2)
            opening_cr = oc1.number_input(
                tr("Cumulative Fund Received (₹ Crore)", "एकूण संचयी प्राप्त निधी (₹ कोटी)"),
                min_value=0.0, value=opening_amount_cr, step=0.10, format="%.2f", key="manual_opening_receipt_cr"
            )
            opening_asof_date = oc2.date_input(
                tr("Position As On (entry date, not bank transaction date)", "स्थिती दिनांक (नोंदीचा दिनांक; बँक व्यवहार दिनांक नव्हे)"),
                value=opening_asof, key="manual_opening_receipt_asof"
            )
            or1, or2 = st.columns(2)
            opening_source = or1.text_input(
                tr("Funding Source (optional)", "निधी स्रोत (ऐच्छिक)"),
                value=str(opening_row.get("funding_source") or "Manual aggregate receipt"), key="manual_opening_receipt_source"
            )
            opening_order = or2.text_input(
                tr("Sanction / Receipt Reference (optional)", "मंजुरी / प्राप्ती संदर्भ (ऐच्छिक)"),
                value=str(opening_row.get("sanction_order") or ""), key="manual_opening_receipt_order"
            )
            opening_note = st.text_input(
                tr("Remarks", "शेरा"),
                value=str(opening_row.get("remarks") or "Cumulative fund receipt as manually confirmed by the office."), key="manual_opening_receipt_note"
            )
            save_opening = st.form_submit_button(tr("Update Cumulative Fund Received", "एकत्रित प्राप्त निधी अपडेट करा"), use_container_width=True)
        if save_opening:
            if opening_cr < 0:
                st.error(tr("Enter a valid amount.", "योग्य रक्कम टाका."))
            else:
                now_stamp = datetime.now().astimezone().isoformat(timespec="seconds")
                with connect(DB_PATH) as conn:
                    conn.execute(
                        """INSERT INTO fund_transactions(
                            transaction_id,transaction_type,transaction_date,amount,application_no,dpr_no,installment,
                            transaction_status,reference_no,funding_source,sanction_order,remarks,source_file,created_by,created_at,updated_at
                        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(transaction_id) DO UPDATE SET
                            transaction_date=excluded.transaction_date, amount=excluded.amount,
                            transaction_status='Received', funding_source=excluded.funding_source,
                            sanction_order=excluded.sanction_order, remarks=excluded.remarks,
                            source_file=excluded.source_file, updated_at=excluded.updated_at""",
                        (
                            "MANUAL-CUMULATIVE-RECEIPT", "RECEIPT", opening_asof_date.isoformat(),
                            float(opening_cr) * 10_000_000, "", "", "", "Received",
                            "MANUAL-CUMULATIVE-RECEIPT", opening_source.strip(), opening_order.strip(),
                            opening_note.strip(), "Manual Opening Fund Receipt", "Manual Entry", now_stamp, now_stamp
                        )
                    )
                st.success(tr("Cumulative fund receipt updated. This replaces the previous opening figure; it does not create a second receipt.", "एकत्रित प्राप्त निधी अपडेट झाला. ही नोंद मागील प्रारंभिक आकड्याची जागा घेते; दुसरी स्वतंत्र प्राप्ती तयार होत नाही."))
                st.rerun()
        st.divider()
        st.markdown(f"#### {tr('Planning Rate', 'नियोजन दर')}")
        rate_col, rate_btn_col = st.columns([2, 1])
        new_rate = rate_col.number_input(tr("Assistance per DPR-approved beneficiary (₹)", "DPR मंजूर प्रति लाभार्थी नियोजन रक्कम (₹)"), min_value=0.0, value=float(snap["rate"]), step=10000.0, key="fund_assistance_rate")
        if rate_btn_col.button(tr("Save Rate", "दर जतन करा"), use_container_width=True):
            with connect(DB_PATH) as conn:
                conn.execute("INSERT INTO fund_settings(setting_key,setting_value,updated_at) VALUES('assistance_per_beneficiary',?,?) ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value,updated_at=excluded.updated_at", (str(new_rate), datetime.now().astimezone().isoformat(timespec="seconds")))
            st.success(tr("Planning rate saved.", "नियोजन दर जतन केला."))
            st.rerun()
        st.divider()
        st.markdown(f"#### {tr('Record an Additional Receipt or Beneficiary Transfer', 'अतिरिक्त निधी प्राप्ती किंवा लाभार्थी हस्तांतरण नोंदवा')}")
        st.caption(tr("Use RECEIPT here only for additional receipts after the cumulative opening figure. Do not enter the ₹35.91 Cr cumulative figure again.", "येथे RECEIPT निवडल्यास प्रारंभिक एकत्रित रकमेव्यतिरिक्त नवीन प्राप्तीच नोंदवा. ₹35.91 कोटींची संचयी रक्कम पुन्हा नोंदवू नका."))
        tx_type_ui = st.radio(tr("Transaction Type", "व्यवहार प्रकार"), ["RECEIPT", "DISBURSEMENT"], format_func=lambda x: tr("Fund Receipt / निधी प्राप्त", "निधी प्राप्त") if x == "RECEIPT" else tr("Beneficiary Transfer / लाभार्थी हस्तांतरण", "लाभार्थी हस्तांतरण"), horizontal=True, key="fund_manual_type")
        with st.form("fund_manual_entry_form", clear_on_submit=True):
            tx_date = st.date_input(tr("Transaction Date", "व्यवहार दिनांक"), value=datetime.now().date())
            amount = st.number_input(tr("Amount (₹)", "रक्कम (₹)"), min_value=0.0, step=10000.0)
            app_no = ""
            dpr_no = ""
            installment = ""
            source = ""
            sanction = ""
            if tx_type_ui == "RECEIPT":
                r1, r2 = st.columns(2)
                source = r1.text_input(tr("Funding Source (Central / State / Other)", "निधी स्रोत (केंद्र / राज्य / इतर)"))
                sanction = r2.text_input(tr("Sanction / Release Order No.", "मंजुरी / निधी वितरण आदेश क्रमांक"))
                dpr_values = ["Unallocated"] + [str(x) for x in read_df("SELECT DISTINCT dpr_no FROM beneficiary_dpr ORDER BY CAST(dpr_no AS INTEGER)")["dpr_no"].tolist()]
                selected_receipt_dpr = st.selectbox(tr("DPR Allocation (optional)", "DPR वाटप (ऐच्छिक)"), dpr_values)
                dpr_no = "" if selected_receipt_dpr == "Unallocated" else selected_receipt_dpr
                status_options = ["Received", "Pending", "Returned"]
                tx_status = st.selectbox(tr("Receipt Status", "प्राप्ती स्थिती"), status_options)
            else:
                r1, r2 = st.columns(2)
                app_no = r1.text_input(tr("Beneficiary Application Number", "लाभार्थी अर्ज क्रमांक"))
                installment = r2.selectbox(tr("Installment", "हप्ता"), ["1st Installment", "2nd Installment", "3rd Installment", "Other"])
                dpr_values = ["Not specified"] + [str(x) for x in read_df("SELECT DISTINCT dpr_no FROM beneficiary_dpr ORDER BY CAST(dpr_no AS INTEGER)")["dpr_no"].tolist()]
                selected_pay_dpr = st.selectbox(tr("DPR Number", "DPR क्रमांक"), dpr_values)
                dpr_no = "" if selected_pay_dpr == "Not specified" else selected_pay_dpr
                status_options = ["Paid", "Pending", "Failed", "Returned"]
                tx_status = st.selectbox(tr("Transfer Status", "हस्तांतरण स्थिती"), status_options)
            reference = st.text_input(tr("UTR / Transaction / Receipt Reference (recommended for duplicate control)", "UTR / व्यवहार / पावती संदर्भ (Duplicate टाळण्यासाठी आवश्यकतेने भरा)"))
            remarks = st.text_input(tr("Remarks", "शेरा"))
            created_by = st.text_input(tr("Entered By / Officer", "नोंद करणारे अधिकारी"))
            submitted_fund = st.form_submit_button(tr("Save Transaction", "व्यवहार जतन करा"), use_container_width=True)
        if submitted_fund:
            if amount <= 0:
                st.error(tr("Enter an amount greater than zero.", "शून्यापेक्षा जास्त रक्कम टाका."))
            elif tx_type_ui == "DISBURSEMENT" and not app_no.strip():
                st.error(tr("Application Number is required for a beneficiary transfer.", "लाभार्थी हस्तांतरणासाठी अर्ज क्रमांक आवश्यक आहे."))
            elif tx_type_ui == "DISBURSEMENT" and scalar("SELECT COUNT(*) FROM applications WHERE application_no=?", (app_no.strip(),)) == 0 and scalar("SELECT COUNT(*) FROM beneficiaries WHERE application_no=?", (app_no.strip(),)) == 0:
                st.error(tr("Application Number was not found in the imported PMAY master data.", "आयात केलेल्या PMAY मास्टर डेटामध्ये हा अर्ज क्रमांक आढळला नाही."))
            elif not reference.strip():
                st.error(tr("Enter a UTR / transaction / receipt reference to prevent duplicate financial entries.", "Duplicate आर्थिक नोंद टाळण्यासाठी UTR / व्यवहार / पावती संदर्भ भरा."))
            else:
                row = {
                    "Transaction Type": tx_type_ui, "Transaction Date": tx_date.isoformat(), "Amount": amount,
                    "Application Number": app_no.strip(), "DPR No": dpr_no, "Installment": installment,
                    "Transaction Status": tx_status, "Transaction ID": reference.strip(),
                    "Funding Source": source, "Sanction Order": sanction, "Remarks": remarks,
                }
                if tx_type_ui == "DISBURSEMENT" and not dpr_no:
                    matches = read_df("SELECT dpr_no FROM beneficiary_dpr WHERE application_no=?", (app_no.strip(),))
                    if len(matches) == 1:
                        row["DPR No"] = str(matches.iloc[0]["dpr_no"])
                result = import_dataframe(DB_PATH, pd.DataFrame([row]), f"Manual_Fund_Entry_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx", "fund_ledger")
                if result.get("errors", 0):
                    st.error(result.get("notes", "Fund transaction could not be saved."))
                else:
                    st.success(tr("Fund transaction saved and audit trail updated.", "निधी व्यवहार जतन झाला व लेखापरीक्षण नोंद अपडेट झाली."))
                    st.rerun()
        st.divider()
        st.markdown(f"#### {tr('Import Daily Fund / Payment Excel', 'दैनंदिन निधी / पेमेंट Excel आयात करा')}")
        st.download_button(tr("Download Fund Ledger Excel Template", "Fund Ledger Excel नमुना डाउनलोड करा"), make_fund_template(), file_name="PMAY_BLC_Fund_Ledger_Template.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        fund_upload = st.file_uploader(tr("Upload Fund Receipt / Beneficiary Transfer Excel", "निधी प्राप्ती / लाभार्थी हस्तांतरण Excel अपलोड करा"), type=["xls", "xlsx", "csv"], accept_multiple_files=True, key="fund_ledger_upload")
        if fund_upload:
            processed_hashes = st.session_state.setdefault("fund_upload_hashes", set())
            results = []
            for file in fund_upload:
                payload = file.getvalue()
                digest = hashlib.sha256(file.name.encode("utf-8") + payload).hexdigest()
                if digest in processed_hashes:
                    continue
                try:
                    results.extend(import_file(DB_PATH, file.name, payload))
                    processed_hashes.add(digest)
                except Exception as exc:
                    results.append({"file_name": file.name, "status": "Failed", "notes": str(exc)})
            if results:
                st.dataframe(pd.DataFrame(results), use_container_width=True, hide_index=True)
                st.rerun()
            else:
                st.success(tr("These files were already imported in this session.", "या फाइल्स या सत्रात आधीच आयात केल्या आहेत."))
        st.caption(tr(
            "PMAY Payment Excel with Application Number + Payment Status is also imported by the normal Excel Auto Import page and mirrored to this fund ledger. Use a unique UTR/Transaction ID in manual entries and Excel to prevent duplicate transfers.",
            "Application Number + Payment Status असलेली PMAY Payment Excel सामान्य Excel Auto Import मधूनही आयात होऊन या निधी नोंदवहीत जोडली जाते. Duplicate हस्तांतरण टाळण्यासाठी मॅन्युअल नोंदी व Excel मध्ये अद्वितीय UTR/Transaction ID वापरा."
        ))

    with tab_ledger:
        ledger = snap["ledger"].copy()
        if ledger.empty:
            st.info(tr("No fund receipts or beneficiary transfers have been recorded yet.", "अद्याप निधी प्राप्ती किंवा लाभार्थी हस्तांतरणाची नोंद झालेली नाही."))
        else:
            filter_type = st.selectbox(tr("Ledger Filter", "नोंदवही फिल्टर"), ["All", "RECEIPT", "DISBURSEMENT"])
            if filter_type != "All":
                ledger = ledger[ledger["transaction_type"] == filter_type]
            display = ledger.rename(columns={
                "transaction_type": tr("Type", "प्रकार"), "transaction_date": tr("Date", "दिनांक"),
                "amount": tr("Amount (₹)", "रक्कम (₹)"), "application_no": tr("Application Number", "अर्ज क्रमांक"),
                "dpr_no": "DPR", "installment": tr("Installment", "हप्ता"),
                "transaction_status": tr("Status", "स्थिती"), "reference_no": tr("Reference / UTR", "संदर्भ / UTR"),
                "funding_source": tr("Funding Source", "निधी स्रोत"), "sanction_order": tr("Sanction Order", "मंजुरी आदेश"),
                "remarks": tr("Remarks", "शेरा"), "source_file": tr("Source File", "स्रोत फाइल"),
            })
            st.dataframe(display, use_container_width=True, hide_index=True)
            show_downloads(display, "PMAY_BLC_Fund_Transaction_Ledger.xlsx")

elif page == "Officer PDF Reports / Print":
    st.subheader(tr("Officer-ready PDF Reports & Print", "अधिकाऱ्यांसाठी PDF अहवाल व प्रिंट"))
    st.write(tr(
        "Prepare a clean, single-page A4 landscape officer report. The print version uses vector progress bars and compact DPR / financial summaries. In the browser print dialog choose Save as PDF, A4, Landscape, Default scale, Background graphics ON, and Headers and footers OFF.",
        "स्वच्छ, एकाच A4 Landscape पानात बसणारा अधिकारी अहवाल तयार करा. प्रिंट आवृत्तीत SVG रंगीत प्रगती पट्ट्या, DPR सारांश व निधी स्थिती समाविष्ट आहे. Browser Print Dialog मध्ये Save as PDF, Paper A4, Layout Landscape, Scale Default, Background graphics ON आणि Headers and footers OFF निवडा."
    ))
    st.download_button(
        tr("Download Taluka Operational PDF (No Grand Total)", "तालुकानिहाय कार्यवाही PDF डाउनलोड (एकूण बेरीज नाही)"),
        data=build_taluka_operational_pdf(DB_PATH),
        file_name=f"PMAY_NMRDA_Taluka_Operational_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
        mime="application/pdf",
        key="officer_taluka_operational_pdf",
        use_container_width=True,
    )
    st.divider()
    report_options = ["Executive Dashboard", "DPR-wise Progress", "Geo-tagging Progress", "Payment & Fund Status", "Fund Requirement & Expenditure"]
    report_kind = st.selectbox(
        tr("Report Format", "अहवालाचा प्रकार"), report_options,
        format_func=lambda v: {
            "Executive Dashboard": tr("Executive Dashboard – Applications, DPR, Geo-tagging & Fund", "कार्यकारी आढावा – अर्ज, DPR, जिओ-टॅगिंग व निधी"),
            "DPR-wise Progress": tr("DPR-wise Progress Statement", "DPR निहाय प्रगती अहवाल"),
            "Geo-tagging Progress": tr("Geo-tagging & Construction Stage Report", "जिओ-टॅगिंग व बांधकाम टप्पा अहवाल"),
            "Payment & Fund Status": tr("Payment & Fund Status Report", "पेमेंट व निधी स्थिती अहवाल"),
            "Fund Requirement & Expenditure": tr("DPR Fund Requirement & Expenditure Statement", "DPR निधी आवश्यकता व खर्च विवरण")
        }[v], key="officer_pdf_report_kind"
    )
    dpr_values = ["All"] + sorted(read_df("SELECT DISTINCT dpr_no FROM beneficiary_dpr WHERE dpr_no IS NOT NULL AND dpr_no<>''")["dpr_no"].astype(str).tolist(), key=lambda x: int(x) if x.isdigit() else 999)
    selected_dpr = st.selectbox(tr("DPR Filter", "DPR फिल्टर"), dpr_values,
                                format_func=lambda x: tr("All DPRs", "सर्व DPR") if x == "All" else f"DPR {x}", key="officer_pdf_dpr")
    if st.button(tr("Generate / Refresh Report Preview", "अहवाल पूर्वदृश्य तयार करा / अपडेट करा"), use_container_width=True, key="build_officer_pdf"):
        st.session_state["officer_pdf_html"] = build_report_html(DB_PATH, ROOT, report_kind, selected_dpr, False, [], lang)
        st.session_state["officer_pdf_file_name"] = f"PMAY_NMRDA_{report_kind.replace(' ', '_')}_{datetime.now().strftime('%Y%m%d_%H%M')}.html"
    report_html = st.session_state.get("officer_pdf_html")
    if report_html:
        st.success(tr("Report preview is ready. Click Print / Save as PDF inside the preview and choose Save as PDF.", "अहवाल पूर्वदृश्य तयार आहे. पूर्वदृश्यातील Print / Save as PDF दाबून Save as PDF निवडा."))
        components.html(report_html, height=1080, scrolling=True)
        st.info(tr(
            "Print setup: Paper size A4 · Layout Landscape · Scale Default / 100% · Margins Default · Background graphics ON · Headers and footers OFF. Executive Dashboard is designed for one A4 page; an optional photo appendix may add pages.",
            "प्रिंट सेटिंग: Paper size A4 · Layout Landscape · Scale Default / 100% · Margins Default · Background graphics ON · Headers and footers OFF. Executive Dashboard एकाच A4 पानासाठी तयार केला आहे; फोटो Appendix निवडल्यास अतिरिक्त पाने लागू शकतात."
        ))
        st.download_button(
            tr("Download Printable HTML Copy", "प्रिंटसाठी HTML प्रत डाउनलोड करा"),
            data=report_html.encode("utf-8"),
            file_name=st.session_state.get("officer_pdf_file_name", "PMAY_NMRDA_Officer_Report.html"),
            mime="text/html",
            use_container_width=True
        )
    else:
        st.info(tr("Select the report type and DPR filter, then click Generate / Refresh Report Preview.", "अहवालाचा प्रकार व DPR फिल्टर निवडून Generate / Refresh Report Preview दाबा."))
    st.caption(tr(
        "The report uses data currently imported into the local database. Payment figures are not fabricated: the financial section will state that Payment Excel is missing until an official payment report is imported. The supplied PMAY 1.0 sample layout is a visual reference; PMAY 1.0 figures are not in the current BLC PMAY 2.0 dataset.",
        "अहवालात स्थानिक डेटाबेसमध्ये आयात केलेली माहिती वापरली जाते. पेमेंट आकडे बनवून दाखवले जाणार नाहीत: अधिकृत Payment Excel आयात होईपर्यंत आर्थिक विभागात पेमेंट फाइल उपलब्ध नसल्याचे नमूद केले जाईल. PMAY 1.0 स्क्रीनशॉट दृश्य संदर्भ म्हणून वापरला आहे; सध्याच्या PMAY 2.0 BLC डेटामध्ये PMAY 1.0 चे आकडे उपलब्ध नाहीत."
    ))

elif page == "Citizen Status Lookup":
    # Citizen mode masks by default. Authorized officers can temporarily reveal full values.
    pii_unlocked = _render_pii_access_control("citizen")
    st.markdown(f"""
    <div class="citizen-page-banner">
      <div class="citizen-eyebrow">NMRDA • PMAY 2.0 • CITIZEN SERVICES</div>
      <div class="citizen-page-title">{tr('Citizen Application Status','नागरिक अर्ज स्थिती')}</div>
      <p class="citizen-page-subtitle">{tr('Check your application status, beneficiary details, construction progress and available payment records in one place.','आपल्या अर्जाची स्थिती, लाभार्थी तपशील, बांधकाम प्रगती आणि उपलब्ध पेमेंट नोंदी एकाच ठिकाणी तपासा.')}</p>
    </div>
    """, unsafe_allow_html=True)

    st.markdown(f"""
    <div class="citizen-section-kicker">{tr('Find your application','आपला अर्ज शोधा')}</div>
    <p class="citizen-search-helper">{tr('Search with any one detail below. For the most accurate result, use your Application Number or registered mobile number.','खालीलपैकी कोणतीही एक माहिती वापरून शोधा. अचूक निकालासाठी अर्ज क्रमांक किंवा नोंदणीकृत मोबाईल क्रमांक वापरा.')}</p>
    """, unsafe_allow_html=True)
    st.warning(tr(
        "Privacy notice: Citizen mode masks full mobile and Aadhaar numbers. An authorized officer may unlock full values for up to 15 minutes using the configured access password. Do not expose this local officer dashboard publicly without approved authentication, OTP, HTTPS and security controls.",
        "गोपनीयता सूचना: Citizen mode मध्ये मोबाईल व Aadhaar क्रमांक default masked राहतात. अधिकृत अधिकारी configured password वापरून १५ मिनिटांसाठी पूर्ण क्रमांक पाहू शकतात. मंजूर authentication, OTP, HTTPS व security controls शिवाय हा officer dashboard सार्वजनिक करू नका."
    ))

    search_mode = st.radio(
        tr("Choose search method", "शोधण्याची पद्धत निवडा"),
        ["Application Number", "Mobile Number", "Applicant Name"],
        format_func=lambda v: {
            "Application Number": tr("Application Number / अर्ज क्रमांक", "अर्ज क्रमांक / Application Number"),
            "Mobile Number": tr("Registered Mobile Number / नोंदणीकृत मोबाईल", "नोंदणीकृत मोबाईल क्रमांक / Mobile Number"),
            "Applicant Name": tr("Applicant Name / अर्जदाराचे नाव", "अर्जदाराचे नाव / Applicant Name"),
        }[v],
        horizontal=True,
        key="citizen_search_mode"
    )
    placeholder = {
        "Application Number": tr("Enter exact application number", "अर्ज क्रमांक टाका"),
        "Mobile Number": tr("Enter registered 10-digit mobile number", "नोंदणीकृत 10 अंकी मोबाईल क्रमांक टाका"),
        "Applicant Name": tr("Enter applicant name (at least 3 characters)", "अर्जदाराचे नाव टाका (किमान ३ अक्षरे)"),
    }[search_mode]
    with st.form("citizen_status_lookup_form", clear_on_submit=False):
        input_col, button_col = st.columns([4, 1], vertical_alignment="bottom")
        with input_col:
            lookup_value = st.text_input(tr("Search value", "शोधासाठी माहिती"), placeholder=placeholder, max_chars=100, label_visibility="visible")
        with button_col:
            submitted = st.form_submit_button(tr("Search Application", "अर्ज शोधा"), use_container_width=True)

    def _digits_only(value: object) -> str:
        return "".join(ch for ch in str(value or "") if ch.isdigit())

    def _mobile_key(value: object) -> str:
        digits = _digits_only(value)
        return digits[-10:] if len(digits) >= 10 else digits

    def _safe_text(value: object, fallback: str = "—") -> str:
        try:
            if value is None or pd.isna(value):
                return html_lib.escape(fallback)
        except (TypeError, ValueError):
            pass
        value_text = str(value).strip()
        if not value_text or value_text.casefold() in {"nan", "none", "nat"}:
            value_text = fallback
        return html_lib.escape(value_text)

    def _detail_panel(title: str, items: list[tuple[str, object]]) -> str:
        cells = "".join(
            f'<div class="citizen-detail-item"><div class="citizen-detail-label">{_safe_text(label)}</div><div class="citizen-detail-value">{_safe_text(value)}</div></div>'
            for label, value in items
        )
        return f'<div class="citizen-detail-panel"><div class="citizen-detail-panel-title">{_safe_text(title)}</div><div class="citizen-detail-grid">{cells}</div></div>'

    if st.session_state.get("citizen_lookup_mode") not in (None, search_mode):
        st.session_state.pop("citizen_lookup_matches", None)
        st.session_state.pop("citizen_selected_application", None)

    if submitted:
        st.session_state.pop("citizen_lookup_matches", None)
        st.session_state.pop("citizen_selected_application", None)
        st.session_state["citizen_lookup_submitted_valid"] = False
        query = (lookup_value or "").strip()
        if not query:
            st.error(tr("Please enter a search value.", "कृपया शोधासाठी माहिती टाका."))
        elif search_mode == "Mobile Number" and len(_mobile_key(query)) != 10:
            st.error(tr("Enter a valid 10-digit mobile number. Include country code only if needed.", "वैध १० अंकी मोबाईल क्रमांक टाका. आवश्यक असल्यास देशकोडसह टाकू शकता."))
        elif search_mode == "Applicant Name" and len(query) < 3:
            st.error(tr("Enter at least 3 characters to search by name.", "नावाने शोधण्यासाठी किमान ३ अक्षरे टाका."))
        else:
            st.session_state["citizen_lookup_submitted_valid"] = True
            records = read_df("""SELECT a.*,
                COALESCE(NULLIF(m.applicant_name,''),NULLIF(a.applicant_name,''),NULLIF(b.name,'')) AS display_name,
                COALESCE(NULLIF(m.mobile_no,''),NULLIF(a.mobile_no,''),NULLIF(b.mobile_no,'')) AS display_mobile,
                b.mobile_no AS beneficiary_mobile_no,
                m.aadhaar_last4, m.aadhaar_ciphertext, m.aadhaar_conflict, m.state AS master_state, m.district AS master_district,
                m.taluka AS master_taluka, m.village AS master_village, m.ward_no AS master_ward,
                m.address AS master_address, m.gender AS master_gender, m.category AS master_category,
                m.father_name AS master_father_name, m.marital_status AS master_marital_status,
                m.religion AS master_religion, m.age AS master_age, m.household_income AS master_household_income,
                m.special_focus_group AS master_special_focus_group, m.application_status AS master_application_status,
                m.geo_stage_summary AS master_geo_stages, m.geo_latest_date AS master_geo_latest,
                m.payment_process_rows AS master_payment_rows, m.payment_process_amount AS master_payment_amount,
                m.payment_status_summary AS master_payment_summary, m.linkage_status AS master_linkage_status,
                m.dpr_list AS dpr_list
                FROM applications a LEFT JOIN beneficiaries b ON b.application_no=a.application_no
                LEFT JOIN beneficiary_master m ON m.application_no=a.application_no
                ORDER BY a.application_no""")
            if search_mode == "Application Number":
                matches = records[records["application_no"].fillna("").astype(str).str.strip().str.casefold() == query.casefold()]
            elif search_mode == "Mobile Number":
                target = _mobile_key(query)
                app_mobile_match = records["mobile_no"].fillna("").map(_mobile_key) == target
                master_mobile_match = records["display_mobile"].fillna("").map(_mobile_key) == target
                ben_mobile_match = records["beneficiary_mobile_no"].fillna("").map(_mobile_key) == target
                matches = records[app_mobile_match | master_mobile_match | ben_mobile_match]
            else:
                needle = query.casefold()
                matches = records[
                    records["display_name"].fillna("").astype(str).str.casefold().str.contains(needle, regex=False)
                ].copy()
                matches["_exact_name"] = matches["display_name"].fillna("").astype(str).str.casefold().eq(needle)
                matches = matches.sort_values(["_exact_name", "display_name"], ascending=[False, True]).drop(columns=["_exact_name"])

            st.session_state["citizen_lookup_matches"] = matches.to_dict("records")
            st.session_state["citizen_lookup_mode"] = search_mode
            st.session_state["citizen_lookup_query"] = query

    saved_matches = st.session_state.get("citizen_lookup_matches", [])
    if saved_matches:
        matches_df = pd.DataFrame(saved_matches)
        st.markdown(f'<div class="citizen-section-kicker">{tr("Search results", "शोध निकाल")}</div><div class="citizen-search-helper">{tr(f"{len(matches_df):,} matching application(s) found.", f"{len(matches_df):,} जुळणारे अर्ज आढळले.")}</div>', unsafe_allow_html=True)
        if len(matches_df) > 100:
            st.info(tr("More than 100 records matched. Refine the name or search using the registered mobile number / application number.", "१०० पेक्षा जास्त नोंदी जुळल्या. नाव अधिक स्पष्ट करा किंवा नोंदणीकृत मोबाईल / अर्ज क्रमांकाने शोधा."))
            matches_df = matches_df.head(100)

        def _masked_mobile(value: object) -> str:
            digits = _digits_only(value)
            return ("XXXXXX" + digits[-4:]) if len(digits) >= 4 else tr("Not available", "उपलब्ध नाही")

        option_ids = matches_df["application_no"].fillna("").astype(str).tolist()
        labels = {}
        for _, candidate in matches_df.iterrows():
            app_id = str(candidate.get("application_no", ""))
            name = str(candidate.get("display_name") or tr("Applicant", "अर्जदार"))
            aadhaar_short = mask_aadhaar(candidate.get("aadhaar_last4"))
            labels[app_id] = f"{name}  •  {app_id}  •  {_masked_mobile(candidate.get('display_mobile'))}  •  {aadhaar_short}"
        selected_app = st.selectbox(
            tr("Select your application", "आपला अर्ज निवडा"), option_ids,
            format_func=lambda x: labels.get(x, x), key="citizen_selected_application"
        ) if option_ids else None

        selected_rows = matches_df[matches_df["application_no"].astype(str) == str(selected_app)] if selected_app else pd.DataFrame()
        if not selected_rows.empty:
            row = selected_rows.iloc[0].to_dict()
            current_raw = get_current_status(row)
            current = current_raw
            if lang == "मराठी":
                current = {"Verified": "पडताळणी पूर्ण", "Pending": "प्रलंबित", "Rejected": "नामंजूर", "Withdrawn": "मागे घेतलेले", "Not Verified": "पडताळणी बाकी", "Received": "अर्ज प्राप्त", "Imported / Status not found": "स्थिती उपलब्ध नाही"}.get(current, current)
            status_class = {
                "Verified": "citizen-status-verified", "Pending": "citizen-status-pending",
                "Rejected": "citizen-status-rejected", "Withdrawn": "citizen-status-withdrawn",
                "Received": "citizen-status-received",
            }.get(current_raw, "citizen-status-unknown")
            display_name = row.get("display_name") or tr("Beneficiary", "लाभार्थी")
            dpr_list = row.get("dpr_list") or ""
            if pii_unlocked:
                mobile_display = str(row.get("display_mobile") or "").strip() or tr("Not available in source", "स्रोत फाइलमध्ये उपलब्ध नाही")
                aadhaar_display = (
                    tr("Conflict – Verify", "विसंगती – पडताळा") if row.get("aadhaar_conflict")
                    else (reveal_aadhaar(DB_PATH, row.get("aadhaar_ciphertext")) or tr("Not available in imported source", "आयात केलेल्या स्रोतामध्ये उपलब्ध नाही"))
                )
                access_key = f"citizen:{selected_app}"
                if st.session_state.get("last_pii_access_key") != access_key:
                    _log_pii_access("FULL_PII_VIEW", str(selected_app), "Citizen Status Lookup")
                    st.session_state["last_pii_access_key"] = access_key
            else:
                mobile_display = _masked_mobile(row.get("display_mobile"))
                aadhaar_display = tr("Conflict – Verify", "विसंगती – पडताळा") if row.get("aadhaar_conflict") else mask_aadhaar(row.get("aadhaar_last4"))

            st.markdown(f"""
            <div class="citizen-result-shell">
              <div class="citizen-result-head">
                <div>
                  <div class="citizen-eyebrow" style="color:#b7791f">{tr('BENEFICIARY RECORD','लाभार्थी नोंद')}</div>
                  <div class="citizen-result-name">{_safe_text(display_name)}</div>
                  <div class="citizen-result-meta">{tr('Application Number','अर्ज क्रमांक')}: <strong>{_safe_text(selected_app)}</strong></div>
                </div>
                <div>
                  <div class="citizen-current-label">{tr('Current application status','अर्जाची सद्यस्थिती')}</div>
                  <span class="citizen-status-badge {status_class}">{_safe_text(current)}</span>
                </div>
              </div>
            </div>
            """, unsafe_allow_html=True)

            metric_cols = st.columns(4)
            metric_cols[0].metric(tr("Current Status", "सद्यस्थिती"), current)
            metric_cols[1].metric(tr("DPR Number(s)", "DPR क्रमांक"), dpr_list or tr("Not mapped", "मॅपिंग उपलब्ध नाही"))
            metric_cols[2].metric(tr("Registered Mobile", "नोंदणीकृत मोबाईल"), mobile_display)
            metric_cols[3].metric(tr("Aadhaar Number", "Aadhaar क्रमांक"), aadhaar_display)

            workflow_one = build_application_workflow(DB_PATH, str(selected_app), include_rejected_withdrawn=True)
            if not workflow_one.empty:
                wf = workflow_one.iloc[0]
                st.markdown(f"<div class='citizen-subsection'><div class='citizen-subsection-title'>{tr('DPR, Geo-tagging, Construction & Payment Workflow','DPR, जिओ-टॅगिंग, बांधकाम व पेमेंट प्रक्रिया')}</div><p class='citizen-subsection-note'>{tr('These are separate processing milestones. They do not overwrite the official PMAY Citizen Application Status.','या स्वतंत्र कार्यवाहीच्या टप्प्यांमुळे अधिकृत PMAY Citizen Application Status बदलत नाही.')}</p></div>", unsafe_allow_html=True)
                wf_cols = st.columns(4)
                wf_cols[0].metric(tr("DPR Status", "DPR स्थिती"), wf["dpr_status"])
                wf_cols[1].metric(tr("Application Geo-tag", "अर्ज जिओ-टॅग"), wf["application_geotag_status"])
                wf_cols[2].metric(tr("Construction Stage", "बांधकाम टप्पा"), wf["construction_stage_status"])
                wf_cols[3].metric(tr("Payment & Process", "पेमेंट व प्रक्रिया"), wf["payment_process_status"])
                st.info(tr(f"Workflow: {wf['verification_dpr_status']} · Next action: {wf['next_action']}", f"कार्यवाही: {wf['verification_dpr_status']} · पुढील कार्यवाही: {wf['next_action']}"))
                if str(wf.get("coordinate_status") or ""):
                    geo_items = [
                        (tr("Application Geo-tag Coordinate Status", "अर्ज जिओ-टॅग निर्देशांक स्थिती"), wf.get("coordinate_status")),
                        (tr("Latitude", "अक्षांश"), wf.get("application_latitude")),
                        (tr("Longitude", "रेखांश"), wf.get("application_longitude")),
                        (tr("Geo-tag Verified By", "जिओ-टॅग पडताळणीकर्ता"), wf.get("application_geo_verified_by")),
                        (tr("Geo-tag Verified Date", "जिओ-टॅग पडताळणी दिनांक"), wf.get("application_geo_verified_date")),
                        (tr("Construction Stage(s)", "बांधकाम टप्पे"), wf.get("stage_list")),
                        (tr("Construction Geo-tag Date", "बांधकाम जिओ-टॅग दिनांक"), wf.get("latest_stage_date")),
                    ]
                    st.markdown(_detail_panel(tr("Matched Geo-tag Details", "जुळवलेला जिओ-टॅग तपशील"), geo_items), unsafe_allow_html=True)

            profile_left = [
                (tr("Applicant Name", "अर्जदाराचे नाव"), display_name),
                (tr("Father / Husband Name", "वडील / पतीचे नाव"), row.get("master_father_name") or row.get("father_name")),
                (tr("Gender", "लिंग"), row.get("master_gender") or row.get("gender")),
                (tr("Category", "प्रवर्ग"), row.get("master_category") or row.get("category")),
                (tr("Age", "वय"), row.get("master_age") or row.get("age")),
                (tr("Marital Status", "वैवाहिक स्थिती"), row.get("master_marital_status") or row.get("marital_status")),
                (tr("Religion", "धर्म"), row.get("master_religion") or row.get("religion")),
                (tr("Household Income", "कुटुंबाचे उत्पन्न"), row.get("master_household_income") or row.get("household_income")),
                (tr("Special Focus Group", "विशेष गट"), row.get("master_special_focus_group") or row.get("special_focus_group")),
            ]
            profile_right = [
                (tr("District", "जिल्हा"), row.get("master_district")),
                (tr("Taluka", "तालुका"), row.get("master_taluka") or row.get("taluka")),
                (tr("Village", "गाव"), row.get("master_village") or row.get("village")),
                (tr("Ward", "वॉर्ड"), row.get("master_ward") or row.get("ward_no")),
                (tr("Address", "पत्ता"), row.get("master_address") or row.get("address")),
                (tr("Submission Date", "अर्ज दिनांक"), row.get("submission_date")),
                (tr("Verification Date", "पडताळणी दिनांक"), row.get("verification_date")),
                (tr("Rejection Reason", "नामंजुरीचे कारण"), row.get("rejected_reason")),
                (tr("Registered Mobile", "नोंदणीकृत मोबाईल"), mobile_display),
                (tr("Aadhaar", "Aadhaar"), aadhaar_display),
            ]
            st.markdown(f"<div class='citizen-subsection'><div class='citizen-subsection-title'>{tr('Beneficiary Profile','लाभार्थी प्रोफाइल')}</div><p class='citizen-subsection-note'>{tr('Personal and address information available in the imported record.','आयात केलेल्या नोंदीतील वैयक्तिक व पत्त्याची माहिती.')}</p></div>", unsafe_allow_html=True)
            detail_cols = st.columns(2)
            with detail_cols[0]:
                st.markdown(_detail_panel(tr("Personal Details", "वैयक्तिक तपशील"), profile_left), unsafe_allow_html=True)
            with detail_cols[1]:
                st.markdown(_detail_panel(tr("Address & Application Details", "पत्ता व अर्ज तपशील"), profile_right), unsafe_allow_html=True)
            st.caption(tr("Full personal numbers are visible only while the authorized-officer access session is unlocked. Every full-value view is audit-logged without storing the numbers in the log.", "पूर्ण वैयक्तिक क्रमांक फक्त अधिकृत अधिकारी प्रवेश सुरू असताना दिसतात. क्रमांक स्वतः log न करता प्रत्येक full-value view ची audit नोंद ठेवली जाते."))

            st.markdown(f"<div class='citizen-subsection'><div class='citizen-subsection-title'>{tr('Application Status Journey','अर्ज स्थितीचा प्रवास')}</div><p class='citizen-subsection-note'>{tr('Shows which application-status records are present in the source files.','स्रोत फाइल्समध्ये कोणत्या अर्ज-स्थितीच्या नोंदी उपलब्ध आहेत ते दाखवते.')}</p></div>", unsafe_allow_html=True)
            status_items = [
                ("Application Received", "अर्ज प्राप्त", bool(row.get("in_received"))),
                ("Verified", "पडताळणी पूर्ण", current_raw == "Verified"),
                ("Pending", "प्रलंबित", current_raw == "Pending"),
                ("Rejected", "नामंजूर", current_raw == "Rejected"),
                ("Withdrawn", "मागे घेतलेला", current_raw == "Withdrawn"),
                ("Not Verified", "पडताळणी बाकी", current_raw == "Not Verified"),
            ]
            status_html = "".join(
                f'<div class="citizen-status-step {"is-found" if found else ""}"><div class="citizen-step-top"><span class="citizen-step-dot"></span><span class="citizen-step-name">{_safe_text(tr(en, mr))}</span></div><div class="citizen-step-state">{_safe_text(tr("Record found", "नोंद उपलब्ध") if found else tr("No record", "नोंद नाही"))}</div></div>'
                for en, mr, found in status_items
            )
            st.markdown(f'<div class="citizen-status-track">{status_html}</div>', unsafe_allow_html=True)

            geo = read_df("SELECT dpr_no,construction_stage,flag,geotagged_date,action_date FROM geo_tags WHERE application_no=? ORDER BY geotagged_date, action_date", (str(selected_app),))
            st.markdown(f"<div class='citizen-subsection'><div class='citizen-subsection-title'>{tr('Geo-tagging & Construction Progress','जिओ-टॅगिंग व बांधकाम प्रगती')}</div><p class='citizen-subsection-note'>{tr('Construction-stage records linked to this application.','या अर्जाशी जोडलेल्या बांधकाम टप्प्यांच्या नोंदी.')}</p></div>", unsafe_allow_html=True)
            if not geo.empty:
                geo = geo.rename(columns={
                    "dpr_no": tr("DPR", "DPR"), "construction_stage": tr("Construction Stage", "बांधकाम टप्पा"),
                    "flag": tr("Verification Flag", "पडताळणी स्थिती"), "geotagged_date": tr("Geo-tag Date", "जिओ-टॅग दिनांक"),
                    "action_date": tr("Action Date", "कारवाई दिनांक")
                })
                st.dataframe(geo, use_container_width=True, hide_index=True)
            else:
                st.markdown(f'<div class="citizen-empty">{tr("No Geo-tagging record is available for this application in the imported files.","अपलोड केलेल्या फाइल्समध्ये या अर्जाची जिओ-टॅगिंग नोंद उपलब्ध नाही.")}</div>', unsafe_allow_html=True)

            payments = read_df("SELECT installment,amount,payment_status,payment_date,remarks FROM payments WHERE application_no=? ORDER BY installment", (str(selected_app),))
            st.markdown(f"<div class='citizen-subsection'><div class='citizen-subsection-title'>{tr('Installment & Payment Details','हप्ता व पेमेंट तपशील')}</div><p class='citizen-subsection-note'>{tr('Individual payment transactions recorded against this application.','या अर्जाविरुद्ध नोंदवलेले स्वतंत्र पेमेंट व्यवहार.')}</p></div>", unsafe_allow_html=True)
            if not payments.empty:
                payments = payments.rename(columns={
                    "installment": tr("Installment", "हप्ता"), "amount": tr("Amount", "रक्कम"),
                    "payment_status": tr("Payment Status", "पेमेंट स्थिती"), "payment_date": tr("Payment Date", "पेमेंट दिनांक"),
                    "remarks": tr("Remarks", "शेरा")
                })
                st.dataframe(payments, use_container_width=True, hide_index=True)
            else:
                st.markdown(f'<div class="citizen-empty">{tr("Installment transaction details are not available for this application yet.","या अर्जासाठी हप्त्यांच्या व्यवहाराची माहिती अद्याप उपलब्ध नाही.")}</div>', unsafe_allow_html=True)

            cpsms_pay = read_df("SELECT category,status_group,total_amount,village,taluka,district,identity_match_status FROM cpsms_payment_records WHERE application_no=? ORDER BY category,status_group", (str(selected_app),))
            if not cpsms_pay.empty:
                st.markdown(f"<div class='citizen-subsection'><div class='citizen-subsection-title'>{tr('CPSMS Payment File Linkage','CPSMS पेमेंट फाइल जोडणी')}</div><p class='citizen-subsection-note'>{tr('Payment-list records linked to this application. A completed-list entry is not independent bank-credit confirmation.','या अर्जाशी जोडलेल्या पेमेंट यादीतील नोंदी. Process Completed यादीतील नोंद ही स्वतंत्र बँक-जमा पुष्टी नाही.')}</p></div>", unsafe_allow_html=True)
                cpsms_pay = cpsms_pay.rename(columns={
                    "category": tr("Category", "प्रवर्ग"), "status_group": tr("Source Payment Status", "स्रोत पेमेंट स्थिती"),
                    "total_amount": tr("Listed Amount (₹)", "यादीतील रक्कम (₹)"), "village": tr("Village", "गाव"),
                    "taluka": tr("Taluka", "तालुका"), "district": tr("District", "जिल्हा"),
                    "identity_match_status": tr("Linkage", "जोडणी")
                })
                st.dataframe(cpsms_pay, use_container_width=True, hide_index=True)
                st.caption(tr("PROCESS_COMPLETED_LIST means present in the supplied category PAY workbook; it is not independent bank-credit confirmation. REJECTED / RETURNED / NO_STATUS are shown separately.", "PROCESS_COMPLETED_LIST म्हणजे दिलेल्या प्रवर्गनिहाय PAY फाइलमध्ये नोंद आहे; ही स्वतंत्र बँक जमा पुष्टी नाही. REJECTED / RETURNED / NO_STATUS स्वतंत्र दाखवले आहेत."))
            payment_register = read_df("SELECT category,centre_share_amount,state_share_amount,total_amount,quality_status,source_row FROM payment_sheet_register WHERE application_no=? ORDER BY category,source_row", (str(selected_app),))
            if not payment_register.empty:
                st.markdown(f"<div class='citizen-subsection'><div class='citizen-subsection-title'>{tr('Payment Sheet Register Entry','पेमेंट शीट नोंद')}</div><p class='citizen-subsection-note'>{tr('Listed amounts only; this source does not prove bank credit.','यादीतील रक्कम; या स्रोतावरून बँक जमा झाल्याची पुष्टी होत नाही.')}</p></div>", unsafe_allow_html=True)
                payment_register = payment_register.rename(columns={
                    "category":tr("Category","प्रवर्ग"), "centre_share_amount":tr("Centre Share (₹)","केंद्र हिस्सा (₹)"),
                    "state_share_amount":tr("State Share (₹)","राज्य हिस्सा (₹)"), "total_amount":tr("Listed Amount (₹)","यादीतील रक्कम (₹)"),
                    "quality_status":tr("Data Check","माहिती तपासणी"), "source_row":tr("Source Row","स्रोत ओळ")
                })
                st.dataframe(payment_register, use_container_width=True, hide_index=True)
            if row.get("master_geo_stages"):
                st.info(tr(f"Construction stages recorded: {row.get('master_geo_stages')}", f"नोंदवलेले बांधकाम टप्पे: {row.get('master_geo_stages')}"))

    elif submitted and st.session_state.get("citizen_lookup_submitted_valid", False):
        st.markdown(f'<div class="citizen-empty"><div style="font-size:1.8rem;margin-bottom:.3rem">⌕</div><strong>{tr("No matching application found","जुळणारा अर्ज आढळला नाही")}</strong><div style="font-size:.83rem;margin-top:.25rem">{tr("Check the details and try again. Application Number search is the most precise option.","माहिती तपासून पुन्हा प्रयत्न करा. अर्ज क्रमांकाने शोधणे हा सर्वात अचूक पर्याय आहे.")}</div></div>', unsafe_allow_html=True)

elif page == "Data Downloads":
    pii_unlocked = _render_pii_access_control("downloads")
    st.subheader(tr("Download Centre", "डेटा डाउनलोड केंद्र"))
    st.write(tr(
        "Large beneficiary and application datasets are not loaded on this page. Choose a download only when you need it; the system will collect the latest imported data and generate the Excel at that time.",
        "मोठा लाभार्थी किंवा अर्ज डेटा हे पान उघडल्यावर लोड केला जात नाही. आवश्यक तेव्हाच डाउनलोड निवडा; त्या वेळी प्रणाली नवीनतम आयात केलेला डेटा एकत्र करून Excel तयार करेल."
    ))
    st.info(tr(
        "Standard exports remain masked. After unlocking authorized-officer access, a separate full Mobile + Aadhaar master export is available. Aadhaar is decrypted only in memory for that requested export; bank-account and IFSC values are not exported.",
        "सामान्य डाउनलोड masked राहतील. अधिकृत अधिकारी प्रवेश सुरू केल्यानंतर स्वतंत्र Full Mobile + Aadhaar Master डाउनलोड उपलब्ध होईल. Aadhaar फक्त मागणी केलेल्या export साठी memory मध्ये decrypt केला जाईल; Bank Account व IFSC export होणार नाहीत."
    ))

    def _lazy_master_export(full_pii: bool = False) -> bytes:
        select_sql = """SELECT master_id,application_no,applicant_name,father_name,gender,category,marital_status,religion,age,household_income,special_focus_group,mobile_no,aadhaar_last4,aadhaar_conflict,state,district,taluka,village,ward_no,address,dpr_list,application_status,application_status_raw,submission_date,verification_date,geo_stage_summary,geo_latest_date,geo_flag_summary,payment_process_rows,payment_process_amount,payment_rejected_rows,payment_returned_rows,payment_unclassified_rows,payment_status_summary,linkage_status,linkage_note,cpsms_codes_json,source_files_json"""
        if full_pii:
            select_sql = select_sql.replace("aadhaar_last4,aadhaar_conflict", "aadhaar_last4,aadhaar_ciphertext,aadhaar_conflict")
        master_cols = [part.strip() for part in select_sql.split(",")]
        qualified_select = ",".join(f"bm.{column}" for column in master_cols)
        master_status_sql = status_case_sql("a")
        df = read_df(f"""SELECT {qualified_select} FROM beneficiary_master bm
            LEFT JOIN applications a ON a.application_no=bm.application_no
            WHERE a.application_no IS NULL OR ({master_status_sql}) NOT IN ('Rejected','Withdrawn')
            ORDER BY CASE WHEN bm.application_no IS NULL OR bm.application_no='' THEN 1 ELSE 0 END, bm.application_no, bm.applicant_name""")
        if full_pii:
            df["aadhaar_number"] = df["aadhaar_ciphertext"].map(lambda value: reveal_aadhaar(DB_PATH, value))
            df = df.drop(columns=["aadhaar_ciphertext", "aadhaar_last4"])
            if "mobile_no" not in df.columns:
                df["mobile_no"] = ""
            _log_pii_access("FULL_PII_MASTER_EXPORT", "", "Data Downloads")
            return export_excel(df, "Officer Full PII Master")
        if "mobile_no" in df.columns:
            df["mobile_no"] = df["mobile_no"].map(mask_mobile)
        if "aadhaar_last4" in df.columns:
            df["aadhaar_last4"] = df["aadhaar_last4"].map(mask_aadhaar)
        return export_excel(df, "Beneficiary Master")

    def _lazy_application_export() -> bytes:
        df = all_application_data()
        if not df.empty and "current_status" in df.columns:
            df = df.loc[~df["current_status"].astype(str).isin({"Rejected", "Withdrawn"})].copy()
        safe_cols = [c for c in ["application_no", "applicant_name", "father_name", "category", "gender", "mobile_no", "district", "taluka", "village", "ward_no", "address", "submission_date", "verification_date", "current_status"] if c in df.columns]
        if "mobile_no" in df.columns:
            df["mobile_no"] = df["mobile_no"].map(mask_mobile)
        return export_excel(df[safe_cols], "Application Status")

    def _lazy_dpr_village_export() -> bytes:
        status_sql = status_case_sql("a")
        df = read_df(f"""SELECT COALESCE(NULLIF(a.taluka,''),'Not Mapped') AS Taluka,
            COALESCE(NULLIF(a.village,''),'Not Mapped') AS Village,
            d.dpr_no AS DPR, COUNT(DISTINCT d.application_no) AS Verified Beneficiaries
            FROM beneficiary_dpr d
            INNER JOIN applications a ON a.application_no=d.application_no
            WHERE ({status_sql})='Verified'
            GROUP BY 1,2,3 ORDER BY 1,2,CAST(d.dpr_no AS INTEGER)""")
        return export_excel(df, "DPR Village")

    def _lazy_geo_export() -> bytes:
        status_sql = status_case_sql("a")
        df = read_df(f"""SELECT g.application_no,g.dpr_no,g.name,g.construction_stage,g.flag,
            g.geotagged_date,g.action_date,g.latitude1,g.longitude1,g.geo_tagger_name,g.construction_site_address
            FROM geo_tags g INNER JOIN applications a ON a.application_no=g.application_no
            WHERE ({status_sql})='Verified'
            ORDER BY g.dpr_no,g.application_no,g.construction_stage""")
        return export_excel(df, "Geo-tagging")

    d1, d2 = st.columns(2)
    with d1:
        st.markdown(f"#### {tr('Single Beneficiary Master', 'एकत्रित लाभार्थी मास्टर')}")
        st.caption(tr("One consolidated row per master profile, including application, DPR, location, status, geo-tag and payment summary fields.", "प्रत्येक मास्टर प्रोफाइलसाठी एक नोंद—अर्ज, DPR, गाव, स्थिती, जिओ-टॅग व पेमेंट सारांशासह."))
        st.download_button(
            tr("Download Single Master Excel", "एकत्रित मास्टर Excel डाउनलोड करा"),
            data=_lazy_master_export,
            file_name="PMAY_NMRDA_Single_Beneficiary_Master.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
            key="lazy_single_master_download"
        )
        if pii_unlocked:
            st.download_button(
                tr("Download Officer Full Mobile + Aadhaar Master", "अधिकारी पूर्ण मोबाईल + Aadhaar मास्टर डाउनलोड करा"),
                data=lambda: _lazy_master_export(full_pii=True),
                file_name="PMAY_NMRDA_Officer_Full_Mobile_Aadhaar_Master.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
                key="lazy_single_master_full_pii_download"
            )
    with d2:
        st.markdown(f"#### {tr('Application Status Register', 'अर्ज स्थिती नोंदवही')}")
        st.caption(tr("Received, verified and pending operational application data, generated only when clicked. Rejected and withdrawn statuses are available only in Citizen Status Lookup.", "प्राप्त, पडताळलेले व प्रलंबित कार्यवाही अर्जांची माहिती—क्लिक केल्यावरच तयार. नामंजूर व मागे घेतलेली स्थिती फक्त Citizen Status Lookup मध्ये उपलब्ध आहे."))
        st.download_button(
            tr("Download Application Register", "अर्ज नोंदवही डाउनलोड करा"),
            data=_lazy_application_export,
            file_name="PMAY_NMRDA_Application_Status_Register.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
            key="lazy_application_download"
        )
    d3, d4 = st.columns(2)
    with d3:
        st.markdown(f"#### {tr('DPR & Village Consolidated Data', 'DPR व गावनिहाय एकत्रित माहिती')}")
        st.caption(tr("Taluka, village, DPR and beneficiary status summary.", "तालुका, गाव, DPR आणि लाभार्थी स्थितीचा सारांश."))
        st.download_button(
            tr("Download DPR & Village Excel", "DPR व गावनिहाय Excel डाउनलोड करा"),
            data=_lazy_dpr_village_export,
            file_name="PMAY_NMRDA_DPR_Village_Consolidated.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
            key="lazy_dpr_village_download"
        )
    with d4:
        st.markdown(f"#### {tr('Geo-tagging Register', 'जिओ-टॅग नोंदवही')}")
        st.caption(tr("Construction stages and geo-tag status for all imported DPRs.", "आयात केलेल्या सर्व DPR मधील बांधकाम टप्पे व जिओ-टॅग स्थिती."))
        st.download_button(
            tr("Download Geo-tagging Excel", "जिओ-टॅग Excel डाउनलोड करा"),
            data=_lazy_geo_export,
            file_name="PMAY_NMRDA_GeoTagging_Register.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
            key="lazy_geo_download"
        )
    st.markdown(f"#### {tr('Application Workflow Follow-up Register', 'अर्ज कार्यवाही प्रलंबित नोंदवही')}")
    st.caption(tr(
        "One row per application: Citizen Status, DPR membership, application geo-tag, construction-stage geo-tag, payment/process and next action.",
        "प्रत्येक अर्जासाठी एक ओळ: Citizen Status, DPR सदस्यत्व, अर्ज जिओ-टॅग, बांधकाम टप्पा जिओ-टॅग, पेमेंट/प्रक्रिया आणि पुढील कार्यवाही."
    ))
    st.download_button(
        tr("Download Application Workflow Register", "अर्ज कार्यवाही नोंदवही डाउनलोड करा"),
        data=lambda: export_excel(
            workflow_display_frame(
                build_application_workflow(DB_PATH).loc[lambda frame: frame["citizen_status"].eq("Verified")]
            ),
            "Application Workflow"
        ),
        file_name="PMAY_NMRDA_Application_Workflow_Register.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
        key="lazy_application_workflow_download"
    )
    st.caption(tr("These downloads are generated on demand. No large master table is displayed or exported automatically when the dashboard opens.", "हे डाउनलोड मागणीनुसार तयार होतात. डॅशबोर्ड उघडताना मोठा मास्टर टेबल स्क्रीनवर दाखवला किंवा आपोआप एक्सपोर्ट केला जात नाही."))

st.divider()
st.markdown(f"<div class='footer-note'>{tr('PMAY 2.0 • NMRDA Nagpur • BLC • Version 9.5.3 Executive Dashboard KPI Scope Update', 'PMAY 2.0 • NMRDA नागपूर • BLC • आवृत्ती 9.5.3 कार्यकारी डॅशबोर्ड KPI अद्ययावत')}</div>", unsafe_allow_html=True)
