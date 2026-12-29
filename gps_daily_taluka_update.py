"""Daily GPS Excel uploader that updates the original PMAY application Taluka/Village fields.

The upload is matched to PMAY records by exact Latitude/Longitude (rounded to
7 decimal places). Only unique Nagpur-district Village/Taluka pairs found in the
NMRDA 691-village master can be written. Every changed location is audited.
"""
from __future__ import annotations

import hashlib
import io
import math
import re
import sqlite3
import unicodedata
import csv
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from taluka_analytics import canonical_taluka
from status_rules import resolve_application_status

SCHEMA = """
CREATE TABLE IF NOT EXISTS gps_taluka_update_batches (
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_file TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    source_rows INTEGER NOT NULL DEFAULT 0,
    valid_source_points INTEGER NOT NULL DEFAULT 0,
    applications_checked INTEGER NOT NULL DEFAULT 0,
    exact_coordinate_matches INTEGER NOT NULL DEFAULT 0,
    eligible_nmrda_matches INTEGER NOT NULL DEFAULT 0,
    updated_rows INTEGER NOT NULL DEFAULT 0,
    unchanged_rows INTEGER NOT NULL DEFAULT 0,
    skipped_rows INTEGER NOT NULL DEFAULT 0,
    conflict_rows INTEGER NOT NULL DEFAULT 0,
    overridden_rows INTEGER NOT NULL DEFAULT 0,
    imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gps_taluka_update_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL,
    application_no TEXT NOT NULL,
    latitude REAL,
    longitude REAL,
    coordinate_source TEXT,
    old_taluka TEXT,
    old_village TEXT,
    old_master_taluka TEXT,
    old_master_village TEXT,
    new_taluka TEXT,
    new_village TEXT,
    action TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    FOREIGN KEY(batch_id) REFERENCES gps_taluka_update_batches(batch_id)
);
CREATE INDEX IF NOT EXISTS idx_gps_taluka_audit_application
    ON gps_taluka_update_audit(application_no, changed_at);
"""

FIELD_ALIASES = {
    "latitude": {"latitude", "lat", "y"},
    "longitude": {"longitude", "lon", "lng", "long", "x"},
    "village": {"village", "villagename", "vill", "revenuevillage"},
    "taluka": {"taluka", "talukaname", "tehsil", "subdistrict", "subdistrictname"},
    "district": {"district", "districtname", "dist"},
    "match": {"match", "matchstatus", "validation", "result"},
}
REQUIRED_FIELDS = {"latitude", "longitude", "village", "taluka", "district"}


def normalize_text(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def load_691_village_master(csv_path: str | Path) -> pd.DataFrame:
    frame = pd.read_csv(csv_path, dtype=str).fillna("")
    required = {"source_taluka", "taluka_norm", "village"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"NMRDA 691-village master is missing columns: {', '.join(sorted(missing))}")
    frame["taluka_norm"] = frame["taluka_norm"].map(lambda value: str(value).strip().upper())
    frame["village"] = frame["village"].map(lambda value: str(value).strip())
    frame["village_norm"] = frame["village"].map(normalize_text)
    return frame


def _field_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def _resolve_columns(columns: list[Any]) -> dict[str, str]:
    lookup = {_field_key(c): str(c) for c in columns}
    found: dict[str, str] = {}
    for target, aliases in FIELD_ALIASES.items():
        for alias in aliases:
            if alias in lookup:
                found[target] = lookup[alias]
                break
    missing = REQUIRED_FIELDS - set(found)
    if missing:
        raise ValueError(
            "The Excel sheet must contain Latitude, Longitude, Village, Taluka and District columns. "
            f"Missing: {', '.join(sorted(missing))}."
        )
    return found


def _coordinate(latitude: Any, longitude: Any) -> tuple[float, float] | None:
    try:
        lat, lon = float(latitude), float(longitude)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(lat) or not math.isfinite(lon):
        return None
    if lat == 0 or lon == 0 or not (6 <= lat <= 38.5 and 67 <= lon <= 99):
        return None
    return round(lat, 7), round(lon, 7)


def load_gps_village_excel(payload: bytes, filename: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Load the daily GPS workbook, using the Mapped Points sheet."""
    if not payload:
        raise ValueError("The uploaded Excel file is empty.")
    if Path(filename).suffix.casefold() != ".xlsx":
        raise ValueError("Please upload the daily GPS Village Excel file in .xlsx format.")
    try:
        book = pd.ExcelFile(io.BytesIO(payload))
        sheet = "Mapped Points" if "Mapped Points" in book.sheet_names else book.sheet_names[0]
        raw = pd.read_excel(book, sheet_name=sheet, dtype=object)
    except Exception as exc:
        raise ValueError(f"Could not read the GPS Excel workbook: {exc}") from exc
    if raw.empty:
        raise ValueError("The selected Excel sheet contains no GPS rows.")
    columns = _resolve_columns(list(raw.columns))
    frame = pd.DataFrame(index=raw.index)
    for field in REQUIRED_FIELDS:
        frame[field] = raw[columns[field]]
    frame["source_row"] = [int(i) + 2 for i in range(len(frame))]
    frame["latitude"] = pd.to_numeric(frame["latitude"], errors="coerce")
    frame["longitude"] = pd.to_numeric(frame["longitude"], errors="coerce")
    for field in ("village", "taluka", "district"):
        frame[field] = frame[field].fillna("").astype(str).str.strip()
    if "match" in columns:
        frame["source_match"] = raw[columns["match"]].fillna("").astype(str).str.strip().str.upper()
        # When a match label is provided, accept only exact rows.
        frame["source_exact"] = frame["source_match"].eq("EXACT")
    else:
        frame["source_match"] = "EXACT"
        frame["source_exact"] = True
    frame["coordinate_key"] = [
        _coordinate(lat, lon) for lat, lon in zip(frame["latitude"], frame["longitude"])
    ]
    labels_valid = (
        frame["village"].ne("") & frame["taluka"].ne("") & frame["district"].ne("")
        & ~frame[["village", "taluka", "district"]].apply(
            lambda row: any(str(v).casefold() in {"none", "nan", "null", "not found"} for v in row), axis=1
        )
    )
    frame["valid_point"] = frame["coordinate_key"].notna() & labels_valid & frame["source_exact"]
    meta = {
        "source_file": Path(filename).name,
        "source_sha256": hashlib.sha256(payload).hexdigest(),
        "sheet_name": sheet,
        "source_rows": int(len(frame)),
        "valid_source_points": int(frame["valid_point"].sum()),
    }
    return frame.reset_index(drop=True), meta


def _master_pairs(master_csv: str | Path) -> set[tuple[str, str]]:
    master = load_691_village_master(master_csv)
    return {
        (canonical_taluka(row.get("taluka_norm") or row.get("source_taluka")), normalize_text(row.get("village")))
        for row in master.to_dict("records")
    }



def collect_application_coordinates(db_path: str | Path) -> tuple[list[dict[str, Any]], int]:
    """Choose the verified application-site coordinate; do not substitute construction-stage event GPS."""
    chosen: dict[str, dict[str, Any]] = {}
    invalid_seen: set[str] = set()
    with closing(sqlite3.connect(str(db_path))) as conn:
        app_columns = {row[1] for row in conn.execute("PRAGMA table_info(applications)")}
        wanted = ["application_no", "in_received", "in_verified", "in_pending", "in_rejected", "in_withdrawn", "application_status_raw"]
        select = ",".join(col if col in app_columns else f"'' AS {col}" for col in wanted)
        verified_ids = set()
        for row in conn.execute(f"SELECT {select} FROM applications"):
            values = dict(zip(wanted, row))
            app_no = str(values.get("application_no") or "").strip()
            if app_no and resolve_application_status(values) == "Verified":
                verified_ids.add(app_no)

        def take(rows, source: str) -> None:
            for row in rows:
                app_no = str(row[0] or "").strip()
                if not app_no or app_no not in verified_ids or app_no in chosen:
                    continue
                key = _coordinate(row[1], row[2])
                if key:
                    chosen[app_no] = {
                        "application_no": app_no, "latitude": key[0], "longitude": key[1],
                        "coordinate_source": source,
                    }
                else:
                    invalid_seen.add(app_no)

        take(conn.execute("""
            SELECT application_no,latitude,longitude FROM application_geo_tags
            ORDER BY COALESCE(updated_at,'') DESC
        """), "APPLICATION_GEO_TAG")
        take(conn.execute("""
            SELECT b.application_no,b.latitude,b.longitude
            FROM beneficiaries b
            INNER JOIN beneficiary_dpr d ON d.application_no=b.application_no
            ORDER BY COALESCE(b.updated_at,'') DESC
        """), "DPR_BENEFICIARY_REGISTER")
        take(conn.execute("""
            SELECT application_no,latitude,longitude FROM beneficiaries
            ORDER BY COALESCE(updated_at,'') DESC
        """), "BENEFICIARY_REGISTER")
    return list(chosen.values()), len(invalid_seen - set(chosen))


def _same_location_pair(left_taluka: Any, left_village: Any, right_taluka: Any, right_village: Any) -> bool:
    return (
        canonical_taluka(left_taluka) == canonical_taluka(right_taluka)
        and normalize_text(left_village) == normalize_text(right_village)
    )


def _location_pair_conflicts(old_taluka: Any, old_village: Any, new_taluka: Any, new_village: Any) -> bool:
    old_t = str(old_taluka or "").strip()
    old_v = str(old_village or "").strip()
    return bool(
        (old_t and canonical_taluka(old_t) != canonical_taluka(new_taluka))
        or (old_v and normalize_text(old_v) != normalize_text(new_village))
    )


def _ensure_columns(conn: sqlite3.Connection, table: str, definitions: dict[str, str]) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, declaration in definitions.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")


def build_daily_update_candidates(
    db_path: str | Path,
    points: pd.DataFrame,
    master_csv: str | Path,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Reconcile GPS points against Applications and Beneficiary Master before update."""
    master_pairs = _master_pairs(master_csv)
    labels_by_coord: dict[tuple[float, float], set[tuple[str, str, str]]] = defaultdict(set)
    for row in points.loc[points["valid_point"]].to_dict("records"):
        key = row.get("coordinate_key")
        if key is not None:
            labels_by_coord[key].add((str(row["district"]).strip(), str(row["taluka"]).strip(), str(row["village"]).strip()))
    coord_index = {key: next(iter(labels)) for key, labels in labels_by_coord.items() if len(labels) == 1}
    ambiguous = {key for key, labels in labels_by_coord.items() if len(labels) > 1}

    application_points, invalid_count = collect_application_coordinates(db_path)
    with closing(sqlite3.connect(str(db_path))) as conn:
        current_locations = {
            str(row[0]).strip(): (str(row[1] or "").strip(), str(row[2] or "").strip())
            for row in conn.execute("SELECT application_no,taluka,village FROM applications")
        }
        master_locations: dict[str, tuple[str, str]] = {}
        master_exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='beneficiary_master'").fetchone() is not None
        if master_exists:
            for row in conn.execute("SELECT application_no,master_id,taluka,village FROM beneficiary_master"):
                app_no = str(row[0] or "").strip()
                if not app_no and str(row[1] or "").startswith("APP:"):
                    app_no = str(row[1])[4:].strip()
                if app_no:
                    master_locations[app_no] = (str(row[2] or "").strip(), str(row[3] or "").strip())

    results: list[dict[str, Any]] = []
    counts = defaultdict(int)
    for app_point in application_points:
        app_no = str(app_point.get("application_no") or "").strip()
        key = _coordinate(app_point.get("latitude"), app_point.get("longitude"))
        old_taluka, old_village = current_locations.get(app_no, ("", ""))
        old_master_taluka, old_master_village = master_locations.get(app_no, ("", ""))
        has_master_row = int(app_no in master_locations)
        row = {
            "application_no": app_no, "latitude": app_point.get("latitude"),
            "longitude": app_point.get("longitude"), "coordinate_source": app_point.get("coordinate_source"),
            "old_taluka": old_taluka, "old_village": old_village,
            "old_master_taluka": old_master_taluka, "old_master_village": old_master_village,
            "has_master_row": has_master_row, "new_district": "", "new_taluka": "", "new_village": "",
            "mapping_status": "NO_EXACT_GPS_MATCH", "will_update": 0, "will_override": 0,
        }
        if key in ambiguous:
            row["mapping_status"] = "AMBIGUOUS_COORDINATE"
            counts["ambiguous_coordinates"] += 1
        elif key in coord_index:
            district, taluka, village = coord_index[key]
            row.update({"new_district": district, "new_taluka": taluka, "new_village": village})
            counts["exact_coordinate_matches"] += 1
            if normalize_text(district) != "nagpur":
                row["mapping_status"] = "OUTSIDE_NAGPUR_DISTRICT"
                counts["outside_district"] += 1
            elif (canonical_taluka(taluka), normalize_text(village)) not in master_pairs:
                row["mapping_status"] = "NOT_IN_NMRDA_691_MASTER"
                counts["outside_691_master"] += 1
            else:
                counts["eligible_nmrda_matches"] += 1
                app_conflict = _location_pair_conflicts(old_taluka, old_village, taluka, village)
                master_conflict = _location_pair_conflicts(old_master_taluka, old_master_village, taluka, village)
                if app_conflict or master_conflict:
                    row["mapping_status"] = "LOCATION_CONFLICT_REQUIRES_APPROVAL"
                    row["will_override"] = 1
                    counts["location_conflicts"] += 1
                elif (_same_location_pair(old_taluka, old_village, taluka, village)
                      and (not has_master_row or _same_location_pair(old_master_taluka, old_master_village, taluka, village))):
                    row["mapping_status"] = "ALREADY_CURRENT"
                    counts["already_current"] += 1
                else:
                    row["mapping_status"] = "READY_TO_UPDATE"
                    row["will_update"] = 1
                    counts["will_update"] += 1
        else:
            counts["no_exact_match"] += 1
        results.append(row)

    result = pd.DataFrame(results)
    metrics = {
        "applications_checked": len(application_points),
        "verified_application_gps_checked": len(application_points),
        "invalid_coordinate_sources": invalid_count,
        "valid_source_points": int(points["valid_point"].sum()),
        "unique_source_coordinates": len(labels_by_coord),
        "ambiguous_source_coordinates": len(ambiguous),
        "exact_coordinate_matches": int(counts["exact_coordinate_matches"]),
        "eligible_nmrda_matches": int(counts["eligible_nmrda_matches"]),
        "will_update": int(counts["will_update"]),
        "location_conflicts": int(counts["location_conflicts"]),
        "will_override": int(counts["location_conflicts"]),
        "already_current": int(counts["already_current"]),
        "outside_district": int(counts["outside_district"]),
        "outside_691_master": int(counts["outside_691_master"]),
        "no_exact_match": int(counts["no_exact_match"]),
        "ambiguous_applications": int(counts["ambiguous_coordinates"]),
    }
    return result, metrics


def apply_daily_gps_update(
    db_path: str | Path,
    candidates: pd.DataFrame,
    metadata: dict[str, Any],
    allow_existing_location_overwrite: bool = False,
) -> dict[str, int]:
    """Update verified app locations; require explicit approval to replace existing conflicts."""
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    changed = 0
    overridden = 0
    unchanged = int(candidates["mapping_status"].eq("ALREADY_CURRENT").sum()) if not candidates.empty else 0
    skipped = 0
    conflicts = int(candidates["mapping_status"].eq("LOCATION_CONFLICT_REQUIRES_APPROVAL").sum()) if not candidates.empty else 0

    with closing(sqlite3.connect(str(db_path), timeout=30)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA)
        _ensure_columns(conn, "gps_taluka_update_batches", {"conflict_rows": "INTEGER NOT NULL DEFAULT 0", "overridden_rows": "INTEGER NOT NULL DEFAULT 0"})
        _ensure_columns(conn, "gps_taluka_update_audit", {"old_master_taluka": "TEXT", "old_master_village": "TEXT"})
        master_exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='beneficiary_master'").fetchone() is not None
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute("""
            INSERT INTO gps_taluka_update_batches(
                source_file,source_sha256,source_rows,valid_source_points,applications_checked,
                exact_coordinate_matches,eligible_nmrda_matches,updated_rows,unchanged_rows,
                skipped_rows,conflict_rows,overridden_rows,imported_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            metadata.get("source_file", "GPS Village Excel"), metadata.get("source_sha256", ""),
            int(metadata.get("source_rows", 0)), int(metadata.get("valid_source_points", 0)),
            int(metadata.get("applications_checked", 0)), int(metadata.get("exact_coordinate_matches", 0)),
            int(metadata.get("eligible_nmrda_matches", 0)), 0, unchanged, 0, conflicts, 0, now,
        ))
        batch_id = int(cursor.lastrowid)
        approved_statuses = ["READY_TO_UPDATE"]
        if allow_existing_location_overwrite:
            approved_statuses.append("LOCATION_CONFLICT_REQUIRES_APPROVAL")
        eligible = candidates.loc[candidates["mapping_status"].isin(approved_statuses)] if not candidates.empty else candidates

        for row in eligible.to_dict("records"):
            app_no = str(row.get("application_no") or "").strip()
            if not app_no:
                skipped += 1
                continue
            old_app = (str(row.get("old_taluka") or "").strip(), str(row.get("old_village") or "").strip())
            old_master = (str(row.get("old_master_taluka") or "").strip(), str(row.get("old_master_village") or "").strip())
            new_pair = (str(row.get("new_taluka") or "").strip(), str(row.get("new_village") or "").strip())
            app_columns = {item[1] for item in conn.execute("PRAGMA table_info(applications)")}
            status_fields = ["application_no", "taluka", "village", "in_received", "in_verified", "in_pending", "in_rejected", "in_withdrawn", "application_status_raw"]
            select_sql = ",".join(col if col in app_columns else f"'' AS {col}" for col in status_fields)
            current = conn.execute(f"SELECT {select_sql} FROM applications WHERE application_no=?", (app_no,)).fetchone()
            if current is None:
                skipped += 1
                continue
            current_values = dict(zip(status_fields, current))
            if resolve_application_status(current_values) != "Verified":
                skipped += 1
                continue
            current_app = (str(current_values.get("taluka") or "").strip(), str(current_values.get("village") or "").strip())
            if current_app != old_app:
                if _same_location_pair(*current_app, *new_pair):
                    unchanged += 1
                else:
                    skipped += 1
                continue

            master_row = None
            if master_exists:
                master_row = conn.execute(
                    "SELECT taluka,village FROM beneficiary_master WHERE master_id=? OR application_no=? LIMIT 1",
                    (f"APP:{app_no}", app_no),
                ).fetchone()
            current_master = (str(master_row[0] or "").strip(), str(master_row[1] or "").strip()) if master_row else ("", "")
            if current_master != old_master:
                if _same_location_pair(*current_master, *new_pair):
                    unchanged += 1
                else:
                    skipped += 1
                continue

            has_conflict = (_location_pair_conflicts(*current_app, *new_pair)
                            or _location_pair_conflicts(*current_master, *new_pair))
            if has_conflict and not allow_existing_location_overwrite:
                skipped += 1
                continue
            action = "GPS_OVERRIDE_EXISTING_LOCATION" if has_conflict else "UPDATED_FROM_GPS"
            conn.execute("""
                INSERT INTO gps_taluka_update_audit(
                    batch_id,application_no,latitude,longitude,coordinate_source,
                    old_taluka,old_village,old_master_taluka,old_master_village,
                    new_taluka,new_village,action,changed_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                batch_id, app_no, row.get("latitude"), row.get("longitude"), row.get("coordinate_source"),
                current_app[0], current_app[1], current_master[0], current_master[1],
                new_pair[0], new_pair[1], action, now,
            ))
            conn.execute(
                "UPDATE applications SET taluka=?,village=?,updated_at=? WHERE application_no=?",
                (new_pair[0], new_pair[1], now, app_no),
            )
            if master_exists and master_row is not None:
                conn.execute(
                    "UPDATE beneficiary_master SET taluka=?,village=?,updated_at=? WHERE master_id=? OR application_no=?",
                    (new_pair[0], new_pair[1], now, f"APP:{app_no}", app_no),
                )
            changed += 1
            if has_conflict:
                overridden += 1

        conn.execute("""
            UPDATE gps_taluka_update_batches
            SET updated_rows=?,unchanged_rows=?,skipped_rows=?,conflict_rows=?,overridden_rows=? WHERE batch_id=?
        """, (changed, unchanged, skipped, conflicts, overridden, batch_id))
        conn.commit()
    return {"batch_id": batch_id, "updated_rows": changed, "unchanged_rows": unchanged,
            "skipped_rows": skipped, "conflict_rows": conflicts, "overridden_rows": overridden}


def get_recent_gps_uploads(db_path: str | Path, limit: int = 5) -> pd.DataFrame:
    with closing(sqlite3.connect(str(db_path))) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='gps_taluka_update_batches'"
        ).fetchone()
        if not exists:
            return pd.DataFrame()
        _ensure_columns(conn, "gps_taluka_update_batches", {"conflict_rows": "INTEGER NOT NULL DEFAULT 0", "overridden_rows": "INTEGER NOT NULL DEFAULT 0"})
        conn.commit()
        return pd.read_sql_query("""
            SELECT batch_id,source_file,source_rows,valid_source_points,applications_checked,
                   exact_coordinate_matches,eligible_nmrda_matches,updated_rows,unchanged_rows,
                   skipped_rows,conflict_rows,overridden_rows,imported_at
            FROM gps_taluka_update_batches ORDER BY batch_id DESC LIMIT ?
        """, conn, params=(int(limit),))


def render_gps_daily_update_page(st: Any, project_root: str | Path) -> None:
    """Render the daily GPS uploader inside the Taluka Progress panel."""
    root = Path(project_root)
    db_path = root / "data" / "pmay_integrated.db"
    master_csv = root / "data" / "reference" / "nmrda_691_village_master.csv"

    st.caption(
        "Upload the latest GPS Village Excel. Only currently Verified PMAY applications are considered. "
        "Coordinates must match uniquely and the proposed Nagpur Taluka/Village must belong to the NMRDA 691-village master."
    )
    st.info(
        "Existing different Taluka/Village values in either Applications or Beneficiary Master are shown as conflicts and are not replaced automatically. "
        "You may explicitly approve GPS replacement after reviewing the conflict list. Every changed pair is recorded in the location audit."
    )
    history = get_recent_gps_uploads(db_path, limit=5)
    if not history.empty:
        latest = history.iloc[0]
        st.caption(f"Last GPS upload: {latest['source_file']} · {int(latest['updated_rows']):,} changed · {latest['imported_at']}")

    uploaded = st.file_uploader(
        "Upload today's GPS Village Excel (.xlsx)", type=["xlsx"], key="gps_daily_taluka_excel_upload"
    )
    if uploaded is not None:
        try:
            points, file_meta = load_gps_village_excel(uploaded.getvalue(), uploaded.name)
            candidates, metrics = build_daily_update_candidates(db_path, points, master_csv)
            file_meta.update(metrics)
            st.success(f"Excel checked: {file_meta['source_rows']:,} rows · {file_meta['valid_source_points']:,} valid GPS point rows.")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Verified applications checked", f"{metrics['applications_checked']:,}")
            m2.metric("Exact coordinate matches", f"{metrics['exact_coordinate_matches']:,}")
            m3.metric("NMRDA 691 matches", f"{metrics['eligible_nmrda_matches']:,}")
            m4.metric("Safe updates", f"{metrics['will_update']:,}")
            c1, c2, c3 = st.columns(3)
            c1.metric("Already current", f"{metrics['already_current']:,}")
            c2.metric("Existing location conflicts", f"{metrics['location_conflicts']:,}")
            c3.metric("Not eligible / no exact match", f"{metrics['outside_district'] + metrics['outside_691_master'] + metrics['no_exact_match'] + metrics['ambiguous_applications']:,}")

            preview = candidates.loc[candidates["mapping_status"].isin(["READY_TO_UPDATE", "ALREADY_CURRENT"])].copy()
            if not preview.empty:
                display = preview[["application_no", "old_taluka", "old_village", "new_taluka", "new_village", "latitude", "longitude", "mapping_status"]].rename(columns={
                    "application_no": "Application Number", "old_taluka": "Existing Taluka", "old_village": "Existing Village",
                    "new_taluka": "Proposed Taluka", "new_village": "Proposed Village", "latitude": "Latitude",
                    "longitude": "Longitude", "mapping_status": "Status",
                })
                st.dataframe(display.head(50), use_container_width=True, hide_index=True)
                st.caption(f"Showing first 50 of {len(preview):,} safe NMRDA matches. No changes occur until you confirm the update.")

            conflicts = candidates.loc[candidates["mapping_status"].eq("LOCATION_CONFLICT_REQUIRES_APPROVAL")].copy()
            preview_columns = [
                column for column in (
                    "application_no", "old_taluka", "old_village", "old_master_taluka",
                    "old_master_village", "new_taluka", "new_village", "mapping_status",
                ) if column in candidates.columns
            ]
            preview_payload = candidates[preview_columns].fillna("").astype(str).to_csv(index=False)
            preview_token = hashlib.sha256(preview_payload.encode("utf-8")).hexdigest()[:10]
            batch_token = str(int(history.iloc[0]["batch_id"])) if not history.empty else "0"
            upload_token = f"{file_meta['source_sha256'][:10]}_{preview_token}_{batch_token}"
            approval_key = f"confirm_gps_location_conflict_override_{upload_token}"
            apply_key = f"apply_daily_gps_taluka_update_{upload_token}"
            allow_override = False
            if not conflicts.empty:
                with st.expander(f"Review existing Taluka/Village conflicts ({len(conflicts):,})", expanded=False):
                    conflict_cols = ["application_no", "old_taluka", "old_village", "old_master_taluka", "old_master_village", "new_taluka", "new_village", "latitude", "longitude"]
                    st.dataframe(conflicts[conflict_cols].head(250), use_container_width=True, hide_index=True)
                    st.caption("The list is limited to the first 250 rows on screen. All conflict rows remain in the preview and audit counts.")
                    st.download_button(
                        "Download all location conflicts for review",
                        data=conflicts.to_csv(index=False).encode("utf-8-sig"),
                        file_name="PMAY_GPS_Taluka_Village_Conflicts.csv",
                        mime="text/csv", key="download_gps_location_conflicts",
                    )
                    # Approval is tied to the workbook, current DB preview and latest batch.
                    # A new file, changed locations, or completed batch requires fresh approval.
                    allow_override = st.checkbox(
                        "I confirm this GPS Excel is the authoritative current mapping and approve replacing the displayed different Taluka/Village values. All replacements will be audited.",
                        key=approval_key,
                    )

            excluded = metrics["outside_district"] + metrics["outside_691_master"] + metrics["no_exact_match"] + metrics["ambiguous_applications"]
            st.caption(f"Not eligible for update: {excluded:,} (outside Nagpur/NMRDA 691, no exact coordinate match, or ambiguous source coordinates).")
            can_apply = metrics["will_update"] > 0 or (allow_override and metrics["location_conflicts"] > 0)
            if st.button(
                "Update Verified Taluka & Village in Original PMAY App",
                type="primary", use_container_width=True,
                key=apply_key, disabled=not can_apply,
            ):
                result = apply_daily_gps_update(db_path, candidates, file_meta, allow_existing_location_overwrite=allow_override)
                st.cache_data.clear()
                st.success(
                    f"GPS update completed. Updated {result['updated_rows']:,}; overridden existing values {result['overridden_rows']:,}; "
                    f"already current {result['unchanged_rows']:,}; skipped {result['skipped_rows']:,}. Batch ID: {result['batch_id']}."
                )
                st.rerun()
        except Exception as exc:
            st.error(f"GPS Excel could not be processed: {type(exc).__name__}: {exc}")

    with st.expander("Daily GPS upload history", expanded=False):
        if history.empty:
            st.caption("No GPS Taluka/Village upload has been applied yet.")
        else:
            st.dataframe(history, use_container_width=True, hide_index=True)

