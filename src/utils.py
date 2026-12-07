import json
import re
from typing import Optional, Any, List, Dict
from datetime import datetime

STATUS_MAP_INVERSE = {
    "pending": "PENDIENTE",
    "pendiente": "PENDIENTE",
    "in progress": "EN PROCESO",
    "en proceso": "EN PROCESO",
    "en curso": "EN PROCESO",
    "testing": "TESTING",
    "documentando": "DOCUMENTANDO",
    "tickets": "TICKETS",
    "stopper d&a": "STOPPER D&A",
    "bloqueado": "BLOQUEADO",
    "blocked": "BLOQUEADO",
    "en revisión (qa)": "EN REVISIÓN (QA)",
    "en revision (qa)": "EN REVISION (QA)",
    "qa": "EN REVISION (QA)",
    "dev": "DEV",
    "desarrollo": "DEV",
    "ready to publish": "READY TO PUBLISH",
    "rechazado": "RECHAZADO",
    "finalizado": "FINALIZADO",
    "done": "FINALIZADO",
    "completed": "COMPLETADO",
    "completado": "COMPLETADO",
    "complete": "COMPLETADO"
}

def col_index_to_letter(col_idx: int) -> str:
    """
    Converts 1-based column index to Excel column letter(s) (e.g. 1 -> 'A', 26 -> 'Z', 27 -> 'AA', 33 -> 'AG').
    """
    result = ""
    while col_idx > 0:
        col_idx, remainder = divmod(col_idx - 1, 26)
        result = chr(65 + remainder) + result
    return result

def clickup_ms_to_excel_hours(ms_val: Any) -> Optional[float]:
    """
    Converts ClickUp time_estimate in milliseconds to Excel HORAS (where 15m = .25, 30m = .50, 45m = .75).
    Example: 11,700,000 ms -> 3h 15m -> 3.25.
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
        
        # Snap minutes to standard 0.25, 0.50, 0.75 fractions or exact ratio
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

def format_tags(tags_data: List[Dict[str, Any]]) -> str:
    """
    Formats ClickUp task tags list into comma-separated string for Excel TAGS column.
    Example: [{"name": "backend"}, {"name": "api"}] -> "backend, api"
    """
    if not tags_data or not isinstance(tags_data, list):
        return ""
    tag_names = []
    for tag in tags_data:
        if isinstance(tag, dict) and tag.get("name"):
            tag_names.append(str(tag.get("name")).strip())
        elif isinstance(tag, str) and tag.strip():
            tag_names.append(tag.strip())
    return ", ".join(tag_names)

def calculate_status_progress(
    status_raw: Optional[str],
    current_excel_progress: Any = None,
    is_blocked: bool = False,
    priority_alert: bool = False,
    is_rejected: bool = False,
    rejection_level: str = "dev"
) -> float:
    """
    Calculates the suggested percentage advance (% AVANCE) for Excel based on ClickUp task status and special rules.
    
    Status Percentage Table:
    - TICKETS / PENDIENTE: 0.0 (0%)
    - EN PROCESO: 0.10 (10%)
    - DEV: 0.40 (40%)
    - TESTING: 0.60 (60%)
    - DOCUMENTANDO: 0.70 (70%)
    - EN REVISIÓN (QA): 0.80 (80%)
    - READY TO PUBLISH: 0.95 (95%)
    - FINALIZADO / COMPLETADO / DONE: 1.0 (100%)
    
    Backend Exceptions:
    1. BLOQUEADO or STOPPER D&A: Retains previous % progress (current_excel_progress).
    2. RECHAZADO: Drops to 0.40 (DEV) or 0.20 depending on rejection level.
    """
    # 1. Special rule: Bloqueado or Stopper D&A keeps previous progress
    status_clean = map_clickup_status_to_excel(status_raw)
    
    if is_blocked or priority_alert or status_clean in ["BLOQUEADO", "STOPPER D&A"]:
        if current_excel_progress is not None and str(current_excel_progress).strip() != "" and str(current_excel_progress).lower() != "nan":
            try:
                val = float(current_excel_progress)
                # If progress was saved as percentage number (e.g. 40 or 0.40)
                return val / 100.0 if val > 1.0 else val
            except (ValueError, TypeError):
                pass
        # Default fallback if no previous progress exists
        return 0.0

    # 2. Special rule: Rechazado
    if is_rejected or status_clean == "RECHAZADO":
        return 0.20 if str(rejection_level).lower() == "conceptual" else 0.40

    # 3. Standard status progress mapping
    progress_map = {
        "TICKETS": 0.0,
        "PENDIENTE": 0.0,
        "EN PROCESO": 0.10,
        "DEV": 0.40,
        "TESTING": 0.60,
        "DOCUMENTANDO": 0.70,
        "EN REVISIÓN (QA)": 0.80,
        "EN REVISION (QA)": 0.80,
        "READY TO PUBLISH": 0.95,
        "FINALIZADO": 1.0,
        "COMPLETADO": 1.0
    }
    
    return progress_map.get(status_clean, 0.0)

def parse_excel_date(date_val: Any) -> Optional[datetime]:
    """
    Parses an Excel date value into a python datetime object.
    Handles datetime objects, Excel serial floats, and string formats.
    """
    if date_val is None or str(date_val).strip() == "" or str(date_val).strip().lower() == "nan":
        return None
    try:
        if isinstance(date_val, datetime):
            return date_val
        elif isinstance(date_val, (int, float)):
            return datetime(1899, 12, 30) + pd.Timedelta(days=date_val)
        else:
            val_str = str(date_val).strip()
            for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d"):
                try:
                    return datetime.strptime(val_str[:10], fmt)
                except ValueError:
                    continue
            dt = pd.to_datetime(val_str, errors='coerce').to_pydatetime()
            if not pd.isna(dt):
                return dt
    except Exception:
        pass
    return None

def check_weekend_date(date_val: Any, label: str = "Fecha") -> Optional[str]:
    """
    Checks if a date value or datetime falls on a weekend (Saturday or Sunday).
    Prints a warning message if it is a weekend and returns 'Saturday' or 'Sunday' string, or None.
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
        print(f"   ⚠️ ADVERTENCIA: {label} cae en fin de semana ({weekend_day}: {dt.strftime('%Y-%m-%d')}).")
    return weekend_day

def excel_date_to_clickup_ms(date_val: Any) -> Optional[int]:
    """
    Converts Excel date values (datetime, string 'YYYY-MM-DD', 'DD/MM/YYYY', or Excel serial float)
    into POSIX milliseconds timestamp for ClickUp API start_date or due_date.
    Sets time to 04:00:00 UTC (or midnight local).
    """
    dt = parse_excel_date(date_val)
    if dt is not None:
        return int(dt.timestamp() * 1000)
    return None

def excel_hours_to_clickup_ms(hours_val: Any) -> Optional[int]:
    """
    Converts Excel HORAS (where integer = hours, and .25 = 15m, .50 = 30m, .75 = 45m)
    into milliseconds for ClickUp time_estimate API.
    Example: 3.25 -> 3h 15m -> 11,700,000 ms.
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

def format_timestamp(timestamp_ms: Optional[Any], date_format: str = "%Y-%m-%d %H:%M") -> str:
    """
    Converts a millisecond POSIX timestamp into a formatted date string.
    Returns default message if timestamp is None or invalid.
    """
    if not timestamp_ms:
        return "N/A"
    try:
        return datetime.fromtimestamp(int(timestamp_ms) / 1000).strftime(date_format) if isinstance(timestamp_ms, (int, float, str)) and str(timestamp_ms).isdigit() else "N/A"
    except (ValueError, TypeError):
        return "Invalid date"

def format_timestamp_date_only(timestamp_ms: Optional[Any], date_format: str = "%Y-%m-%d") -> str:
    """
    Converts a millisecond POSIX timestamp into a YYYY-MM-DD date string for Excel.
    """
    if not timestamp_ms:
        return ""
    try:
        return datetime.fromtimestamp(int(timestamp_ms) / 1000).strftime(date_format) if isinstance(timestamp_ms, (int, float, str)) and str(timestamp_ms).isdigit() else ""
    except (ValueError, TypeError):
        return ""

def map_clickup_status_to_excel(status_raw: Optional[str]) -> str:
    """
    Maps ClickUp lower-case status name to uppercase standard Excel status string.
    """
    if not status_raw:
        return "PENDIENTE"
    normalized = str(status_raw).strip().lower()
    return STATUS_MAP_INVERSE.get(normalized, str(status_raw).strip().upper())

def format_assignees(assignees_data: List[Dict[str, Any]]) -> Dict[str, str]:
    """
    Formats task assignees into comma-separated strings for names and emails.
    Format: "Name1, Name2" for RESPONSABLE and "email1, email2" for CORREO RESPONSABLE.
    """
    names = []
    emails = []

    for user in assignees_data:
        if isinstance(user, dict):
            username = user.get("username") or user.get("name")
            email = user.get("email")
            if username:
                names.append(username.strip())
            if email:
                emails.append(email.strip())

    return {
        "names": ", ".join(names) if names else "",
        "emails": ", ".join(emails) if emails else ""
    }

def parse_task_comments(comments_data: List[Dict[str, Any]], max_comments: int = 3) -> List[str]:
    """
    Parses a list of raw comment objects into formatted comment strings.
    """
    comments_list = []
    for comment in comments_data[:max_comments]:
        comment_text = comment.get("comment_text", "").strip()
        comment_user = comment.get("user", {}).get("username", "Unknown User")
        comments_list.append(f"💬 {comment_user}: {comment_text}")
    return comments_list

def parse_task_dependencies(dependencies_data: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Parses ClickUp task dependencies into structured lists and strings.
    Extracts depend_on_task_id (tasks blocking this task) and blocking_task_id (tasks blocked by this task).
    """
    depends_on_list = []
    blocking_list = []

    for dep in dependencies_data:
        dep_task_id = dep.get("task_id")
        depends_on_id = dep.get("depends_on")
        type_int = dep.get("type")  # ClickUp type: 1 = waiting on / blocked by, 0 = blocking

        if depends_on_id and depends_on_id != dep_task_id:
            depends_on_list.append(str(depends_on_id))
        elif dep_task_id:
            blocking_list.append(str(dep_task_id))

    return {
        "depends_on_ids": ", ".join(depends_on_list) if depends_on_list else None,
        "blocking_ids": ", ".join(blocking_list) if blocking_list else None,
        "raw_dependencies": json.dumps(dependencies_data, ensure_ascii=False) if dependencies_data else None
    }

def sanitize_table_name(name: str) -> str:
    """
    Sanitizes a string to be a valid BigQuery table name.
    Replaces non-alphanumeric characters with underscores and ensures valid characters.
    """
    clean_name = re.sub(r'[^a-zA-Z0-9_]', '_', name)
    clean_name = re.sub(r'_+', '_', clean_name).strip('_')
    if clean_name and clean_name[0].isdigit():
        clean_name = f"list_{clean_name}"
    return clean_name or "clickup_tasks"

def construct_table_name(folder_name: Optional[str], list_name: Optional[str], list_id: str) -> str:
    """
    Constructs a deterministic table name using Folder Name, List Name, and List ID.
    Example output: 'mxConnect_CRM_mxConnect_1600210000001089'
    """
    parts = []
    if folder_name and folder_name.strip():
        parts.append(folder_name.strip())
    if list_name and list_name.strip():
        parts.append(list_name.strip())
    parts.append(list_id.strip())
    
    raw_name = "_".join(parts)
    return sanitize_table_name(raw_name)

def prepare_record_for_bigquery(row: Dict[str, Any]) -> Dict[str, Any]:
    """
    Prepares a single activity dictionary for BigQuery insertion.
    Converts list/dict fields into JSON strings if needed.
    """
    processed = row.copy()
    if isinstance(processed.get("comments"), list):
        processed["comments"] = json.dumps(processed["comments"], ensure_ascii=False)
    elif isinstance(processed.get("Comentarios"), list):
        processed["comments"] = json.dumps(processed.pop("Comentarios"), ensure_ascii=False)
    return processed
