"""Taluka- and Village-wise beneficiary-register uploads.

The sidecar database stores only application number, Taluka, Village, GP and
source/audit metadata. It never stores beneficiary name, father name, mobile,
address, Aadhaar or payment data. The PMAY Applications table is opened read-only
and is used only to resolve the current application status for Verified-only
beneficiary counts. This register does not overwrite the GPS-based location master.
"""
from __future__ import annotations

import hashlib
import io
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from status_rules import resolve_application_status
from taluka_analytics import canonical_taluka
from gps_daily_taluka_update import normalize_text

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS taluka_village_register_batches (
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_file TEXT NOT NULL,
    source_sha256 TEXT NOT NULL UNIQUE,
    source_rows INTEGER NOT NULL DEFAULT 0,
    parsed_rows INTEGER NOT NULL DEFAULT 0,
    unique_application_rows INTEGER NOT NULL DEFAULT 0,
    duplicate_rows_collapsed INTEGER NOT NULL DEFAULT 0,
    imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS taluka_village_register_rows (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL,
    source_file TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    source_sheet TEXT NOT NULL,
    source_row INTEGER NOT NULL,
    application_no TEXT NOT NULL,
    taluka TEXT NOT NULL DEFAULT '',
    village TEXT NOT NULL DEFAULT '',
    gram_panchayat TEXT NOT NULL DEFAULT '',
    duplicate_flag TEXT NOT NULL DEFAULT '',
    row_hash TEXT NOT NULL,
    FOREIGN KEY(batch_id) REFERENCES taluka_village_register_batches(batch_id),
    UNIQUE(source_sha256, row_hash)
);
CREATE INDEX IF NOT EXISTS idx_taluka_village_register_app
    ON taluka_village_register_rows(application_no);
CREATE INDEX IF NOT EXISTS idx_taluka_village_register_location
    ON taluka_village_register_rows(taluka, village);
"""

_FIELD_ALIASES = {
    "application_no": {"applicationno", "applicationnumber", "applicationid", "applicationnoid"},
    "taluka": {"taluka", "talukaname", "tehsil", "subdistrict", "subdistrictname"},
    "village": {"villagename", "village", "revenuevillage", "vill"},
    "gram_panchayat": {"grampanchayat", "grampanchayatname", "gram_panchayat", "gp", "gpname"},
    "duplicate_flag": {"isduplicate", "duplicate", "duplicateflag"},
}


def _field_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def _resolve_columns(headers: Iterable[Any]) -> dict[str, str]:
    lookup = {_field_key(value): str(value) for value in headers}
    found: dict[str, str] = {}
    for target, aliases in _FIELD_ALIASES.items():
        for alias in aliases:
            if alias in lookup:
                found[target] = lookup[alias]
                break
    missing = {"application_no", "taluka", "village"} - set(found)
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(sorted(missing)))
    return found


def _find_header(raw: pd.DataFrame) -> int | None:
    for index in range(min(len(raw), 20)):
        try:
            _resolve_columns(raw.iloc[index].tolist())
            return index
        except ValueError:
            continue
    return None


def parse_taluka_village_workbook(payload: bytes, filename: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Parse only Application No + location fields; discard all personal columns."""
    if not payload:
        raise ValueError("The selected file is empty.")
    suffix = Path(filename).suffix.casefold()
    source_hash = hashlib.sha256(payload).hexdigest()
    source_file = Path(filename).name
    parsed: list[dict[str, Any]] = []
    source_rows = 0
    selected_sheets: list[str] = []

    if suffix == ".csv":
        raw = pd.read_csv(io.BytesIO(payload), header=None, dtype=object, keep_default_na=False)
        header_index = _find_header(raw)
        if header_index is None:
            raise ValueError("CSV does not contain Application No, Taluka and Village columns.")
        df = pd.read_csv(io.BytesIO(payload), header=header_index, dtype=str, keep_default_na=False)
        selected = [("CSV", df, header_index)]
    elif suffix in {".xlsx", ".xlsm", ".xls"}:
        try:
            book = pd.ExcelFile(io.BytesIO(payload))
        except Exception as exc:
            raise ValueError(f"Cannot read {source_file}: {exc}") from exc
        candidates: list[tuple[str, int, int]] = []
        for sheet_name in book.sheet_names:
            try:
                raw = pd.read_excel(book, sheet_name=sheet_name, header=None, dtype=object, nrows=20)
            except Exception:
                continue
            header_index = _find_header(raw)
            if header_index is None:
                continue
            # Read enough of the sheet to determine whether it is a consolidated register.
            try:
                probe = pd.read_excel(book, sheet_name=sheet_name, header=header_index, dtype=str, keep_default_na=False)
            except Exception:
                continue
            app_col = _resolve_columns(probe.columns)["application_no"]
            app_count = int(probe[app_col].fillna("").astype(str).str.strip().ne("").sum())
            if app_count:
                candidates.append((sheet_name, header_index, app_count))
        if not candidates:
            raise ValueError("No worksheet contains Application No, Taluka and Village columns.")
        # Prefer an identified consolidated worksheet. If there is no clear
        # consolidated worksheet, ingest every tabular sheet and deduplicate by
        # Application Number during reconciliation. Choosing only the largest tab
        # would silently omit records in multi-village workbooks.
        consolidated_names = {"master", "consolidated", "all beneficiaries", "beneficiary list", "beneficiary master", "summary master"}
        preferred = next((item for item in candidates if item[0].strip().casefold() in consolidated_names), None)
        if preferred is None:
            preferred = next((item for item in candidates if item[0].strip().casefold() == "sheet1"), None)
        selected_candidates = [preferred] if preferred else candidates
        selected = []
        for sheet_name, header_index, _count in selected_candidates:
            df = pd.read_excel(book, sheet_name=sheet_name, header=header_index, dtype=str, keep_default_na=False)
            selected.append((sheet_name, df, header_index))
    else:
        raise ValueError("Supported formats are .xlsx, .xlsm, .xls and .csv.")

    for sheet_name, df, header_index in selected:
        cols = _resolve_columns(df.columns)
        source_rows += len(df)
        selected_sheets.append(str(sheet_name))
        for offset, row in enumerate(df.to_dict("records"), start=1):
            app_no = str(row.get(cols["application_no"], "") or "").strip().upper()
            if not app_no or app_no.casefold() in {"nan", "none", "null"}:
                continue
            taluka = str(row.get(cols["taluka"], "") or "").strip()
            village = str(row.get(cols["village"], "") or "").strip()
            gp = str(row.get(cols.get("gram_panchayat", ""), "") or "").strip() if "gram_panchayat" in cols else ""
            dup = str(row.get(cols.get("duplicate_flag", ""), "") or "").strip() if "duplicate_flag" in cols else ""
            # Do not retain name, father name, mobile, property address or any PII.
            row_no = int(header_index) + offset + 1
            row_hash_payload = "|".join((str(sheet_name), str(row_no), app_no, taluka, village, gp, dup))
            parsed.append({
                "source_file": source_file,
                "source_sha256": source_hash,
                "source_sheet": str(sheet_name),
                "source_row": row_no,
                "application_no": app_no,
                "taluka": taluka,
                "village": village,
                "gram_panchayat": gp,
                "duplicate_flag": dup,
                "row_hash": hashlib.sha256(row_hash_payload.encode("utf-8")).hexdigest(),
            })

    meta = {
        "source_file": source_file,
        "source_sha256": source_hash,
        "source_rows": int(source_rows),
        "parsed_rows": int(len(parsed)),
        "unique_application_rows": int(len({r["application_no"] for r in parsed})),
        "duplicate_rows_collapsed": max(0, int(len(parsed) - len({r["application_no"] for r in parsed}))),
        "selected_sheets": selected_sheets,
    }
    return parsed, meta


def ensure_register_schema(db_path: str | Path) -> None:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(path), timeout=30)) as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def get_stored_register_rows(db_path: str | Path) -> list[dict[str, Any]]:
    path = Path(db_path)
    if not path.exists():
        return []
    ensure_register_schema(path)
    with closing(sqlite3.connect(str(path), timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("""
            SELECT source_file,source_sha256,source_sheet,source_row,application_no,
                   taluka,village,gram_panchayat,duplicate_flag,row_hash
            FROM taluka_village_register_rows
            ORDER BY row_id
        """).fetchall()
        return [dict(row) for row in rows]


def get_import_history(db_path: str | Path, limit: int = 15) -> pd.DataFrame:
    path = Path(db_path)
    if not path.exists():
        return pd.DataFrame()
    ensure_register_schema(path)
    with closing(sqlite3.connect(str(path), timeout=30)) as conn:
        return pd.read_sql_query("""
            SELECT source_file AS "Source File", source_rows AS "Source Rows",
                   parsed_rows AS "Parsed Rows", unique_application_rows AS "Unique Application Numbers",
                   duplicate_rows_collapsed AS "Duplicate Rows Collapsed", imported_at AS "Imported At"
            FROM taluka_village_register_batches
            ORDER BY batch_id DESC LIMIT ?
        """, conn, params=(int(limit),))


def import_register_files(db_path: str | Path, upload_payloads: list[tuple[str, bytes]]) -> dict[str, Any]:
    """Append new workbooks to a PII-minimised sidecar; repeated files are no-ops."""
    ensure_register_schema(db_path)
    parsed_files: list[tuple[list[dict[str, Any]], dict[str, Any]]] = []
    errors: list[dict[str, str]] = []
    for filename, payload in upload_payloads:
        try:
            rows, meta = parse_taluka_village_workbook(payload, filename)
            parsed_files.append((rows, meta))
        except Exception as exc:
            errors.append({"file": Path(filename).name, "error": f"{type(exc).__name__}: {exc}"})
    inserted_files = 0
    inserted_rows = 0
    skipped_files: list[str] = []
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    with closing(sqlite3.connect(str(db_path), timeout=30)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            existing_hashes = {str(row[0]) for row in conn.execute("SELECT source_sha256 FROM taluka_village_register_batches")}
            for rows, meta in parsed_files:
                source_hash = meta["source_sha256"]
                if source_hash in existing_hashes:
                    skipped_files.append(meta["source_file"])
                    continue
                cur = conn.execute("""
                    INSERT INTO taluka_village_register_batches(
                        source_file,source_sha256,source_rows,parsed_rows,unique_application_rows,
                        duplicate_rows_collapsed,imported_at
                    ) VALUES (?,?,?,?,?,?,?)
                """, (
                    meta["source_file"], source_hash, meta["source_rows"], meta["parsed_rows"],
                    meta["unique_application_rows"], meta["duplicate_rows_collapsed"], now,
                ))
                batch_id = int(cur.lastrowid)
                for row in rows:
                    conn.execute("""
                        INSERT OR IGNORE INTO taluka_village_register_rows(
                            batch_id,source_file,source_sha256,source_sheet,source_row,application_no,
                            taluka,village,gram_panchayat,duplicate_flag,row_hash
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    """, (
                        batch_id, row["source_file"], source_hash, row["source_sheet"], row["source_row"],
                        row["application_no"], row["taluka"], row["village"], row["gram_panchayat"],
                        row["duplicate_flag"], row["row_hash"],
                    ))
                    inserted_rows += 1
                inserted_files += 1
                existing_hashes.add(source_hash)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return {
        "inserted_files": inserted_files,
        "inserted_rows": inserted_rows,
        "skipped_files": skipped_files,
        "errors": errors,
    }


def reconcile_register_rows(primary_db_path: str | Path, source_rows: list[dict[str, Any]]) -> tuple[pd.DataFrame, dict[str, int]]:
    """Resolve one row per Application No and apply the current Verified-only rule."""
    with closing(sqlite3.connect(Path(primary_db_path).resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        app_rows = conn.execute("""
            SELECT application_no,application_status_raw,in_received,in_verified,in_pending,in_rejected,in_withdrawn
            FROM applications
        """).fetchall()
    applications: dict[str, dict[str, Any]] = {}
    for row in app_rows:
        values = dict(row)
        app_no = str(values.get("application_no") or "").strip().upper()
        if app_no:
            applications[app_no] = values

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in source_rows:
        app_no = str(row.get("application_no") or "").strip().upper()
        if app_no:
            grouped[app_no].append(row)

    output: list[dict[str, Any]] = []
    counts = defaultdict(int)
    for app_no, rows in sorted(grouped.items()):
        counts["unique_application_numbers"] += 1
        app = applications.get(app_no)
        if app is None:
            pmay_status = "Not in PMAY Master"
        else:
            pmay_status = resolve_application_status(app)
        if pmay_status in {"Rejected", "Withdrawn"}:
            counts[f"excluded_{pmay_status.casefold()}_applications"] += 1
            continue
        pairs: dict[tuple[str, str], list[str]] = defaultdict(list)
        raw_pairs = []
        for row in rows:
            t_raw = str(row.get("taluka") or "").strip()
            v_raw = str(row.get("village") or "").strip()
            if t_raw and v_raw:
                key = (canonical_taluka(t_raw), normalize_text(v_raw))
                pairs[key].append(row.get("village", ""))
                raw_pairs.append((t_raw, v_raw))
        gps = {normalize_text(row.get("gram_panchayat")) for row in rows if normalize_text(row.get("gram_panchayat"))}
        gps_display = sorted({str(row.get("gram_panchayat") or "").strip() for row in rows if str(row.get("gram_panchayat") or "").strip()})
        duplicate_flagged = any(str(row.get("duplicate_flag") or "").strip().casefold() in {"yes", "y", "true", "1", "duplicate"} for row in rows)
        source_files = sorted({str(row.get("source_file") or "") for row in rows if row.get("source_file")})
        source_row_count = len(rows)
        mapping_status = "READY"
        taluka = village = ""
        if duplicate_flagged:
            mapping_status = "SOURCE_DUPLICATE_FLAGGED"
            counts["duplicate_flagged_applications"] += 1
        elif pmay_status == "Not in PMAY Master":
            mapping_status = "NOT_IN_PMAY_MASTER"
            counts["not_in_pmay_master"] += 1
        elif pmay_status != "Verified":
            mapping_status = "NON_VERIFIED_APPLICATION"
            counts["non_verified_applications"] += 1
        elif not pairs:
            mapping_status = "LOCATION_MISSING"
            counts["location_missing"] += 1
        elif len(pairs) > 1:
            mapping_status = "SOURCE_LOCATION_CONFLICT"
            counts["source_location_conflicts"] += 1
        else:
            key = next(iter(pairs))
            taluka, village_norm = key
            # Keep a stable display spelling, choosing the most frequent form.
            variants = [str(row.get("village") or "").strip() for row in rows if normalize_text(row.get("village")) == village_norm]
            village_counts = defaultdict(int)
            for variant in variants:
                if variant:
                    village_counts[variant] += 1
            village = sorted(village_counts, key=lambda value: (-village_counts[value], value.casefold()))[0] if village_counts else village_norm.title()
            counts["verified_assigned"] += 1
            if len(gps) > 1:
                counts["gram_panchayat_conflicts"] += 1
            else:
                counts["verified_with_single_gp"] += 1
        if pmay_status == "Verified" and not duplicate_flagged:
            counts["verified_source_applications"] += 1
        output.append({
            "Application Number": app_no,
            "Taluka": taluka,
            "Village": village,
            "Gram Panchayat": "Multiple / Review" if len(gps) > 1 else (gps_display[0] if gps_display else ""),
            "PMAY Status": pmay_status,
            "Mapping Result": mapping_status,
            "Gram Panchayat Conflict": "Yes" if len(gps) > 1 else "No",
            "Source Files": " | ".join(source_files),
            "Source Rows": source_row_count,
        })
    candidates = pd.DataFrame(output)
    total_source_rows = len(source_rows)
    counts["source_rows"] = total_source_rows
    counts["duplicate_source_rows_collapsed"] = max(0, total_source_rows - len(grouped))
    counts["source_files"] = len({str(row.get("source_file") or "") for row in source_rows})
    counts["ready_for_taluka_village_report"] = int(candidates["Mapping Result"].eq("READY").sum()) if not candidates.empty else 0
    counts["review_applications"] = int(len(candidates) - counts["ready_for_taluka_village_report"])
    return candidates, dict(counts)


def build_register_reports(candidates: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Create aggregate-only Taluka and Village reports from READY unique apps."""
    columns_t = ["Taluka", "Verified Beneficiaries", "Distinct Villages", "Source Files"]
    columns_v = ["Taluka", "Village", "Gram Panchayat", "Verified Beneficiaries", "Source Files", "GP Review"]
    if candidates.empty:
        return {"taluka": pd.DataFrame(columns=columns_t), "village": pd.DataFrame(columns=columns_v), "review": pd.DataFrame()}
    operational = candidates.loc[~candidates.get("PMAY Status", pd.Series(index=candidates.index, dtype=str)).astype(str).isin({"Rejected", "Withdrawn"})].copy()
    ready = operational.loc[operational["Mapping Result"].eq("READY")].copy()
    if ready.empty:
        return {"taluka": pd.DataFrame(columns=columns_t), "village": pd.DataFrame(columns=columns_v), "review": operational.loc[~operational["Mapping Result"].eq("READY")].copy()}
    # Taluka labels are already canonical; group on normalised Village within Taluka.
    ready["_village_key"] = ready["Village"].map(normalize_text)
    taluka_rows = []
    for taluka, group in ready.groupby("Taluka", dropna=False):
        t = str(taluka or "Not Mapped")
        taluka_rows.append({
            "Taluka": t,
            "Verified Beneficiaries": int(group["Application Number"].nunique()),
            "Distinct Villages": int(group["_village_key"].nunique()),
            "Source Files": int(group["Source Files"].str.split(" \\| ").explode().replace("", pd.NA).nunique()),
        })
    village_rows = []
    for (taluka, village_key), group in ready.groupby(["Taluka", "_village_key"], dropna=False):
        village_names = group["Village"].dropna().astype(str).unique().tolist()
        village_display = sorted(village_names, key=lambda x: (len(x), x.casefold()))[0] if village_names else str(village_key)
        gp_values = sorted({str(v).strip() for v in group["Gram Panchayat"] if str(v).strip() and str(v).strip() != "Multiple / Review"})
        gp_conflict = bool(group["Gram Panchayat Conflict"].eq("Yes").any()) or len(gp_values) > 1
        source_names = sorted({name for cell in group["Source Files"].fillna("").astype(str) for name in cell.split(" | ") if name})
        village_rows.append({
            "Taluka": taluka,
            "Village": village_display,
            "Gram Panchayat": "Multiple / Review" if gp_conflict else (gp_values[0] if gp_values else ""),
            "Verified Beneficiaries": int(group["Application Number"].nunique()),
            "Source Files": len(source_names),
            "GP Review": "Yes" if gp_conflict else "No",
        })
    taluka_df = pd.DataFrame(taluka_rows, columns=columns_t).sort_values("Taluka").reset_index(drop=True)
    village_df = pd.DataFrame(village_rows, columns=columns_v).sort_values(["Taluka", "Village"]).reset_index(drop=True)
    review = operational.loc[~operational["Mapping Result"].eq("READY")].copy()
    return {"taluka": taluka_df, "village": village_df, "review": review}


def build_register_dashboard(primary_db_path: str | Path, register_db_path: str | Path) -> dict[str, Any]:
    source_rows = get_stored_register_rows(register_db_path)
    candidates, metrics = reconcile_register_rows(primary_db_path, source_rows)
    reports = build_register_reports(candidates)
    history = get_import_history(register_db_path)
    return {"candidates": candidates, "metrics": metrics, "taluka": reports["taluka"], "village": reports["village"], "review": reports["review"], "history": history}


def build_register_excel_report(data: dict[str, Any]) -> bytes:
    """Build a compact workbook with Taluka, Village and Review sheets."""
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        data["taluka"].to_excel(writer, sheet_name="Taluka-wise", index=False)
        data["village"].to_excel(writer, sheet_name="Village-wise", index=False)
        data["review"].to_excel(writer, sheet_name="Review", index=False)
        if not data["history"].empty:
            data["history"].to_excel(writer, sheet_name="Upload History", index=False)
    return output.getvalue()


def render_taluka_village_beneficiary_upload(st: Any, project_root: str | Path) -> None:
    """Render the incremental multi-file uploader inside Taluka Progress."""
    root = Path(project_root)
    primary_db = root / "data" / "pmay_integrated.db"
    register_db = root / "data" / "taluka_village_beneficiary_register.db"
    ensure_register_schema(register_db)

    st.subheader("Add Taluka-wise / Village-wise Beneficiary Files")
    st.caption(
        "Upload new Taluka/Village beneficiary Excel files at any time. Files are appended to a separate source register; "
        "repeat uploads are skipped by file hash. Application Numbers are counted once across all files. "
        "Only currently Verified PMAY applications appear in the reports. This register does not overwrite GPS Taluka/Village mapping."
    )
    with st.expander("Add more Taluka/Village beneficiary Excel files", expanded=False):
        uploads = st.file_uploader(
            "Select one or more Taluka-wise / Village-wise beneficiary files",
            type=["xlsx", "xlsm", "xls", "csv"],
            accept_multiple_files=True,
            key="taluka_village_beneficiary_files_upload",
        )
        if uploads:
            payloads = [(item.name, item.getvalue()) for item in uploads]
            with closing(sqlite3.connect(str(register_db), timeout=30)) as conn:
                existing_hashes = {str(r[0]) for r in conn.execute("SELECT source_sha256 FROM taluka_village_register_batches")}
            preview_rows: list[dict[str, Any]] = []
            file_notes: list[dict[str, Any]] = []
            seen_upload_hashes: set[str] = set()
            for filename, payload in payloads:
                try:
                    rows, meta = parse_taluka_village_workbook(payload, filename)
                    already = meta["source_sha256"] in existing_hashes or meta["source_sha256"] in seen_upload_hashes
                    seen_upload_hashes.add(meta["source_sha256"])
                    file_notes.append({"File": meta["source_file"], "Rows": meta["source_rows"], "Application Numbers": meta["unique_application_rows"], "Sheets Used": " | ".join(meta["selected_sheets"]), "Status": "Already imported / duplicate selection" if already else "Ready to add"})
                    if not already:
                        preview_rows.extend(rows)
                except Exception as exc:
                    file_notes.append({"File": Path(filename).name, "Rows": 0, "Application Numbers": 0, "Sheets Used": "", "Status": f"Error: {type(exc).__name__}: {exc}"})
            st.dataframe(pd.DataFrame(file_notes), use_container_width=True, hide_index=True)
            if preview_rows:
                existing = get_stored_register_rows(register_db)
                candidates, metrics = reconcile_register_rows(primary_db, existing + preview_rows)
                new_app_ids = {r["application_no"] for r in preview_rows}
                new_candidates = candidates.loc[candidates["Application Number"].isin(new_app_ids)]
                st.caption(
                    f"Combined preview: {metrics['unique_application_numbers']:,} unique Application Numbers · "
                    f"{metrics['ready_for_taluka_village_report']:,} Verified, unambiguous Taluka/Village assignments · "
                    f"{metrics['review_applications']:,} records held for review."
                )
                if not new_candidates.empty:
                    st.dataframe(new_candidates[["Application Number", "Taluka", "Village", "Gram Panchayat", "PMAY Status", "Mapping Result"]].head(100), use_container_width=True, hide_index=True)
                st.warning("New or conflicting files are appended as source evidence. Conflicting Taluka/Village pairs are held for review; no existing GPS or application location is overwritten.")
                if st.button("Import new beneficiary files (append source evidence only)", type="primary", key="import_taluka_village_register_files"):
                    result = import_register_files(register_db, payloads)
                    st.cache_data.clear()
                    if result["inserted_files"]:
                        st.success(f"Imported {result['inserted_files']:,} new files and {result['inserted_rows']:,} source rows.")
                    if result["skipped_files"]:
                        st.info("Already imported; skipped: " + ", ".join(result["skipped_files"]))
                    if result["errors"]:
                        st.warning("Some files could not be imported: " + "; ".join(f"{x['file']}: {x['error']}" for x in result["errors"]))
                    st.rerun()
            elif file_notes:
                st.info("No new valid records to import. These files may already be in the register or may need column corrections.")


def render_taluka_village_beneficiary_reports(st: Any, project_root: str | Path) -> None:
    """Render aggregate-only Taluka and Village reports based on current Verified status."""
    root = Path(project_root)
    primary_db = root / "data" / "pmay_integrated.db"
    register_db = root / "data" / "taluka_village_beneficiary_register.db"
    data = build_register_dashboard(primary_db, register_db)
    metrics = data["metrics"]

    st.divider()
    st.subheader("Taluka-wise & Village-wise Beneficiary Register (Uploaded Sources)")
    st.caption("Unique Application Numbers from uploaded Taluka/Village registers. Current PMAY status is rechecked each time; Rejected, Withdrawn, Pending and other non-Verified applications are excluded. This is a separate source register, not a replacement for the GPS Taluka mapping report.")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Source files", f"{metrics.get('source_files', 0):,}")
    m2.metric("Unique source Application Numbers", f"{metrics.get('unique_application_numbers', 0):,}")
    m3.metric("Verified Taluka/Village beneficiaries", f"{metrics.get('ready_for_taluka_village_report', 0):,}")
    m4.metric("Records requiring review", f"{metrics.get('review_applications', 0):,}")
    st.download_button(
        "Download Taluka + Village Beneficiary Report (Excel)",
        data=build_register_excel_report(data),
        file_name="PMAY_Taluka_Village_Beneficiary_Register.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key="download_register_combined_xlsx",
    )

    tab_t, tab_v, tab_r = st.tabs(["Taluka-wise Beneficiaries", "Village-wise Beneficiaries", "Review & Upload History"])
    with tab_t:
        if data["taluka"].empty:
            st.info("No Verified Taluka-wise beneficiary rows are currently available.")
        else:
            st.dataframe(data["taluka"], use_container_width=True, hide_index=True)
            st.download_button("Download Taluka-wise Beneficiaries CSV", data=data["taluka"].to_csv(index=False).encode("utf-8-sig"), file_name="PMAY_Taluka_Wise_Beneficiaries.csv", mime="text/csv", key="download_register_taluka_csv")
    with tab_v:
        if data["village"].empty:
            st.info("No Verified Village-wise beneficiary rows are currently available.")
        else:
            talukas = ["All Talukas"] + sorted(data["village"]["Taluka"].dropna().astype(str).unique().tolist())
            selected_taluka = st.selectbox("Filter by Taluka", talukas, key="beneficiary_village_taluka_filter")
            village_view = data["village"] if selected_taluka == "All Talukas" else data["village"].loc[data["village"]["Taluka"].eq(selected_taluka)]
            st.dataframe(village_view, use_container_width=True, hide_index=True)
            st.download_button("Download Village-wise Beneficiaries CSV", data=village_view.to_csv(index=False).encode("utf-8-sig"), file_name="PMAY_Village_Wise_Beneficiaries.csv", mime="text/csv", key="download_register_village_csv")
    with tab_r:
        if data["review"].empty:
            st.success("No Taluka/Village source conflicts or incomplete locations in the uploaded register.")
        else:
            st.dataframe(data["review"], use_container_width=True, hide_index=True)
            st.download_button("Download Taluka/Village Review CSV", data=data["review"].to_csv(index=False).encode("utf-8-sig"), file_name="PMAY_Taluka_Village_Beneficiary_Review.csv", mime="text/csv", key="download_register_review_csv")
        if not data["history"].empty:
            st.markdown("**Uploaded files history**")
            st.dataframe(data["history"], use_container_width=True, hide_index=True)


def render_taluka_village_beneficiary_register(st: Any, project_root: str | Path) -> None:
    """Backward-compatible combined renderer."""
    render_taluka_village_beneficiary_upload(st, project_root)
    render_taluka_village_beneficiary_reports(st, project_root)
