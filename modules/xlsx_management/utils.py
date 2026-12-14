"""
Helpers for Excel column indexing, hour/millisecond conversions, and DataFrame row parsing.
"""

from typing import Any, List, Optional

import pandas as pd

from modules.clickup.repository import ClickUpRepository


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
