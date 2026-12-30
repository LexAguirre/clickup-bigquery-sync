"""
Helpers for Excel column indexing, hour/millisecond conversions, and DataFrame row parsing.
"""

import re
from typing import Any, List, Optional, Tuple

import pandas as pd

from modules.clickup.repository import ClickUpRepository
from modules.regex_constants import NUMERIC_DEPENDENCY_IDS_PATTERN


def col_index_to_letter(col_idx: int) -> str:
    """Converts a 1-based column index to Excel column letter(s) (e.g., 1 -> 'A', 33 -> 'AG')."""
    result = ""
    while col_idx > 0:
        col_idx, remainder = divmod(col_idx - 1, 26)
        result = chr(65 + remainder) + result
    return result


def clickup_ms_to_excel_hours(ms_val: Any) -> Optional[float]:
    """
    Converts ClickUp time_estimate (ms) into Excel HORAS (15m = .25, 30m = .50, 45m = .75).
    """
    if ms_val is None or str(ms_val).strip() == "" or str(ms_val).strip().lower() == "nan":
        return None
    try:
        total_ms = float(ms_val)
        if total_ms <= 0:
            return None
        total_minutes = round(total_ms / (1000 * 60))
        hours = total_minutes // 60
        minutes = total_minutes % 60

        if minutes == 15:
            fraction = 0.25
        elif minutes == 30:
            fraction = 0.50
        elif minutes == 45:
            fraction = 0.75
        else:
            fraction = round(minutes / 60.0, 2)

        return hours + fraction
    except (ValueError, TypeError):
        return None


def excel_hours_to_clickup_ms(hours_val: Any) -> Optional[int]:
    """
    Converts Excel HORAS (.25 = 15m, .50 = 30m, .75 = 45m) into ClickUp milliseconds.
    """
    if hours_val is None or str(hours_val).strip() == "" or str(hours_val).strip().lower() == "nan":
        return None
    try:
        val = float(hours_val)
        if val <= 0:
            return None
        hours = int(val)
        decimal_part = round(val - hours, 4)

        if abs(decimal_part - 0.25) < 0.01:
            minutes = 15
        elif abs(decimal_part - 0.50) < 0.01:
            minutes = 30
        elif abs(decimal_part - 0.75) < 0.01:
            minutes = 45
        else:
            minutes = int(round(decimal_part * 60))

        total_minutes = (hours * 60) + minutes
        return total_minutes * 60 * 1000
    except (ValueError, TypeError):
        return None


def clean_row_str(row: pd.Series, col_name: str) -> str:
    """Safely extracts a trimmed string from a Pandas row cell."""
    if not col_name:
        return ""
    val = row.get(col_name, "")
    return (
        ""
        if pd.isna(val) or str(val).strip().lower() in ["nan", "none", "null"]
        else str(val).strip()
    )


def parse_multiple_assignees(row: pd.Series, clickup_repo: ClickUpRepository) -> List[int]:
    """Extracts comma-separated emails from 'CORREO RESPONSABLE' and resolves ClickUp user IDs."""
    emails_str = clean_row_str(row, "CORREO RESPONSABLE")
    assignee_ids: List[int] = []
    if emails_str:
        email_list = [email.strip() for email in emails_str.split(",") if email.strip()]
        for email in email_list:
            user_id = clickup_repo.get_clickup_userid_by_email(email)
            if user_id:
                assignee_ids.append(user_id)
    return assignee_ids


def parse_tags_list(row: pd.Series) -> List[str]:
    """Extracts unique tag names from 'TAGS' column."""
    tags_str = clean_row_str(row, "TAGS")
    if tags_str:
        return list({tag.strip() for tag in tags_str.split(",") if tag.strip()})
    return []


def parse_priority_val(row: pd.Series) -> Optional[int]:
    """Validates ClickUp task priority mapping (1-4 integer range)."""
    priority_val = row.get("PRIORIDAD", "")
    try:
        priority_int = int(float(priority_val))
        if priority_int in [1, 2, 3, 4]:
            return priority_int
    except (ValueError, TypeError):
        pass
    return None


def normalize_excel_id_str(val: Any) -> str:
    """
    Normalizes an Excel ID cell value into a clean string ('92.0' -> '92'),
    preventing float64 formatting mismatches when columns contain NaNs.
    """
    if val is None or pd.isna(val):
        return ""
    if isinstance(val, bool):
        return ""
    if isinstance(val, int):
        return str(val) if val > 0 else ""
    if isinstance(val, float):
        if val.is_integer() and int(val) > 0:
            return str(int(val))
        return ""
    raw = str(val).strip().lstrip("'")
    if not raw or raw.lower() in {"nan", "none", "null", "-"}:
        return ""
    if re.fullmatch(r"\d+\.0+", raw):
        raw = raw.split(".", 1)[0]
    return raw


def parse_dependency_ids_from_cell(val: Any) -> List[str]:
    """
    Extracts positive integer task IDs from DEPENDENCIAS or TAREA_DEPENDENCIA cells,
    safely handling pandas float64 values like 92.0 without splitting into ['92', '0'].
    """
    if val is None or pd.isna(val) or isinstance(val, bool):
        return []
    if isinstance(val, int):
        return [str(val)] if val > 0 else []
    if isinstance(val, float):
        return [str(int(val))] if val.is_integer() and int(val) > 0 else []

    cleaned = str(val).strip().lstrip("'")
    if not cleaned or cleaned.lower() in {"nan", "none", "null", "-"}:
        return []
    cleaned = re.sub(r"\b(\d+)\.0+\b", r"\1", cleaned)
    result: List[str] = []
    for token in NUMERIC_DEPENDENCY_IDS_PATTERN.findall(cleaned):
        if int(token) > 0 and token not in result:
            result.append(token)
    return result


def extract_sheet_dataframe_and_row_offset(raw_df: pd.DataFrame) -> Tuple[pd.DataFrame, int]:
    """
    Detects the header row (Row 1 -> header_idx=0 -> offset=2, or Row 2 -> header_idx=1 -> offset=3)
    from a headerless worksheet DataFrame and returns `(clean_df, excel_row_offset)` so that
    `excel_row_num = df_idx + excel_row_offset` always matches 1-based Excel Online coordinates.
    """
    if raw_df.empty:
        return pd.DataFrame(), 3

    header_markers = {
        "CLICKUP ID",
        "TITULO ACTIVIDAD",
        "TÍTULO ACTIVIDAD",
        "DESCRIPCIÓN ACTIVIDAD",
        "DESCRIPCION ACTIVIDAD",
        "TAREA_DEPENDENCIA",
    }
    detected_idx = 1 if len(raw_df) > 1 else 0
    scan_limit = min(5, len(raw_df))

    for r_idx in range(scan_limit):
        row_cells = {
            str(x).strip().upper()
            for x in raw_df.iloc[r_idx].tolist()
            if pd.notna(x) and str(x).strip()
        }
        if "ID" in row_cells and (row_cells & header_markers):
            detected_idx = r_idx
            break

    headers = [
        str(col).strip() if pd.notna(col) and str(col).strip() != "" else f"UNNAMED_{i}"
        for i, col in enumerate(raw_df.iloc[detected_idx].tolist())
    ]
    body_df = raw_df.iloc[detected_idx + 1 :].copy()
    body_df.columns = headers
    body_df = body_df.reset_index(drop=True)
    return body_df, detected_idx + 2
