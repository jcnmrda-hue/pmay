"""Single, deterministic application-status resolution shared by all PMAY views.

Source-export memberships are retained in their original flags for traceability.
The displayed/current status is made exclusive using the project's established
source precedence: Rejected > Withdrawn > Pending > Verified > Not Verified > Received.
"""
from __future__ import annotations

from typing import Any, Mapping


OPERATIONALLY_EXCLUDED_STATUSES = frozenset({"Rejected", "Withdrawn"})


def is_operationally_trackable_status(status: Any) -> bool:
    """Return False for citizen statuses excluded from operational panels."""
    return str(status or "").strip() not in OPERATIONALLY_EXCLUDED_STATUSES


def _value(row: Any, key: str) -> Any:
    """Read from dict, pandas Series, or sqlite3.Row without assumptions."""
    getter = getattr(row, "get", None)
    if callable(getter):
        return getter(key)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return None


def _is_set(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().casefold()
    return text not in {"", "0", "0.0", "false", "no", "none", "nan", "nat", "<na>"}


def _raw_status(value: Any) -> str:
    text = "" if value is None else str(value).strip()
    compact = "".join(ch for ch in text.casefold() if ch.isalnum())
    if "notverified" in compact or "notverify" in compact:
        return "Not Verified"
    if "withdraw" in compact:
        return "Withdrawn"
    if "reject" in compact:
        return "Rejected"
    if "pending" in compact:
        return "Pending"
    if "verif" in compact:
        return "Verified"
    if "receiv" in compact or "submitted" in compact:
        return "Received"
    return ""


def resolve_application_status(row: Mapping[str, Any]) -> str:
    """Return one canonical current status, never a multi-status conflict label."""
    precedence = (
        ("Rejected", "in_rejected"),
        ("Withdrawn", "in_withdrawn"),
        ("Pending", "in_pending"),
        ("Verified", "in_verified"),
    )
    for label, field in precedence:
        if _is_set(_value(row, field)):
            return label

    raw = _raw_status(_value(row, "application_status_raw"))
    if raw:
        return raw
    if _is_set(_value(row, "in_received")):
        return "Received"
    return "Imported / Status not found"


def status_case_sql(alias: str = "a") -> str:
    """SQL expression equivalent to resolve_application_status().

    Source flags are not assumed to be integer-only: imports may contain TRUE,
    yes, or other non-zero text values. Raw status labels are compacted across
    common separators so e.g. "Not- Verified" never becomes "Verified".
    """
    def truthy(column: str) -> str:
        value = f"LOWER(TRIM(CAST(COALESCE({alias}.{column},'') AS TEXT)))"
        return f"{value} NOT IN ('','0','0.0','false','no','none','nan','nat','<na>')"

    raw = f"LOWER(COALESCE({alias}.application_status_raw,''))"
    compact = raw
    for separator in (" ", "-", "_", ".", "/", "\\", ":", ";", ",", "(", ")", "[", "]", "{", "}"):
        compact = f"REPLACE({compact},'{separator}','')"
    for codepoint in (9, 10, 13):
        compact = f"REPLACE({compact},CHAR({codepoint}),'')"

    return f"""CASE
        WHEN {truthy('in_rejected')} THEN 'Rejected'
        WHEN {truthy('in_withdrawn')} THEN 'Withdrawn'
        WHEN {truthy('in_pending')} THEN 'Pending'
        WHEN {truthy('in_verified')} THEN 'Verified'
        WHEN {compact} LIKE '%notverified%' OR {compact} LIKE '%notverify%' THEN 'Not Verified'
        WHEN {compact} LIKE '%withdraw%' THEN 'Withdrawn'
        WHEN {compact} LIKE '%reject%' THEN 'Rejected'
        WHEN {compact} LIKE '%pending%' THEN 'Pending'
        WHEN {compact} LIKE '%verif%' THEN 'Verified'
        WHEN {truthy('in_received')} THEN 'Received'
        ELSE 'Imported / Status not found'
    END"""
