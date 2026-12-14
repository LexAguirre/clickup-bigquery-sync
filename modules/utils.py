"""
Shared utility functions for date parsing, UTC timestamp conversion, status/progress mapping,
and BigQuery identifier sanitization.
"""

import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import pandas as pd

from modules.constants import STATUS_MAP_CLICKUP_TO_EXCEL, STATUS_PROGRESS_MAP
from modules.regex_constants import (
    MULTIPLE_UNDERSCORES_PATTERN,
    NON_ALPHANUMERIC_UNDERSCORE_PATTERN,
)


def parse_excel_date(date_val: Any) -> Optional[datetime]:
    """
    Parses an Excel date value into a Python datetime object.
    Supports datetime objects, Excel serial numbers, and common string date formats.
    """
    if date_val is None or str(date_val).strip() == "" or str(date_val).strip().lower() == "nan":
        return None
    try:
        if isinstance(date_val, datetime):
            return date_val
        if isinstance(date_val, (int, float)):
            return datetime(1899, 12, 30) + pd.Timedelta(days=date_val)

        val_str = str(date_val).strip()
        for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d"):
            try:
                return datetime.strptime(val_str[:10], fmt)
            except ValueError:
                continue
        dt = pd.to_datetime(val_str, errors="coerce")
        if not pd.isna(dt):
            return dt.to_pydatetime()
    except Exception:
        pass
    return None


def check_weekend_date(date_val: Any, label: str = "Fecha") -> Optional[str]:
    """
    Checks if a date falls on Saturday or Sunday.
    Prints a warning message if it is a weekend and returns the day name in Spanish, or None.
    """
    dt = parse_excel_date(date_val) if not isinstance(date_val, datetime) else date_val
    if not dt:
        return None
    day_idx = dt.weekday()  # Monday=0, Saturday=5, Sunday=6
    weekend_day = None
    if day_idx == 5:
        weekend_day = "Sábado"
    elif day_idx == 6:
        weekend_day = "Domingo"

    if weekend_day:
        print(
            f"   ⚠️ ADVERTENCIA: {label} cae en fin de semana ({weekend_day}: {dt.strftime('%Y-%m-%d')})."
        )
    return weekend_day


def excel_date_to_clickup_ms(date_val: Any) -> Optional[int]:
    """
    Converts an Excel date into a POSIX millisecond timestamp at 12:00:00 UTC
    to prevent local timezone shifts across midnight.
    """
    dt = parse_excel_date(date_val)
    if dt is not None:
        dt_utc = datetime(dt.year, dt.month, dt.day, 12, 0, 0, tzinfo=timezone.utc)
        return int(dt_utc.timestamp() * 1000)
    return None


def format_timestamp(timestamp_ms: Optional[Any], date_format: str = "%Y-%m-%d %H:%M") -> str:
    """Converts a millisecond POSIX timestamp into a UTC formatted string."""
    if not timestamp_ms:
        return "N/A"
    try:
        if isinstance(timestamp_ms, (int, float, str)) and str(timestamp_ms).isdigit():
            dt = datetime.fromtimestamp(int(timestamp_ms) / 1000, tz=timezone.utc)
            return dt.strftime(date_format)
        return "N/A"
    except (ValueError, TypeError):
        return "Invalid date"


def format_timestamp_date_only(timestamp_ms: Optional[Any], date_format: str = "%Y-%m-%d") -> str:
    """Converts a millisecond POSIX timestamp into a YYYY-MM-DD UTC string."""
    if not timestamp_ms:
        return ""
    try:
        if isinstance(timestamp_ms, (int, float, str)) and str(timestamp_ms).isdigit():
            dt = datetime.fromtimestamp(int(timestamp_ms) / 1000, tz=timezone.utc)
            return dt.strftime(date_format)
        return ""
    except (ValueError, TypeError):
        return ""


def map_clickup_status_to_excel(status_raw: Optional[str]) -> str:
    """Maps ClickUp status name to uppercase standard Excel status string."""
    if not status_raw:
        return "PENDIENTE"
    normalized = str(status_raw).strip().lower()
    return STATUS_MAP_CLICKUP_TO_EXCEL.get(normalized, str(status_raw).strip().upper())


def calculate_status_progress(
    status_raw: Optional[str],
    current_excel_progress: Any = None,
    is_blocked: bool = False,
    priority_alert: bool = False,
    is_rejected: bool = False,
    rejection_level: str = "dev",
) -> float:
    """
    Calculates percentage advance (% AVANCE) for Excel based on ClickUp task status.
    """
    status_clean = map_clickup_status_to_excel(status_raw)

    if is_blocked or priority_alert or status_clean in ["BLOQUEADO", "STOPPER D&A"]:
        if (
            current_excel_progress is not None
            and str(current_excel_progress).strip() != ""
            and str(current_excel_progress).lower() != "nan"
        ):
            try:
                val = float(current_excel_progress)
                return val / 100.0 if val > 1.0 else val
            except (ValueError, TypeError):
                pass
        return 0.0

    if is_rejected or status_clean == "RECHAZADO":
        return 0.20 if str(rejection_level).lower() == "conceptual" else 0.40

    return STATUS_PROGRESS_MAP.get(status_clean, 0.0)


def sanitize_table_name(name: str) -> str:
    """Sanitizes a string to be a valid BigQuery table name."""
    clean_name = NON_ALPHANUMERIC_UNDERSCORE_PATTERN.sub("_", name)
    clean_name = MULTIPLE_UNDERSCORES_PATTERN.sub("_", clean_name).strip("_")
    if clean_name and clean_name[0].isdigit():
        clean_name = f"list_{clean_name}"
    return clean_name or "clickup_tasks"


def construct_table_name(folder_name: Optional[str], list_name: Optional[str], list_id: str) -> str:
    """Constructs a deterministic BigQuery table name from Folder, List, and List ID."""
    parts = []
    if folder_name and folder_name.strip():
        parts.append(folder_name.strip())
    if list_name and list_name.strip():
        parts.append(list_name.strip())
    parts.append(list_id.strip())
    return sanitize_table_name("_".join(parts))


def prepare_record_for_bigquery(row: Dict[str, Any]) -> Dict[str, Any]:
    """Serializes list/dict fields (such as comments) into JSON strings for BigQuery."""
    processed = row.copy()
    if isinstance(processed.get("comments"), list):
        processed["comments"] = json.dumps(processed["comments"], ensure_ascii=False)
    elif isinstance(processed.get("Comentarios"), list):
        processed["comments"] = json.dumps(processed.pop("Comentarios"), ensure_ascii=False)
    return processed
