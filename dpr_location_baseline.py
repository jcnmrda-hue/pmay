"""One-time, application-number keyed Taluka/Village baseline from DPR 1–6.

This source is bundled into the single daily GPS Taluka/Village page. It is not
an additional daily upload workflow. Only unique latest-DPR application
assignments are eligible. Conflicts/missing locations are held outside the
import file and existing different application locations are never overwritten.
"""
from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from taluka_analytics import canonical_taluka
from status_rules import resolve_application_status

REQUIRED_COLUMNS = {
    "application_no", "dpr_no", "district", "taluka", "village",
    "gram_panchayat", "source_file", "source_sheet", "source_row",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS dpr_location_update_batches (
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_file TEXT NOT NULL,
    source_sha256 TEXT NOT NULL UNIQUE,
    reference_rows INTEGER NOT NULL DEFAULT 0,
    applications_found INTEGER NOT NULL DEFAULT 0,
    ready_rows INTEGER NOT NULL DEFAULT 0,
    updated_rows INTEGER NOT NULL DEFAULT 0,
    unchanged_rows INTEGER NOT NULL DEFAULT 0,
    conflict_rows INTEGER NOT NULL DEFAULT 0,
    missing_application_rows INTEGER NOT NULL DEFAULT 0,
    skipped_rows INTEGER NOT NULL DEFAULT 0,
    imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dpr_location_update_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL,
    application_no TEXT NOT NULL,
    dpr_no TEXT,
    old_taluka TEXT,
    old_village TEXT,
    old_master_taluka TEXT,
    old_master_village TEXT,
    old_manual_taluka TEXT,
    old_manual_village TEXT,
    old_register_taluka TEXT,
    old_register_village TEXT,
    new_taluka TEXT NOT NULL,
    new_village TEXT NOT NULL,
    source_file TEXT,
    source_sheet TEXT,
    source_row TEXT,
    action TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    FOREIGN KEY(batch_id) REFERENCES dpr_location_update_batches(batch_id)
);
CREATE INDEX IF NOT EXISTS idx_dpr_location_audit_app
    ON dpr_location_update_audit(application_no, changed_at);
CREATE TABLE IF NOT EXISTS dpr_location_gp_reference (
    application_no TEXT PRIMARY KEY,
    gram_panchayat TEXT NOT NULL,
    dpr_no TEXT,
    source_file TEXT,
    source_sheet TEXT,
    source_row TEXT,
    source_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dpr_location_gp_sync_batches (
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_sha256 TEXT NOT NULL UNIQUE,
    source_file TEXT NOT NULL,
    reference_rows INTEGER NOT NULL DEFAULT 0,
    inserted_rows INTEGER NOT NULL DEFAULT 0,
    conflict_rows INTEGER NOT NULL DEFAULT 0,
    skipped_rows INTEGER NOT NULL DEFAULT 0,
    synced_at TEXT NOT NULL
);
"""


def _norm(value: Any) -> str:
    import re
    import unicodedata
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode("ascii").casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _is_blank(value: Any) -> bool:
    return _norm(value) in {"", "none", "nan", "null", "not mapped", "not available", "unknown"}


def _same_taluka(left: Any, right: Any) -> bool:
    return canonical_taluka(left) == canonical_taluka(right)


def load_dpr_location_reference(csv_path: str | Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    path = Path(csv_path)
    if not path.is_file():
        raise FileNotFoundError(f"DPR Taluka/Village reference file not found: {path}")
    payload = path.read_bytes()
    frame = pd.read_csv(path, dtype=str, keep_default_na=False).fillna("")
    missing = REQUIRED_COLUMNS - set(frame.columns)
    if missing:
        raise ValueError(f"DPR reference CSV is missing columns: {', '.join(sorted(missing))}")
    frame["application_no"] = frame["application_no"].astype(str).str.strip().str.upper()
    frame["taluka"] = frame["taluka"].astype(str).str.strip()
    frame["village"] = frame["village"].astype(str).str.strip()
    invalid = frame["application_no"].eq("") | frame["taluka"].map(_is_blank) | frame["village"].map(_is_blank)
    if invalid.any():
        raise ValueError(f"DPR reference contains {int(invalid.sum())} rows without an Application Number, Taluka or Village.")
    duplicates = frame["application_no"].duplicated(keep=False)
    if duplicates.any():
        sample = frame.loc[duplicates, "application_no"].head(5).tolist()
        raise ValueError(f"DPR reference must have one row per Application Number. Duplicate examples: {', '.join(sample)}")
    meta = {
        "source_file": path.name,
        "source_sha256": hashlib.sha256(payload).hexdigest(),
        "reference_rows": int(len(frame)),
        "nmrda_691_village_exact": int(frame.get("nmrda_691_village_exact", pd.Series(dtype=str)).eq("1").sum()),
        "nmrda_691_gp_exact": int(frame.get("nmrda_691_gp_exact", pd.Series(dtype=str)).eq("1").sum()),
    }
    return frame, meta


def _pair_conflicts(old_taluka: Any, old_village: Any, new_taluka: Any, new_village: Any) -> bool:
    """True when any non-empty existing location component disagrees with source."""
    if not _is_blank(old_taluka) and not _same_taluka(old_taluka, new_taluka):
        return True
    if not _is_blank(old_village) and _norm(old_village) != _norm(new_village):
        return True
    return False


def _pair_complete_same(old_taluka: Any, old_village: Any, new_taluka: Any, new_village: Any) -> bool:
    return (not _is_blank(old_taluka) and not _is_blank(old_village)
            and _same_taluka(old_taluka, new_taluka) and _norm(old_village) == _norm(new_village))


def _rollup_location_pairs(rows: list[tuple[Any, Any]]) -> tuple[str, str]:
    """Return an unambiguous Taluka/Village pair, or an explicit review marker."""
    usable = [(str(t or "").strip(), str(v or "").strip()) for t, v in rows
              if not (_is_blank(t) and _is_blank(v))]
    if not usable:
        return "", ""
    talukas = {canonical_taluka(t) for t, _v in usable if not _is_blank(t)}
    villages = {_norm(v) for _t, v in usable if not _is_blank(v)}
    taluka = next(iter(talukas)) if len(talukas) == 1 else ("Multiple / Review" if len(talukas) > 1 else "")
    if len(villages) == 1:
        village = next(v for _t, v in usable if not _is_blank(v))
    elif len(villages) > 1:
        village = "Multiple / Review"
    else:
        village = ""
    return taluka, village


def _read_manual_location_map(conn: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='application_location_mappings'"
    ).fetchone()
    if not exists:
        return {}
    rows = conn.execute("SELECT application_no,taluka,village FROM application_location_mappings").fetchall()
    result: dict[str, tuple[str, str]] = {}
    for app_no, taluka, village in rows:
        key = str(app_no or "").strip().upper()
        if key:
            result[key] = (str(taluka or "").strip(), str(village or "").strip())
    return result


def _read_register_location_map(db_path: str | Path) -> dict[str, tuple[str, str]]:
    """Load GP register locations, retaining conflicts instead of choosing a row."""
    sidecar = Path(db_path).resolve().parent / "taluka_village_beneficiary_register.db"
    if not sidecar.is_file():
        return {}
    with closing(sqlite3.connect(str(sidecar))) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='taluka_village_register_rows'"
        ).fetchone()
        if not exists:
            return {}
        rows = conn.execute(
            "SELECT application_no,taluka,village,duplicate_flag FROM taluka_village_register_rows"
        ).fetchall()
    grouped: dict[str, list[tuple[Any, Any]]] = {}
    for app_no, taluka, village, duplicate_flag in rows:
        key = str(app_no or "").strip().upper()
        if not key or str(duplicate_flag or "").strip().casefold() in {"yes", "duplicate", "1", "true"}:
            continue
        grouped.setdefault(key, []).append((taluka, village))
    return {key: _rollup_location_pairs(pairs) for key, pairs in grouped.items()}


def build_dpr_location_candidates(
    db_path: str | Path, reference_csv: str | Path
) -> tuple[pd.DataFrame, dict[str, int], dict[str, Any]]:
    """Build exact Application Number candidates and cross-check every location source."""
    reference, meta = load_dpr_location_reference(reference_csv)
    with closing(sqlite3.connect(str(db_path))) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='applications'"
        ).fetchone()
        if not exists:
            raise ValueError("PMAY database does not contain the applications table.")
        app_columns = {row[1] for row in conn.execute("PRAGMA table_info(applications)")}
        status_fields = ["application_no", "taluka", "village", "in_received", "in_verified", "in_pending", "in_rejected", "in_withdrawn", "application_status_raw"]
        select_sql = ",".join(col if col in app_columns else f"'' AS {col}" for col in status_fields)
        current: dict[str, tuple[str, str]] = {}
        current_status_by_app: dict[str, str] = {}
        verified_ids: set[str] = set()
        for app_row in conn.execute(f"SELECT {select_sql} FROM applications"):
            values = dict(zip(status_fields, app_row))
            app_no = str(values.get("application_no") or "").strip().upper()
            if not app_no:
                continue
            current[app_no] = (str(values.get("taluka") or "").strip(), str(values.get("village") or "").strip())
            resolved_status = resolve_application_status(values)
            current_status_by_app[app_no] = resolved_status
            if resolved_status == "Verified":
                verified_ids.add(app_no)
        master_location_rows: dict[str, list[tuple[Any, Any]]] = {}
        has_master = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='beneficiary_master'"
        ).fetchone() is not None
        if has_master:
            master_cols = {row[1] for row in conn.execute("PRAGMA table_info(beneficiary_master)")}
            if {"application_no", "master_id", "taluka", "village"}.issubset(master_cols):
                for r in conn.execute("SELECT application_no,master_id,taluka,village FROM beneficiary_master"):
                    app_no = str(r[0] or "").strip().upper()
                    if not app_no and str(r[1] or "").startswith("APP:"):
                        app_no = str(r[1])[4:].strip().upper()
                    if app_no:
                        master_location_rows.setdefault(app_no, []).append((r[2], r[3]))

        master_locations = {key: _rollup_location_pairs(pairs) for key, pairs in master_location_rows.items()}
        manual_locations = _read_manual_location_map(conn)

    register_locations = _read_register_location_map(db_path)

    rows: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for source in reference.to_dict("records"):
        app_no = str(source["application_no"]).strip().upper()
        new_taluka = str(source["taluka"]).strip()
        new_village = str(source["village"]).strip()
        if app_no in current and current_status_by_app.get(app_no) in {"Rejected", "Withdrawn"}:
            excluded_status = current_status_by_app[app_no]
            counts[f"{excluded_status.upper()}_EXCLUDED"] = counts.get(f"{excluded_status.upper()}_EXCLUDED", 0) + 1
            continue
        if app_no not in current:
            old_taluka = old_village = ""
            old_master_taluka = old_master_village = ""
            old_manual_taluka = old_manual_village = ""
            old_register_taluka = old_register_village = ""
            has_master_row = False
            status = "APPLICATION_NOT_IN_CURRENT_DATABASE"
        elif app_no not in verified_ids:
            old_taluka, old_village = current[app_no]
            old_master_taluka, old_master_village = master_locations.get(app_no, ("", ""))
            old_manual_taluka, old_manual_village = manual_locations.get(app_no, ("", ""))
            old_register_taluka, old_register_village = register_locations.get(app_no, ("", ""))
            has_master_row = app_no in master_locations
            status = "APPLICATION_NOT_VERIFIED"
        else:
            old_taluka, old_village = current[app_no]
            old_master_taluka, old_master_village = master_locations.get(app_no, ("", ""))
            old_manual_taluka, old_manual_village = manual_locations.get(app_no, ("", ""))
            old_register_taluka, old_register_village = register_locations.get(app_no, ("", ""))
            has_master_row = app_no in master_locations
            app_conflict = _pair_conflicts(old_taluka, old_village, new_taluka, new_village)
            master_conflict = _pair_conflicts(old_master_taluka, old_master_village, new_taluka, new_village)
            manual_conflict = _pair_conflicts(old_manual_taluka, old_manual_village, new_taluka, new_village)
            register_conflict = _pair_conflicts(old_register_taluka, old_register_village, new_taluka, new_village)
            if app_conflict or master_conflict or manual_conflict or register_conflict:
                status = "EXISTING_LOCATION_CONFLICT"
            elif (_pair_complete_same(old_taluka, old_village, new_taluka, new_village)
                  and (not has_master_row or _pair_complete_same(old_master_taluka, old_master_village, new_taluka, new_village))
                  and (app_no not in manual_locations or _pair_complete_same(old_manual_taluka, old_manual_village, new_taluka, new_village))
                  and (app_no not in register_locations or _pair_complete_same(old_register_taluka, old_register_village, new_taluka, new_village))):
                status = "ALREADY_CURRENT"
            else:
                status = "READY_TO_UPDATE"
        counts[status] = counts.get(status, 0) + 1
        rows.append({
            "application_no": app_no,
            "resolved_application_status": current_status_by_app.get(app_no, "Not in PMAY database"),
            "dpr_no": source.get("dpr_no", ""),
            "old_taluka": old_taluka,
            "old_village": old_village,
            "old_master_taluka": old_master_taluka,
            "old_master_village": old_master_village,
            "old_manual_taluka": old_manual_taluka,
            "old_manual_village": old_manual_village,
            "old_register_taluka": old_register_taluka,
            "old_register_village": old_register_village,
            "has_master_row": int(has_master_row),
            "new_taluka": new_taluka,
            "new_village": new_village,
            "gram_panchayat": source.get("gram_panchayat", ""),
            "source_file": source.get("source_file", ""),
            "source_sheet": source.get("source_sheet", ""),
            "source_row": source.get("source_row", ""),
            "nmrda_691_village_exact": source.get("nmrda_691_village_exact", "0"),
            "nmrda_691_gp_exact": source.get("nmrda_691_gp_exact", "0"),
            "mapping_status": status,
        })
    candidates = pd.DataFrame(rows)
    metrics = {
        "reference_rows": int(len(reference)),
        "applications_found": int(len(reference) - counts.get("APPLICATION_NOT_IN_CURRENT_DATABASE", 0)),
        "verified_applications_found": int(sum(1 for app in reference["application_no"] if str(app).strip().upper() in verified_ids)),
        "ready_to_update": int(counts.get("READY_TO_UPDATE", 0)),
        "already_current": int(counts.get("ALREADY_CURRENT", 0)),
        "existing_conflicts": int(counts.get("EXISTING_LOCATION_CONFLICT", 0)),
        "missing_applications": int(counts.get("APPLICATION_NOT_IN_CURRENT_DATABASE", 0)),
        "non_verified_applications": int(counts.get("APPLICATION_NOT_VERIFIED", 0)),
        "excluded_rejected_applications": int(counts.get("REJECTED_EXCLUDED", 0)),
        "excluded_withdrawn_applications": int(counts.get("WITHDRAWN_EXCLUDED", 0)),
        "beneficiary_master_locations_checked": int(sum(1 for app in reference["application_no"] if str(app).strip().upper() in master_locations)),
        "manual_locations_checked": int(sum(1 for app in reference["application_no"] if str(app).strip().upper() in manual_locations)),
        "gp_register_locations_checked": int(sum(1 for app in reference["application_no"] if str(app).strip().upper() in register_locations)),
        "nmrda_691_village_exact": int(meta["nmrda_691_village_exact"]),
        "nmrda_691_gp_exact": int(meta["nmrda_691_gp_exact"]),
    }
    return candidates, metrics, meta


def get_dpr_location_import_status(db_path: str | Path, source_sha256: str) -> dict[str, Any] | None:
    with closing(sqlite3.connect(str(db_path))) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dpr_location_update_batches'"
        ).fetchone()
        if not exists:
            return None
        row = conn.execute("""
            SELECT batch_id,source_file,reference_rows,applications_found,ready_rows,updated_rows,
                   unchanged_rows,conflict_rows,missing_application_rows,skipped_rows,imported_at
            FROM dpr_location_update_batches WHERE source_sha256=?
        """, (source_sha256,)).fetchone()
    if not row:
        return None
    keys = ["batch_id", "source_file", "reference_rows", "applications_found", "ready_rows", "updated_rows",
            "unchanged_rows", "conflict_rows", "missing_application_rows", "skipped_rows", "imported_at"]
    return dict(zip(keys, row))


def apply_dpr_location_baseline(
    db_path: str | Path, candidates: pd.DataFrame, metadata: dict[str, Any]
) -> dict[str, Any]:
    """Import safe unique DPR pairs; preserve any different existing location."""
    if not metadata.get("source_sha256"):
        raise ValueError("Missing DPR reference SHA-256; refusing to import an unverified reference.")
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    changed = 0
    unchanged = int(candidates["mapping_status"].eq("ALREADY_CURRENT").sum()) if not candidates.empty else 0
    conflicts = int(candidates["mapping_status"].eq("EXISTING_LOCATION_CONFLICT").sum()) if not candidates.empty else 0
    missing_apps = int(candidates["mapping_status"].eq("APPLICATION_NOT_IN_CURRENT_DATABASE").sum()) if not candidates.empty else 0
    skipped = 0

    with closing(sqlite3.connect(str(db_path), timeout=30)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA)
        audit_columns = {row[1] for row in conn.execute("PRAGMA table_info(dpr_location_update_audit)")}
        for column in (
            "old_master_taluka", "old_master_village",
            "old_manual_taluka", "old_manual_village",
            "old_register_taluka", "old_register_village",
        ):
            if column not in audit_columns:
                conn.execute(f"ALTER TABLE dpr_location_update_audit ADD COLUMN {column} TEXT")
        prior = conn.execute(
            "SELECT batch_id,updated_rows,unchanged_rows,conflict_rows,skipped_rows FROM dpr_location_update_batches WHERE source_sha256=?",
            (metadata["source_sha256"],),
        ).fetchone()
        if prior:
            return {
                "batch_id": int(prior[0]), "updated_rows": int(prior[1]),
                "unchanged_rows": int(prior[2]), "conflict_rows": int(prior[3]),
                "skipped_rows": int(prior[4]), "already_imported": True,
            }
        conn.execute("BEGIN IMMEDIATE")
        master_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='beneficiary_master'"
        ).fetchone() is not None
        manual_locations_current = _read_manual_location_map(conn)
        register_locations_current = _read_register_location_map(db_path)
        cursor = conn.execute("""
            INSERT INTO dpr_location_update_batches(
                source_file,source_sha256,reference_rows,applications_found,ready_rows,updated_rows,
                unchanged_rows,conflict_rows,missing_application_rows,skipped_rows,imported_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """, (
            metadata.get("source_file", "DPR 1-6 Taluka Village reference"), metadata["source_sha256"],
            int(metadata.get("reference_rows", len(candidates))), int(metadata.get("applications_found", 0)),
            int(candidates["mapping_status"].eq("READY_TO_UPDATE").sum()) if not candidates.empty else 0,
            0, unchanged, conflicts, missing_apps, 0, now,
        ))
        batch_id = int(cursor.lastrowid)

        ready = candidates.loc[candidates["mapping_status"].eq("READY_TO_UPDATE")] if not candidates.empty else candidates
        for row in ready.to_dict("records"):
            app_no = str(row.get("application_no") or "").strip().upper()
            old_taluka = str(row.get("old_taluka") or "").strip()
            old_village = str(row.get("old_village") or "").strip()
            new_taluka = str(row.get("new_taluka") or "").strip()
            new_village = str(row.get("new_village") or "").strip()
            app_columns = {item[1] for item in conn.execute("PRAGMA table_info(applications)")}
            status_fields = ["application_no", "taluka", "village", "in_received", "in_verified", "in_pending", "in_rejected", "in_withdrawn", "application_status_raw"]
            select_sql = ",".join(col if col in app_columns else f"'' AS {col}" for col in status_fields)
            current = conn.execute(
                f"SELECT {select_sql} FROM applications WHERE application_no=?", (app_no,)
            ).fetchone()
            if current is None:
                skipped += 1
                continue
            current_values = dict(zip(status_fields, current))
            if resolve_application_status(current_values) != "Verified":
                skipped += 1
                continue
            current_app_pair = (str(current_values.get("taluka") or "").strip(), str(current_values.get("village") or "").strip())
            preview_app_pair = (old_taluka, old_village)
            if current_app_pair != preview_app_pair:
                if _pair_complete_same(current_app_pair[0], current_app_pair[1], new_taluka, new_village):
                    unchanged += 1
                    continue
                skipped += 1
                continue

            master_row = None
            if master_exists:
                master_row = conn.execute(
                    "SELECT taluka,village FROM beneficiary_master WHERE master_id=? OR application_no=? LIMIT 1",
                    (f"APP:{app_no}", app_no),
                ).fetchone()
            current_master_pair = (str(master_row[0] or "").strip(), str(master_row[1] or "").strip()) if master_row else ("", "")
            preview_master_pair = (str(row.get("old_master_taluka") or "").strip(), str(row.get("old_master_village") or "").strip())
            if current_master_pair != preview_master_pair:
                if _pair_complete_same(current_master_pair[0], current_master_pair[1], new_taluka, new_village):
                    unchanged += 1
                    continue
                skipped += 1
                continue

            current_manual_pair = manual_locations_current.get(app_no, ("", ""))
            preview_manual_pair = (str(row.get("old_manual_taluka") or "").strip(), str(row.get("old_manual_village") or "").strip())
            if current_manual_pair != preview_manual_pair:
                if _pair_complete_same(*current_manual_pair, new_taluka, new_village):
                    unchanged += 1
                    continue
                skipped += 1
                continue

            current_register_pair = register_locations_current.get(app_no, ("", ""))
            preview_register_pair = (str(row.get("old_register_taluka") or "").strip(), str(row.get("old_register_village") or "").strip())
            if current_register_pair != preview_register_pair:
                if _pair_complete_same(*current_register_pair, new_taluka, new_village):
                    unchanged += 1
                    continue
                skipped += 1
                continue

            if any(_pair_conflicts(*pair, new_taluka, new_village) for pair in (
                current_app_pair, current_master_pair, current_manual_pair, current_register_pair
            )):
                conflicts += 1
                skipped += 1
                continue

            conn.execute("""
                INSERT INTO dpr_location_update_audit(
                    batch_id,application_no,dpr_no,old_taluka,old_village,old_master_taluka,old_master_village,
                    old_manual_taluka,old_manual_village,old_register_taluka,old_register_village,
                    new_taluka,new_village,source_file,source_sheet,source_row,action,changed_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                batch_id, app_no, str(row.get("dpr_no") or ""), old_taluka, old_village,
                current_master_pair[0], current_master_pair[1],
                current_manual_pair[0], current_manual_pair[1],
                current_register_pair[0], current_register_pair[1], new_taluka, new_village,
                str(row.get("source_file") or ""), str(row.get("source_sheet") or ""),
                str(row.get("source_row") or ""), "UPDATED_FROM_DPR_REFERENCE", now,
            ))
            conn.execute(
                "UPDATE applications SET taluka=?,village=?,updated_at=? WHERE application_no=?",
                (new_taluka, new_village, now, app_no),
            )
            if master_exists and master_row is not None:
                conn.execute(
                    "UPDATE beneficiary_master SET taluka=?,village=?,updated_at=? WHERE master_id=? OR application_no=?",
                    (new_taluka, new_village, now, f"APP:{app_no}", app_no),
                )
            changed += 1

        conn.execute("""
            UPDATE dpr_location_update_batches
            SET updated_rows=?,unchanged_rows=?,conflict_rows=?,skipped_rows=? WHERE batch_id=?
        """, (changed, unchanged, conflicts, skipped, batch_id))
        conn.commit()
    return {"batch_id": batch_id, "updated_rows": changed, "unchanged_rows": unchanged,
            "conflict_rows": conflicts, "skipped_rows": skipped, "already_imported": False}


def ensure_dpr_location_baseline_once(
    db_path: str | Path, reference_csv: str | Path
) -> dict[str, Any]:
    """Apply the exact-ID location baseline once, with a SQLite backup first.

    Only currently Verified records whose existing Application, Beneficiary
    Master, manual mapping and GP-register values are blank or agree with the
    source are updated. Different or ambiguous locations are left untouched
    and remain visible as review cases in the dashboards.
    """
    _reference, metadata = load_dpr_location_reference(reference_csv)
    prior = get_dpr_location_import_status(db_path, metadata["source_sha256"])
    if prior:
        return {**prior, "already_imported": True, "backup_path": ""}

    candidates, metrics, metadata = build_dpr_location_candidates(db_path, reference_csv)
    backup_path = ""
    ready_count = int(metrics.get("ready_to_update", 0))
    if ready_count:
        backup_dir = Path(db_path).resolve().parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
        backup_file = backup_dir / f"pmay_before_dpr_location_baseline_{stamp}.db"
        with closing(sqlite3.connect(str(db_path), timeout=30)) as source:
            with closing(sqlite3.connect(str(backup_file), timeout=30)) as destination:
                source.backup(destination)
        backup_path = str(backup_file)

    result = apply_dpr_location_baseline(db_path, candidates, {**metadata, **metrics})
    return {**metrics, **result, "backup_path": backup_path}


def sync_dpr_gram_panchayat_reference(
    db_path: str | Path, reference_csv: str | Path
) -> dict[str, Any]:
    """Store exact-ID DPR Gram Panchayat labels without changing NOC decisions.

    Only currently Verified applications whose location candidate is safe
    (already current or eligible for the one-time Taluka/Village baseline) are
    included. Existing officer-entered NOC GP values and GP-register labels
    retain higher display priority.
    """
    reference, metadata = load_dpr_location_reference(reference_csv)
    candidates, metrics, _meta = build_dpr_location_candidates(db_path, reference_csv)
    safe_status = {"READY_TO_UPDATE", "ALREADY_CURRENT"}
    safe_ids = set(
        candidates.loc[candidates["mapping_status"].isin(safe_status), "application_no"].astype(str)
    )
    source_by_id = reference.set_index("application_no").to_dict("index")
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    inserted = conflicts = skipped = 0
    with closing(sqlite3.connect(str(db_path), timeout=30)) as conn:
        conn.executescript(SCHEMA)
        prior = conn.execute(
            "SELECT batch_id,inserted_rows,conflict_rows,skipped_rows FROM dpr_location_gp_sync_batches WHERE source_sha256=?",
            (metadata["source_sha256"],),
        ).fetchone()
        if prior:
            return {
                "batch_id": int(prior[0]), "inserted_rows": int(prior[1]),
                "conflict_rows": int(prior[2]), "skipped_rows": int(prior[3]),
                "already_imported": True,
            }
        cursor = conn.execute(
            "INSERT INTO dpr_location_gp_sync_batches(source_sha256,source_file,reference_rows,synced_at) VALUES(?,?,?,?)",
            (metadata["source_sha256"], metadata["source_file"], int(len(reference)), now),
        )
        batch_id = int(cursor.lastrowid)
        for app_no in sorted(safe_ids):
            source = source_by_id.get(app_no, {})
            gp = str(source.get("gram_panchayat") or "").strip()
            if not gp or _is_blank(gp):
                skipped += 1
                continue
            old = conn.execute(
                "SELECT gram_panchayat FROM dpr_location_gp_reference WHERE application_no=?",
                (app_no,),
            ).fetchone()
            if old:
                if _norm(old[0]) != _norm(gp):
                    conflicts += 1
                else:
                    skipped += 1
                continue
            conn.execute(
                """INSERT INTO dpr_location_gp_reference(
                    application_no,gram_panchayat,dpr_no,source_file,source_sheet,source_row,source_sha256,created_at
                ) VALUES(?,?,?,?,?,?,?,?)""",
                (app_no, gp, str(source.get("dpr_no") or ""), str(source.get("source_file") or ""),
                 str(source.get("source_sheet") or ""), str(source.get("source_row") or ""), metadata["source_sha256"], now),
            )
            inserted += 1
        conn.execute(
            "UPDATE dpr_location_gp_sync_batches SET inserted_rows=?,conflict_rows=?,skipped_rows=? WHERE batch_id=?",
            (inserted, conflicts, skipped, batch_id),
        )
        conn.commit()
    return {
        "batch_id": batch_id, "inserted_rows": inserted, "conflict_rows": conflicts,
        "skipped_rows": skipped, "already_imported": False,
        "verified_reference_rows": int(metrics.get("verified_applications_found", 0)),
    }


def render_dpr_baseline_section(st: Any, project_root: str | Path) -> None:
    """Render a one-time baseline import inside the only Taluka/Village page."""
    root = Path(project_root)
    db_path = root / "data" / "pmay_integrated.db"
    reference_csv = root / "data" / "reference" / "dpr_taluka_village_reference.csv"
    review_csv = root / "data" / "reference" / "dpr_taluka_village_review_queue.csv"
    st.subheader("One-time Initial Taluka/Village Data — DPR 1 to DPR 6")
    st.caption(
        "This one-time starting reference is bundled from the supplied DPR Taluka-wise/Village-wise workbooks and is matched by exact Application Number. Only currently Verified applications are eligible. Your daily upload remains the GPS Village Excel above."
    )
    try:
        candidates, metrics, metadata = build_dpr_location_candidates(db_path, reference_csv)
        prior = get_dpr_location_import_status(db_path, metadata["source_sha256"])
    except Exception as exc:
        st.error(f"DPR Taluka/Village baseline could not be read: {type(exc).__name__}: {exc}")
        st.divider()
        return

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Unique DPR mappings", f"{metrics['reference_rows']:,}")
    c2.metric("Verified applications", f"{metrics['verified_applications_found']:,}")
    c3.metric("Ready to update", f"{metrics['ready_to_update']:,}")
    c4.metric("Existing location conflicts", f"{metrics['existing_conflicts']:,}")
    c5.metric("Non-verified excluded", f"{metrics['non_verified_applications']:,}")

    st.caption(
        f"NMRDA 691 reference check: exact Village matches {metrics['nmrda_691_village_exact']:,}; "
        f"exact Gram Panchayat matches {metrics['nmrda_691_gp_exact']:,}. "
        "The DPR location is kept as supplied; a non-exact 691 text match is not treated as a conflict or silently renamed."
    )
    if metrics["missing_applications"]:
        st.warning(f"{metrics['missing_applications']:,} DPR Application Numbers are not present in this PMAY database and will be skipped.")
    if metrics.get("non_verified_applications", 0):
        st.caption(f"{metrics['non_verified_applications']:,} applications that are not currently Verified are excluded from this Taluka/Village baseline.")
    if metrics["existing_conflicts"]:
        st.warning(f"{metrics['existing_conflicts']:,} applications already have a different non-empty Taluka/Village in this database. They will not be overwritten.")

    if prior:
        st.success(
            f"This exact DPR reference has already been imported (Batch {prior['batch_id']}). "
            f"Updated {prior['updated_rows']:,}; already current {prior['unchanged_rows']:,}; "
            f"conflicts {prior['conflict_rows']:,}; skipped {prior['skipped_rows']:,}."
        )
    else:
        st.info(
            "The source review found 49 Application Numbers with conflicting location entries in their latest DPR and "
            "3 without a usable Taluka/Village pair. These 52 applications are excluded and placed in the bundled review queue."
        )
        with st.expander("Preview eligible DPR Taluka/Village updates", expanded=False):
            preview = candidates.loc[candidates["mapping_status"].eq("READY_TO_UPDATE")].copy()
            show = preview[["application_no", "resolved_application_status", "dpr_no", "old_taluka", "old_village", "new_taluka", "new_village", "nmrda_691_village_exact", "nmrda_691_gp_exact"]].head(100)
            st.dataframe(show, use_container_width=True, hide_index=True)
            st.caption(f"Showing up to 100 of {len(preview):,} ready records. Existing different locations are excluded.")
        if review_csv.is_file():
            st.download_button(
                "Download the 52-application DPR review queue",
                data=review_csv.read_bytes(),
                file_name="DPR_Taluka_Village_Review_Queue.csv",
                mime="text/csv",
                key="download_dpr_location_review_queue",
            )
        confirmed = st.checkbox(
            "I approve importing the unique latest-DPR Taluka/Village records by exact Application Number. "
            "Records not text-matched to the 691-village master will retain their original DPR village names.",
            key="confirm_dpr_location_baseline_import",
        )
        if st.button(
            "Apply Initial DPR Taluka & Village Data to PMAY",
            type="primary", use_container_width=True,
            disabled=(not confirmed or metrics["ready_to_update"] == 0),
            key="apply_dpr_taluka_village_baseline",
        ):
            result = apply_dpr_location_baseline(db_path, candidates, {**metadata, **metrics})
            st.cache_data.clear()
            st.success(
                f"DPR baseline applied. Updated: {result['updated_rows']:,}; already current: "
                f"{result['unchanged_rows']:,}; existing conflicts: {result['conflict_rows']:,}; "
                f"skipped after recheck: {result['skipped_rows']:,}. Batch ID: {result['batch_id']}."
            )
            st.rerun()
    st.divider()
