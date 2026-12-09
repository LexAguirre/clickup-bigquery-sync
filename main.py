import argparse
import os
import re
import time
from typing import Any, Dict, List, Optional

import pandas as pd

from src.bigquery_client import BigQuerySyncManager
from src.clickup_client import ClickUpAPI
from src.config import (
    CLICKUP_LIST_IDS,
    MS_DRIVE_ITEM_ID,
    MS_USER_EMAIL,
    load_list_mappings,
)
from src.gcs_client import GoogleStorage
from src.gemini_datastore_client import GeminiDatastoreManager
from src.gemini_story_generator import GeminiStoryGenerator
from src.ms_graph_client import MSGraphClient
from src.utils import (
    calculate_status_progress,
    check_weekend_date,
    clickup_ms_to_excel_hours,
    col_index_to_letter,
    excel_date_to_clickup_ms,
    excel_hours_to_clickup_ms,
    format_assignees,
    format_tags,
    format_timestamp_date_only,
    map_clickup_status_to_excel,
    parse_excel_date,
)

STATUS_MAP = {
    "PENDIENTE": "pendiente",
    "PENDING": "pendiente",
    "EN PROCESO": "en proceso",
    "IN PROGRESS": "en proceso",
    "TESTING": "testing",
    "DOCUMENTANDO": "documentando",
    "TICKETS": "tickets",
    "STOPPER D&A": "stopper d&a",
    "BLOQUEADO": "bloqueado",
    "BLOCKED": "bloqueado",
    "EN REVISIÓN (QA)": "en revisión (qa)",
    "EN REVISION (QA)": "en revisión (qa)",
    "QA": "en revisión (qa)",
    "DEV": "dev",
    "DESARROLLO": "dev",
    "READY TO PUBLISH": "ready to publish",
    "RECHAZADO": "rechazado",
    "FINALIZADO": "finalizado",
    "DONE": "finalizado",
    "COMPLETADO": "finalizado"
}


def get_config_mappings(config_file: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """
    Returns a dictionary mapping list_id -> config dict from JSON/TXT file.
    """
    mappings = load_list_mappings(config_file, active_only=False)
    result = {}
    for item in mappings:
        lid = str(item.get("list_id", "")).strip()
        if lid:
            result[lid] = item
    return result


def parse_list_ids_arg(arg_value: Optional[str], config_file: Optional[str] = None) -> List[str]:
    """
    Parses list IDs from command line argument (comma-separated or single),
    or reads active ones (or all) from the JSON configuration file, or falls back to environment CLICKUP_LIST_IDS.
    """
    if arg_value:
        return [lid.strip() for lid in arg_value.split(",") if lid.strip()]
    
    # First try loading active mappings
    active_mappings = load_list_mappings(config_file, active_only=True)
    if active_mappings:
        return [str(m.get("list_id", "")).strip() for m in active_mappings if m.get("list_id")]

    # If no active mappings exist, fall back to all mappings
    all_mappings = load_list_mappings(config_file, active_only=False)
    if all_mappings:
        return [str(m.get("list_id", "")).strip() for m in all_mappings if m.get("list_id")]

    return CLICKUP_LIST_IDS


def clean_row_str(row: pd.Series, col_name: str) -> str:
    """Helper to safely extract string from Pandas cell."""
    val = row.get(col_name, "")
    return "" if pd.isna(val) or str(val).strip().lower() in ["nan", "none", "null"] else str(val).strip()


def parse_multiple_assignees(row: pd.Series, clickup_api: ClickUpAPI) -> List[int]:
    """Extracts emails from cell, searches ClickUp user IDs, and returns list of IDs."""
    emails_str = clean_row_str(row, "CORREO RESPONSABLE")
    assignee_ids = []
    if emails_str:
        email_list = [email.strip() for email in emails_str.split(',') if email.strip()]
        for email in email_list:
            user_id = clickup_api.get_clickup_userid_by_email(email)
            if user_id:
                assignee_ids.append(user_id)
    return assignee_ids


def parse_tags_list(row: pd.Series) -> List[str]:
    """Extracts, splits, and cleans tags into a list of unique tag names."""
    tags_str = clean_row_str(row, "TAGS")
    if tags_str:
        return list({tag.strip() for tag in tags_str.split(',') if tag.strip()})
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


def run_create_list(
    name: str,
    folder_id: Optional[str] = None,
    space_id: Optional[str] = None,
    content: Optional[str] = None,
    save_to_config: bool = False,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    excel_file_name: Optional[str] = None,
    sheet_name: str = "Tareas",
    config_file: Optional[str] = None
):
    """
    Creates a new List in ClickUp within a specified Folder (folder_id) or Space (space_id).
    Optionally appends the new list entry to list_config.json.
    """
    print(f"\n--- Mode: Create New ClickUp List ('{name}') ---")
    clickup_client = ClickUpAPI()

    if not folder_id and not space_id:
        print("❌ Error: You must specify either --folder-id or --space-id to define the location of the list.")
        return None

    location_desc = f"Folder ID '{folder_id}'" if folder_id else f"Space ID '{space_id}'"
    print(f"📌 Location: {location_desc}")
    print(f"📝 List Name: '{name}'")

    res = clickup_client.create_list(
        name=name,
        folder_id=folder_id,
        space_id=space_id,
        content=content
    )

    if res and "id" in res:
        new_list_id = res.get("id")
        list_name = res.get("name", name)
        print(f"\n✅ Successfully created ClickUp List!")
        print(f"   • List Name: {list_name}")
        print(f"   • List ID:   {new_list_id}")

        if save_to_config:
            target_cfg_path = config_file or "list_config.json"
            print(f"\n💾 Saving new list configuration to '{target_cfg_path}'...")
            
            # Read existing items
            raw_items = load_list_mappings(target_cfg_path, active_only=False)
            
            new_entry = {
                "list_id": str(new_list_id),
                "list_name": list_name,
                "drive_item_id": drive_item_id or "",
                "user_email": user_email or "",
                "excel_file_name": excel_file_name or "",
                "sheet_name": sheet_name,
                "is_active": True
            }

            # Check if list_id already exists in JSON
            existing_idx = next((i for i, item in enumerate(raw_items) if str(item.get("list_id")) == str(new_list_id)), None)
            if existing_idx is not None:
                raw_items[existing_idx] = new_entry
            else:
                raw_items.append(new_entry)

            try:
                # Determine absolute path for config file
                import json
                resolved_cfg_path = target_cfg_path
                if not os.path.isabs(resolved_cfg_path) and not os.path.exists(resolved_cfg_path):
                    project_root = os.path.dirname(os.path.abspath(__file__))
                    alt_p = os.path.join(project_root, resolved_cfg_path)
                    if os.path.exists(os.path.dirname(alt_p)):
                        resolved_cfg_path = alt_p

                with open(resolved_cfg_path, "w", encoding="utf-8") as f:
                    json.dump(raw_items, f, indent=2, ensure_ascii=False)
                print(f"✅ Configuration updated in '{resolved_cfg_path}'.")
            except Exception as e:
                print(f"⚠️ Could not save entry to config file: {e}")

        return res
    else:
        print(f"❌ Failed to create ClickUp list '{name}'.")
        return None


def run_diagnose():
    """Runs the hierarchical access diagnostic for ClickUp Workspace."""
    print("\n--- Mode: Workspace Diagnostic ---")
    client = ClickUpAPI()
    client.explore_and_diagnose_access()


def run_search_excel(file_name: str, user_email: Optional[str] = None):
    """
    Searches OneDrive for matching .xlsx files and prints their name, drive_item_id, and web URL.
    """
    print(f"\n🔍 Searching OneDrive for Excel files matching: '{file_name}'...")
    try:
        ms_client = MSGraphClient(user_email=user_email)
        results = ms_client.search_excel_by_name(file_name, user_email=user_email)
    except Exception as e:
        print(f"❌ Error searching OneDrive via MS Graph: {e}")
        return

    if not results:
        print(f"⚠️ No .xlsx files matching '{file_name}' were found in OneDrive.")
    else:
        print(f"\n✅ Found {len(results)} matching Excel file(s):\n")
        print(f"{'No.':<4} | {'Name':<45} | {'DRIVE_ITEM_ID':<36}")
        print("-" * 90)
        for idx, item in enumerate(results, start=1):
            print(f"{idx:<4} | {item['name']:<45} | {item['id']:<36}")
            print(f"     Path: {item['webUrl']}\n")


def run_fetch_activities(list_ids: List[str], sync_bq: bool = False, inter_list_delay: float = 1.5):
    """
    Extracts activities from multiple ClickUp List_IDs and optionally syncs them with BigQuery.
    Applies time.sleep between lists to prevent rate limit errors.
    """
    print(f"\n--- Mode: Activity Extraction ({len(list_ids)} List(s)) ---")
    clickup_client = ClickUpAPI()
    bq_manager = BigQuerySyncManager() if sync_bq else None
    
    results = {}

    for idx, list_id in enumerate(list_ids, start=1):
        print(f"\n----------------------------------------------------------------------")
        print(f"📌 [{idx}/{len(list_ids)}] Processing List ID: {list_id}")
        print(f"----------------------------------------------------------------------")
        
        raw_tasks = clickup_client.get_tasks_in_list(list_id)
        if not raw_tasks:
            print(f"⚠️ No tasks found or failed to fetch tasks for list {list_id}.")
            continue

        structured_data = clickup_client.display_and_parse_activities(raw_tasks, max_comments=3, comment_delay=0.1)
        results[list_id] = structured_data

        if sync_bq and bq_manager and structured_data:
            table_name = clickup_client.get_table_name_for_list(list_id)
            print(f"\n🚀 Syncing list {list_id} with BigQuery Table '{table_name}'...")
            bq_manager.sync_activities(structured_data, table_name=table_name)

        if idx < len(list_ids) and inter_list_delay > 0:
            print(f"⏱️ Sleeping for {inter_list_delay:.1f} seconds to respect API rate limits...")
            time.sleep(inter_list_delay)

    print(f"\n✅ Processing completed for all {len(list_ids)} list(s).")
    return results


def sync_clickup_to_excel(
    list_id: str,
    raw_tasks: List[Dict[str, Any]],
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = "Tareas"
):
    """
    Reads ClickUp tasks for list_id and updates corresponding Excel Online rows matched by CLICKUP ID.
    Updates Status, Assignees, Duration (Hours), Tags, and % Avance (excludes dates).
    """
    if not raw_tasks:
        print(f"⚠️ No tasks found to update Excel for list {list_id}.")
        return

    print(f"\n--- Syncing ClickUp Tasks -> Excel Online (List ID: {list_id}) ---")
    try:
        # Fallback to list_config.json if drive_item_id or user_email are not provided
        if not drive_item_id or not user_email:
            config_data = load_list_mappings()
            if config_data:
                # Use active config or first config
                active_cfg = next((c for c in config_data if c.get("is_active")), config_data[0])
                drive_item_id = drive_item_id or active_cfg.get("drive_item_id")
                user_email = user_email or active_cfg.get("user_email")
                sheet_name = sheet_name or active_cfg.get("sheet_name", "Tareas")

        ms_client = MSGraphClient(user_email=user_email, drive_item_id=drive_item_id)
    except Exception as e:
        print(f"❌ Failed to initialize MS Graph client: {e}")
        return

    excel_df = ms_client.download_excel_dataframe(sheet_name=sheet_name)
    if excel_df.empty:
        print(f"⚠️ Excel worksheet '{sheet_name}' is empty or could not be loaded.")
        return

    col_names = list(excel_df.columns)
    
    clickup_id_col = None
    for col in col_names:
        if str(col).strip().upper() == "CLICKUP ID":
            clickup_id_col = col
            break

    if not clickup_id_col:
        print(f"❌ Excel worksheet does not contain a 'CLICKUP ID' column.")
        return

    excel_map = {}
    for idx, row in excel_df.iterrows():
        cid = str(row.get(clickup_id_col, "")).strip()
        if cid and cid.lower() != "nan":
            excel_map[cid] = idx + 2

    print(f"📋 Found {len(excel_map)} task link(s) in Excel sheet '{sheet_name}'.")

    updated_count = 0
    for task in raw_tasks:
        tid = task.get("id")
        if not tid or tid not in excel_map:
            continue

        excel_row_index = excel_map[tid]
        
        status_obj = task.get("status", {})
        status_name = status_obj.get("status", "") if isinstance(status_obj, dict) else str(status_obj)
        excel_status = map_clickup_status_to_excel(status_name)
        progress_val = calculate_status_progress(status_name)

        time_estimate_ms = task.get("time_estimate")
        assignees_list = task.get("assignees", [])
        tags_list = task.get("tags", [])

        horas_estimadas = clickup_ms_to_excel_hours(time_estimate_ms)
        
        assignees_names_str, assignees_emails_str = format_assignees(assignees_list)
        tags_str = format_tags(tags_list)

        ms_client.update_excel_cell(excel_row_index, 6, excel_status, sheet_name=sheet_name)
        
        if progress_val is not None:
            ms_client.update_excel_cell(excel_row_index, 7, progress_val, sheet_name=sheet_name)

        if horas_estimadas is not None:
            ms_client.update_excel_cell(excel_row_index, 20, horas_estimadas, sheet_name=sheet_name)

        if assignees_names_str:
            ms_client.update_excel_cell(excel_row_index, 24, assignees_names_str, sheet_name=sheet_name)
        if assignees_emails_str:
            ms_client.update_excel_cell(excel_row_index, 25, assignees_emails_str, sheet_name=sheet_name)

        if tags_str:
            ms_client.update_excel_cell(excel_row_index, 31, tags_str, sheet_name=sheet_name)

        updated_count += 1
        print(f"   ✅ Updated Excel row {excel_row_index} for Task '{task.get('name')}' ({tid}) [Status: '{excel_status}', Progress: {progress_val}%, Assignee: '{assignees_names_str}', Tags: '{tags_str}']")

    print(f"✨ Successfully updated {updated_count} task(s) in Excel Online.")


def run_sync_excel_to_clickup(
    list_ids: List[str],
    update_duration: bool = True,
    update_dates: bool = False,
    inter_list_delay: float = 1.5,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = "Tareas",
    config_file: Optional[str] = None
):
    """
    Reads Excel data from OneDrive and updates ClickUp tasks with:
    1. Duración estimada (time_estimate) using HORAS column.
    2. Start date and Due date using INICIO ACT and FIN ACT columns.
    """
    print(f"\n--- Mode: Syncing Excel -> ClickUp Tickets ({len(list_ids)} List(s)) ---")
    clickup_client = ClickUpAPI()
    cfg_map = get_config_mappings(config_file)

    for idx, list_id in enumerate(list_ids, start=1):
        print(f"\n======================================================================")
        print(f"📌 [{idx}/{len(list_ids)}] Processing List ID: {list_id}")
        print(f"======================================================================")

        list_cfg = cfg_map.get(list_id, {})
        target_drive_id = list_cfg.get("drive_item_id") or drive_item_id
        target_email = list_cfg.get("user_email") or user_email
        target_sheet = list_cfg.get("sheet_name") or sheet_name

        try:
            ms_client = MSGraphClient(user_email=target_email, drive_item_id=target_drive_id)
            excel_df = ms_client.download_excel_dataframe(sheet_name=target_sheet)
        except Exception as e:
            print(f"❌ Failed to load Excel Online for list {list_id}: {e}")
            continue

        if excel_df.empty:
            print(f"⚠️ Excel sheet '{target_sheet}' is empty for list {list_id}.")
            continue

        clickup_id_col = None
        horas_col = None
        inicio_act_col = None
        fin_act_col = None

        for col in excel_df.columns:
            clean_c = str(col).strip().upper()
            if clean_c == "CLICKUP ID":
                clickup_id_col = col
            elif clean_c == "HORAS":
                horas_col = col
            elif clean_c == "INICIO ACT":
                inicio_act_col = col
            elif clean_c == "FIN ACT":
                fin_act_col = col

        if not clickup_id_col:
            print(f"❌ 'CLICKUP ID' column not found in Excel sheet '{target_sheet}'. Skipping list.")
            continue

        success_count = 0
        failed_count = 0

        for excel_idx, row in excel_df.iterrows():
            cid = str(row.get(clickup_id_col, "")).strip()
            if not cid or cid.lower() == "nan":
                continue

            excel_row_num = excel_idx + 2

            if update_duration and horas_col:
                horas_val = row.get(horas_col)
                if pd.notna(horas_val) and str(horas_val).strip() != "":
                    try:
                        time_ms = excel_hours_to_clickup_ms(horas_val)
                        if time_ms is not None:
                            horas_float = float(horas_val)
                            print(f"   ⏱️ Updating ClickUp Task ID '{cid}': Duración estimada = {horas_float} hrs ({time_ms} ms)...")
                            res = clickup_client.update_task_time_estimate(cid, time_ms)
                            if res:
                                print(f"   ✅ Successfully updated duration for task '{cid}'.")
                                success_count += 1
                            else:
                                print(f"   ❌ Failed to update duration for task '{cid}'.")
                                failed_count += 1
                    except Exception as e:
                        print(f"   ❌ Error updating duration for task '{cid}': {e}")
                        failed_count += 1

            if update_dates:
                start_val = row.get(inicio_act_col) if inicio_act_col else None
                due_val = row.get(fin_act_col) if fin_act_col else None

                start_ms = excel_date_to_clickup_ms(start_val)
                due_ms = excel_date_to_clickup_ms(due_val)

                if start_val is not None:
                    check_weekend_date(start_val, f"Fila {excel_row_num} (INICIO ACT - {start_val})")
                if due_val is not None:
                    check_weekend_date(due_val, f"Fila {excel_row_num} (FIN ACT - {due_val})")

                if start_ms is not None or due_ms is not None:
                    print(f"   📅 Updating ClickUp Task ID '{cid}': Start Date MS = {start_ms}, Due Date MS = {due_ms}...")
                    res = clickup_client.update_task_dates(cid, start_date_ms=start_ms, due_date_ms=due_ms)
                    if res:
                        print(f"   ✅ Successfully updated dates for task '{cid}'.")
                        success_count += 1
                    else:
                        print(f"   ❌ Failed to update dates for task '{cid}'.")
                        failed_count += 1

        print(f"\n✨ List {list_id} sync finished. Successful updates: {success_count}, Failures: {failed_count}.")

        if idx < len(list_ids) and inter_list_delay > 0:
            print(f"⏱️ Sleeping for {inter_list_delay:.1f} seconds before next list...")
            time.sleep(inter_list_delay)


def run_sync_dataframe_to_bigquery(
    list_ids: List[str],
    inter_list_delay: float = 1.5,
    update_excel: bool = False,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = "Tareas",
    config_file: Optional[str] = None
):
    """
    Extracts ClickUp activities, generates Pandas DataFrames, and loads them into BigQuery.
    Optionally updates status, start_date, due_date, assignees, duration, tags, and % avance in Excel Online.
    """
    print(f"\n--- Mode: DataFrame -> BigQuery Sync ({len(list_ids)} List(s)) ---")
    clickup_client = ClickUpAPI()
    bq_manager = BigQuerySyncManager()
    cfg_map = get_config_mappings(config_file)

    for idx, list_id in enumerate(list_ids, start=1):
        print(f"\n----------------------------------------------------------------------")
        print(f"📌 [{idx}/{len(list_ids)}] Processing List ID: {list_id}")
        print(f"----------------------------------------------------------------------")

        raw_tasks = clickup_client.get_tasks_in_list(list_id)
        if not raw_tasks:
            print(f"⚠️ No tasks found for list {list_id}.")
            continue

        structured_data = clickup_client.display_and_parse_activities(raw_tasks, max_comments=3, comment_delay=0.1)

        if structured_data:
            table_name = clickup_client.get_table_name_for_list(list_id)
            df = bq_manager.create_dataframe(structured_data)
            print(f"📊 DataFrame generated with {len(df)} rows and {len(df.columns)} columns.")
            
            bq_manager.sync_activities(structured_data, table_name=table_name)

            if update_excel:
                list_cfg = cfg_map.get(list_id, {})
                target_drive_id = list_cfg.get("drive_item_id") or drive_item_id
                target_email = list_cfg.get("user_email") or user_email
                target_sheet = list_cfg.get("sheet_name") or sheet_name

                if target_drive_id:
                    sync_clickup_to_excel(
                        list_id=list_id,
                        raw_tasks=raw_tasks,
                        drive_item_id=target_drive_id,
                        user_email=target_email,
                        sheet_name=target_sheet
                    )
                else:
                    print(f"⚠️ --update-excel requested but no drive_item_id configured for list {list_id}.")

        if idx < len(list_ids) and inter_list_delay > 0:
            print(f"⏱️ Sleeping for {inter_list_delay:.1f} seconds to respect API rate limits...")
            time.sleep(inter_list_delay)

    print(f"\n✅ All DataFrames processed and synced successfully.")


def run_sync_datastore(
    list_ids: List[str],
    inter_list_delay: float = 1.5,
    sync_bq: bool = True,
    update_excel: bool = False,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    config_file: Optional[str] = None
):
    """
    Extracts ClickUp activities to BigQuery, and triggers Vertex AI Search / Gemini Enterprise Datastore Sync.
    Optionally updates status and dates in Excel Online.
    """
    print(f"\n--- Mode: Gemini Enterprise Structured Datastore Sync ({len(list_ids)} List(s)) ---")
    clickup_client = ClickUpAPI()
    ds_manager = GeminiDatastoreManager()
    cfg_map = get_config_mappings(config_file)

    if sync_bq:
        print("🚀 Step 1: Extracting ClickUp tasks and syncing to BigQuery...")
        run_sync_dataframe_to_bigquery(
            list_ids=list_ids,
            inter_list_delay=inter_list_delay,
            update_excel=update_excel,
            drive_item_id=drive_item_id,
            user_email=user_email,
            config_file=config_file
        )
    else:
        print("⏩ Step 1: Skipping BigQuery sync as requested (--skip-bq).")

    print("\n🚀 Step 2: Syncing BigQuery tables to Vertex AI / Gemini Enterprise Data Stores...")
    for idx, list_id in enumerate(list_ids, start=1):
        print(f"\n----------------------------------------------------------------------")
        print(f"📌 [{idx}/{len(list_ids)}] Connecting List ID '{list_id}' to Datastore")
        print(f"----------------------------------------------------------------------")

        table_name = clickup_client.get_table_name_for_list(list_id)
        
        try:
            target_ds_id = ds_manager.ensure_datastore_exists(base_datastore_id=table_name, display_name=f"ClickUp List {table_name}")
            ds_manager.sync_bigquery_table_to_datastore(table_name=table_name, datastore_id=target_ds_id)
        except Exception as e:
            print(f"❌ Error syncing list {list_id} (table: {table_name}) with Gemini Datastore: {e}")

        if idx < len(list_ids) and inter_list_delay > 0:
            print(f"⏱️ Sleeping for {inter_list_delay:.1f} seconds between datastore sync operations...")
            time.sleep(inter_list_delay)

    print(f"\n✅ All {len(list_ids)} list(s) successfully connected to Gemini Enterprise Structured Data Stores.")


def run_update_tasks_from_excel(
    execution_limit: int = 5,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = "Tareas",
    instruction_path: Optional[str] = None,
    model_name: Optional[str] = None,
    config_file: Optional[str] = None
):
    """
    Reads tasks from Excel Online filtered by 'NEEDS UPDATE' == TRUE, fetches current description from ClickUp,
    gathers 'UPDATE PROMPT' and media columns, sends to Gemini AI, and updates ClickUp task description.
    """
    print("\n🚀 Starting update process: Excel ('NEEDS UPDATE') ➡️ ClickUp...")
    
    update_inst_path = instruction_path or os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "instructions",
        "update_task_instruction.txt"
    )
    
    # Fallback to list_config.json if drive_item_id or user_email are not provided
    if not drive_item_id or not user_email:
        config_data = load_list_mappings(config_file, active_only=False)
        if config_data:
            # Use active config or first config
            active_cfg = next((c for c in config_data if c.get("is_active")), config_data[0])
            drive_item_id = drive_item_id or active_cfg.get("drive_item_id")
            user_email = user_email or active_cfg.get("user_email")
            sheet_name = sheet_name or active_cfg.get("sheet_name", "Tareas")

    ms_client = MSGraphClient(user_email=user_email, drive_item_id=drive_item_id)
    clickup_api = ClickUpAPI()
    story_gen = GeminiStoryGenerator(instruction_path=update_inst_path, model=model_name)
    story_gen.start_chat()

    df_raw = ms_client.download_excel_dataframe(sheet_name=sheet_name)
    if df_raw.empty:
        print(f"⚠️ Excel sheet '{sheet_name}' is empty.")
        return

    # Look for 'NEEDS UPDATE' column (case-insensitive)
    needs_update_col = None
    update_prompt_col = None
    clickup_id_col = None

    for col in df_raw.columns:
        c_upper = str(col).strip().upper()
        if c_upper == "NEEDS UPDATE":
            needs_update_col = col
        elif c_upper == "UPDATE PROMPT":
            update_prompt_col = col
        elif c_upper == "CLICKUP ID":
            clickup_id_col = col

    if not needs_update_col or not clickup_id_col:
        print("❌ Required columns 'NEEDS UPDATE' or 'CLICKUP ID' not found in Excel sheet.")
        return

    processed_count = 0
    updated_count = 0

    for index, row in df_raw.iterrows():
        excel_row_num = index + 3
        needs_update_val = row.get(needs_update_col)
        clickup_id = str(row.get(clickup_id_col, "")).strip()

        # Check if row needs update (Boolean True, 'TRUE', 'SI', 1)
        is_needs_update = False
        if pd.notna(needs_update_val):
            val_str = str(needs_update_val).strip().upper()
            if val_str in ["TRUE", "VERDADERO", "SI", "YES", "1"]:
                is_needs_update = True
            elif isinstance(needs_update_val, bool) and needs_update_val:
                is_needs_update = True

        if not is_needs_update or not clickup_id or clickup_id.lower() == "nan":
            continue

        processed_count += 1
        print(f"\n📌 [{processed_count}] Processing update for Excel Row {excel_row_num} (ClickUp ID: {clickup_id})...")

        # 1. Fetch task details from ClickUp
        task_details = clickup_api.get_task_details(clickup_id)
        if not task_details:
            print(f"❌ Could not fetch ClickUp task details for ID '{clickup_id}'.")
            continue

        current_description = task_details.get("text_content") or task_details.get("description") or ""
        update_prompt = clean_row_str(row, update_prompt_col) if update_prompt_col else ""

        # 2. Build AI context
        ai_content = []
        prompt_text = (
            f"Here is the CURRENT task description in ClickUp:\n"
            f"```markdown\n{current_description}\n```\n\n"
            f"Here are the NEW UPDATE INSTRUCTIONS / PROMPT:\n"
            f"{update_prompt}\n\n"
            f"Please update and rewrite the task description according to the new requirements while preserving the required Markdown structure."
        )
        ai_content.append(prompt_text)

        # 3. Attach media parts
        for media_col in ["LINK IMAGENES", "LINK TRANSCRIPCION", "LINK CODIGO"]:
            links = row.get(media_col, "")
            parts = story_gen.prepare_multimedia_parts(links)
            ai_content.extend(parts)

        # 4. Generate updated description with Gemini
        print(f"🤖 Generating updated description with Gemini AI...")
        ai_response = story_gen.send_chat_message(ai_content)
        new_description = getattr(ai_response, "text", str(ai_response))

        # 5. Update ClickUp Task Description
        print(f"📤 Updating ClickUp task '{clickup_id}' description...")
        success = clickup_api.update_task_description(clickup_id, new_description)

        if success:
            updated_count += 1
            print(f"✅ ClickUp Task ID '{clickup_id}' description successfully updated.")
            
            # Uncheck 'NEEDS UPDATE' cell in Excel Online (Write False)
            needs_update_col_idx = list(df_raw.columns).index(needs_update_col) + 1
            col_letter = col_index_to_letter(needs_update_col_idx)
            cell_ok = ms_client.update_excel_cell(excel_row_num, col_letter, False, sheet_name=sheet_name)
            if cell_ok:
                print(f"  └ 🟩 Excel Row {excel_row_num} '{needs_update_col}' (Col {col_letter}) status updated: TRUE ➡️ FALSE")
            else:
                print(f"  └ ⚠️ Could not update Excel Row {excel_row_num} '{needs_update_col}' (Col {col_letter}) cell.")
        else:
            print(f"❌ Failed to update description for ClickUp Task ID '{clickup_id}'.")

        if processed_count >= execution_limit:
            print(f"\n🛑 Reached execution limit of {execution_limit} update tasks.")
            break
        time.sleep(1.5)

    if processed_count > 0:
        story_gen.print_metrics_summary()
        story_gen.log_metrics_to_bigquery(process_name="update-tasks-from-excel")
        print(f"✨ Successfully updated {updated_count}/{processed_count} tasks in ClickUp.")
    else:
        print("\nNo rows with 'NEEDS UPDATE' = TRUE and valid 'CLICKUP ID' were found.")


def run_create_tasks_from_excel(
    list_id: Optional[str] = None,
    execution_limit: int = 30,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = "Tareas",
    instruction_path: Optional[str] = None,
    model_name: Optional[str] = None,
    config_file: Optional[str] = None,
    no_ai: bool = False
):
    """
    Reads tasks from Excel Online, uses Gemini AI to generate structured task descriptions,
    creates ClickUp tasks, writes ClickUp Task IDs back to Excel, and links dependencies.
    Supports iterating over all active lists defined in list_config.json if list_id is not specified.
    """
    config_data = load_list_mappings(config_file, active_only=True)
    
    if list_id:
        # Target single list
        target = next((c for c in config_data if str(c.get("list_id")) == str(list_id)), None)
        if target:
            targets = [target]
        else:
            targets = [{
                "list_id": list_id,
                "drive_item_id": drive_item_id,
                "user_email": user_email,
                "sheet_name": sheet_name
            }]
    elif config_data:
        targets = config_data
    else:
        print("❌ Error: No List ID provided and no active list mappings found in list_config.json.")
        return

    print(f"\n--- Mode: Creating Tasks Excel ➡️ ClickUp ({len(targets)} List(s)) ---")

    clickup_api = ClickUpAPI()
    story_gen = None if no_ai else GeminiStoryGenerator(instruction_path=instruction_path, model=model_name)
    if story_gen:
        story_gen.start_chat()

    total_created_across_lists = 0

    for idx, target in enumerate(targets, start=1):
        target_list_id = target.get("list_id")
        target_drive_id = target.get("drive_item_id") or drive_item_id
        target_email = target.get("user_email") or user_email
        target_sheet = target.get("sheet_name") or sheet_name

        print(f"\n======================================================================")
        print(f"📌 [{idx}/{len(targets)}] Processing List ID: {target_list_id}")
        print(f"======================================================================")

        ms_client = MSGraphClient(user_email=target_email, drive_item_id=target_drive_id)

        try:
            df_raw = ms_client.download_excel_dataframe(sheet_name=target_sheet)
        except Exception as e:
            print(f"❌ Failed to download Excel dataframe for list {target_list_id}: {e}")
            continue

        if df_raw.empty:
            print(f"⚠️ Excel sheet '{target_sheet}' is empty.")
            continue

        clickup_col_idx = None
        for col_i, col in enumerate(df_raw.columns, start=1):
            if str(col).strip().upper() == "CLICKUP ID":
                clickup_col_idx = col_i
                break

        if clickup_col_idx:
            clickup_col_letter = col_index_to_letter(clickup_col_idx)
        else:
            df_raw["CLICKUP ID"] = ""
            clickup_col_letter = "AF"

        df_raw["CLICKUP ID"] = df_raw["CLICKUP ID"].fillna("")

        id_map_excel_to_clickup = {}
        for _, row in df_raw.iterrows():
            excel_id = str(row.get("ID", "")).strip()
            c_id = str(row.get("CLICKUP ID", "")).strip()
            if excel_id and c_id and c_id.lower() != "nan":
                id_map_excel_to_clickup[excel_id] = c_id

        print(f"📋 Linked tasks discovered from previous executions: {len(id_map_excel_to_clickup)}")

        processed_count = 0
        deferred_dependencies = []

        for index, row in df_raw.iterrows():
            current_excel_id = str(row.get("ID", "")).strip()
            existing_clickup_id = str(row.get("CLICKUP ID", "")).strip()

            if existing_clickup_id != "":
                continue

            processed_count += 1
            total_created_across_lists += 1

            comments_val = row.get("COMENTARIOS", "")
            area_str = clean_row_str(row, "ÁREA")
            activity_str = clean_row_str(row, "DESCRIPCIÓN ACTIVIDAD")
            phase_str = clean_row_str(row, "FASE")
            tags_str = clean_row_str(row, "TAGS")

            if no_ai:
                task_description = f"{activity_str}\n\n*Nota: Creado sin IA para pruebas*"
            else:
                ai_content = []
                additional_details = (
                    f", Additional details: {str(comments_val).strip()}"
                    if pd.notna(comments_val) and str(comments_val).strip().lower() not in ["nan", ""]
                    else ""
                )

                phase_context = f", Project Phase: {phase_str}" if phase_str else ""
                tags_context = f", Associated Tags: {tags_str}" if tags_str else ""

                prompt = (
                    f"I now need a ticket for {area_str} {phase_context} "
                    f"where the following task is performed: {activity_str}{additional_details}{tags_context}. "
                    f"The response you deliver must be unique since this is not a conversation; "
                    f"it must not contain an introduction or conclusion to the message."
                )
                ai_content.append(prompt)

                for media_column in ["LINK IMAGENES", "LINK TRANSCRIPCION", "LINK CODIGO"]:
                    links = row.get(media_column, "")
                    parts = story_gen.prepare_multimedia_parts(links)
                    ai_content.extend(parts)

                print(f"\n🤖 Generating description with Gemini AI for row {index + 3}...")
                ai_response = story_gen.send_chat_message(ai_content)
                task_description = getattr(ai_response, "text", str(ai_response))

            assignee_ids = parse_multiple_assignees(row, clickup_api)
            final_tags = parse_tags_list(row)
            priority_clickup = parse_priority_val(row)

            excel_status = str(row.get("ESTATUS", "")).strip().upper()
            clickup_status = STATUS_MAP.get(excel_status, "pendiente")

            title_id_str = clean_row_str(row, "CLICKUP TITLE ID")
            task_name = f"{title_id_str} - {activity_str}" if title_id_str else activity_str

            payload = {
                "name": task_name,
                "markdown_description": task_description,
                "status": clickup_status,
            }
            if assignee_ids:
                payload["assignees"] = assignee_ids
            if final_tags:
                payload["tags"] = final_tags
            if priority_clickup:
                payload["priority"] = priority_clickup

            start_ms = excel_date_to_clickup_ms(row.get("INICIO ACT"))
            due_ms = excel_date_to_clickup_ms(row.get("FIN ACT"))
            if start_ms: payload["start_date"] = start_ms
            if due_ms: payload["due_date"] = due_ms

            print(f"📤 Creating ClickUp task: '{task_name}'...")
            response = clickup_api.create_task(target_list_id, payload)

            if response and response.status_code in [200, 201]:
                new_task_id = response.json().get("id")
                excel_row_index = index + 3

                success = ms_client.update_excel_cell(excel_row_index, clickup_col_letter, new_task_id, sheet_name=target_sheet)
                if current_excel_id:
                    id_map_excel_to_clickup[current_excel_id] = new_task_id

                dep_raw = str(row.get("DEPENDENCIAS", "")).strip()
                dependency_excel_ids = re.findall(r"\d+", dep_raw)

                if dependency_excel_ids:
                    print(f"  🔗 Processing dependencies for Excel ID {current_excel_id}: {dependency_excel_ids}")
                    for dep_excel_id in dependency_excel_ids:
                        blocking_clickup_id = id_map_excel_to_clickup.get(dep_excel_id)
                        if blocking_clickup_id:
                            clickup_api.create_dependency(
                                blocked_task_id=new_task_id,
                                blocking_task_id=blocking_clickup_id
                            )
                        else:
                            deferred_dependencies.append({
                                "blocked_task_id": new_task_id,
                                "dep_excel_id": dep_excel_id,
                            })

                if success:
                    print(f"✅ ClickUp ID {new_task_id} saved to Excel row {excel_row_index} (Column {clickup_col_letter}, Excel ID: {current_excel_id})")
                else:
                    print(f"⚠️ Task created, but failed to write ClickUp ID {new_task_id} back to Excel row {excel_row_index} (Column {clickup_col_letter})")
            else:
                error_msg = response.text if response else "No response returned"
                print(f"❌ Failed to create task '{task_name}': {error_msg}")

            if processed_count >= execution_limit:
                print(f"\n🛑 Reached execution limit of {execution_limit} runs for list {target_list_id}.")
                break
            time.sleep(1)

        if deferred_dependencies:
            print(f"\n🔄 Resolving {len(deferred_dependencies)} pending deferred dependencies...")
            for item in deferred_dependencies:
                blocked_id = item["blocked_task_id"]
                dep_id = item["dep_excel_id"]
                blocking_clickup_id = id_map_excel_to_clickup.get(dep_id)

                if blocking_clickup_id:
                    clickup_api.create_dependency(
                        blocked_task_id=blocked_id,
                        blocking_task_id=blocking_clickup_id
                    )
                else:
                    print(f"⚠️ Failed to link dependency: Excel ID {dep_id} does not have a mapped ClickUp ID.")

        if idx < len(targets):
            time.sleep(1.5)

    if story_gen and total_created_across_lists > 0:
        story_gen.print_metrics_summary()
        story_gen.log_metrics_to_bigquery(process_name="create-tasks-from-excel")
    else:
        print("\nNo pending Excel tasks were found to process across any target lists.")


def run_upload_gcs(
    folder_choice: str,
    file_paths: Optional[List[str]] = None,
    dir_path: Optional[str] = None,
    bucket_name: str = "pm_clickup_data"
) -> List[str]:
    """
    Uploads local files or all files in a directory to a Google Cloud Storage bucket folder.
    Returns and prints the resulting GCS URIs (comma-separated for easy copy-pasting).
    """
    folder_mapping = {
        "Codigo": "Codigo",
        "Imagenes_Capturas": "Imagenes_Capturas",
        "Transcripciones": "Transcripciones"
    }
    target_folder = folder_mapping.get(folder_choice, folder_choice)
    gcs_helper = GoogleStorage(bucket_name=bucket_name)

    files_to_upload: List[str] = []

    if dir_path:
        if os.path.isdir(dir_path):
            for entry in os.listdir(dir_path):
                full_p = os.path.join(dir_path, entry)
                if os.path.isfile(full_p) and not entry.startswith("."):
                    files_to_upload.append(full_p)
            print(f"📁 Scanned directory '{dir_path}': found {len(files_to_upload)} file(s).")
        else:
            print(f"❌ Directory not found: {dir_path}")
            return []

    if file_paths:
        for f in file_paths:
            if f not in files_to_upload:
                files_to_upload.append(f)

    if not files_to_upload:
        print("⚠️ No files provided to upload.")
        return []

    print(f"\n📤 Starting upload of {len(files_to_upload)} file(s) to '{target_folder}' folder in GCS bucket '{bucket_name}'...")
    uploaded_uris = gcs_helper.upload_to_bucket(folder_name=target_folder, files_to_upload=files_to_upload)

    if uploaded_uris:
        uris_csv = ", ".join(uploaded_uris)
        print("\n" + "="*70)
        print("📋 GCS URIs (ready to copy into Excel):")
        print(uris_csv)
        print("="*70 + "\n")
    return uploaded_uris


def run_clean_gcs_bucket(bucket_name: str = "pm_clickup_data", exclude_folders: bool = True):
    """
    Deletes files inside Google Cloud Storage bucket.
    """
    gcs_helper = GoogleStorage(bucket_name=bucket_name)
    gcs_helper.delete_files_in_bucket(exclude_folders=exclude_folders)


def main():
    parser = argparse.ArgumentParser(description="ClickUp <-> BigQuery <-> Excel Online <-> Gemini CLI Toolkit")
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    # Subcommand 1: diagnose
    subparsers.add_parser("diagnose", help="Explores ClickUp workspaces, spaces, folders, and lists to diagnose API access")

    # Subcommand 2: search-excel
    search_parser = subparsers.add_parser("search-excel", help="Searches OneDrive for matching .xlsx files and prints metadata")
    search_parser.add_argument("--name", type=str, required=True, help="File name to search in OneDrive")
    search_parser.add_argument("--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file")

    # Subcommand 3: fetch-activities
    fetch_parser = subparsers.add_parser("fetch-activities", help="Extracts activities from ClickUp and prints structured summaries")
    fetch_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma (e.g., 901705208158,1600210000001089)")
    fetch_parser.add_argument("--sync-bq", action="store_true", help="Syncs activities directly into BigQuery")
    fetch_parser.add_argument("--delay", type=float, default=1.5, help="Pause in seconds between processing lists (default: 1.5s)")

    # Subcommand 4: sync-dataframe
    df_parser = subparsers.add_parser("sync-dataframe", help="Extracts lists, generates Pandas DataFrames, and sends them to BigQuery")
    df_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma")
    df_parser.add_argument("--delay", type=float, default=1.5, help="Pause in seconds between processing lists (default: 1.5s)")
    df_parser.add_argument("--update-excel", action="store_true", help="Updates task status, start_date and due_date in Excel Online via CLICKUP ID")
    df_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    df_parser.add_argument("--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file")
    df_parser.add_argument("--sheet-name", type=str, default="Tareas", help="Worksheet name in Excel (default: Tareas)")
    df_parser.add_argument("--config-file", type=str, help="Path to JSON/TXT file containing list_id to drive_item_id mappings (default: list_config.json)")

    # Subcommand 5: sync-datastore
    ds_parser = subparsers.add_parser("sync-datastore", help="Extracts ClickUp lists to BigQuery and connects them to Gemini Enterprise Structured Data Store")
    ds_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma")
    ds_parser.add_argument("--delay", type=float, default=1.5, help="Pause in seconds between processing lists (default: 1.5s)")
    ds_parser.add_argument("--skip-bq", action="store_true", help="Skip BigQuery sync step and directly trigger Gemini Datastore import")
    ds_parser.add_argument("--update-excel", action="store_true", help="Updates task status, start_date and due_date in Excel Online via CLICKUP ID")
    ds_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    ds_parser.add_argument("--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file")
    ds_parser.add_argument("--config-file", type=str, help="Path to JSON/TXT file containing list_id to drive_item_id mappings (default: list_config.json)")

    # Subcommand 6: sync-excel-to-clickup
    e2c_parser = subparsers.add_parser("sync-excel-to-clickup", help="Reads Excel data and updates specific fields in ClickUp tickets (e.g. HORAS -> Duración estimada, INICIO ACT/FIN ACT -> Dates)")
    e2c_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma")
    e2c_parser.add_argument("--update-duration", action="store_true", help="Updates ClickUp task time_estimate (Duración estimada) using Excel HORAS column")
    e2c_parser.add_argument("--update-dates", action="store_true", help="Updates ClickUp task start_date and due_date using Excel INICIO ACT and FIN ACT columns")
    e2c_parser.add_argument("--delay", type=float, default=1.5, help="Pause in seconds between processing lists (default: 1.5s)")
    e2c_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    e2c_parser.add_argument("--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file")
    e2c_parser.add_argument("--sheet-name", type=str, default="Tareas", help="Worksheet name in Excel (default: Tareas)")
    e2c_parser.add_argument("--config-file", type=str, help="Path to JSON/TXT file containing list_id to drive_item_id mappings (default: list_config.json)")

    # Subcommand 7: sync-clickup-to-excel
    c2e_parser = subparsers.add_parser("sync-clickup-to-excel", help="Reads ClickUp tasks and updates status, assignees, HORAS, TAGS, and %% AVANCE in Excel Online")
    c2e_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma")
    c2e_parser.add_argument("--delay", type=float, default=1.5, help="Pause in seconds between processing lists (default: 1.5s)")
    c2e_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    c2e_parser.add_argument("--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file")
    c2e_parser.add_argument("--sheet-name", type=str, default="Tareas", help="Worksheet name in Excel (default: Tareas)")
    c2e_parser.add_argument("--config-file", type=str, help="Path to JSON/TXT file containing list_id to drive_item_id mappings (default: list_config.json)")

    # Subcommand 8: create-tasks-from-excel
    c_parser = subparsers.add_parser("create-tasks-from-excel", help="Creates new ClickUp tasks from Excel rows using Gemini AI description generator and deferred dependencies")
    c_parser.add_argument("--list-id", type=str, help="Target ClickUp List ID where tasks will be created (default: reads active item from list_config.json)")
    c_parser.add_argument("--limit", type=int, default=3, help="Max number of unlinked Excel rows to process (default: 3)")
    c_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    c_parser.add_argument("--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file")
    c_parser.add_argument("--sheet-name", type=str, default="Tareas", help="Worksheet name in Excel (default: Tareas)")
    c_parser.add_argument("--instruction-file", type=str, help="Custom path to system_instruction.txt file")
    c_parser.add_argument("--model", type=str, help="Gemini model name (e.g. gemini-2.5-flash, gemini-1.5-flash)")
    c_parser.add_argument("--config-file", type=str, help="Path to JSON/TXT file containing list_id to drive_item_id mappings (default: list_config.json)")
    c_parser.add_argument("--no-ai", action="store_true", help="Bypass Gemini AI description generation and use raw activity description for fast testing")

    # Subcommand 9: update-tasks-from-excel
    u_parser = subparsers.add_parser("update-tasks-from-excel", help="Updates existing ClickUp tasks where Excel column 'NEEDS UPDATE' is TRUE, using 'UPDATE PROMPT', current description, and media links")
    u_parser.add_argument("--limit", type=int, default=5, help="Max number of tasks to update (default: 5)")
    u_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    u_parser.add_argument("--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file")
    u_parser.add_argument("--sheet-name", type=str, default="Tareas", help="Worksheet name in Excel (default: Tareas)")
    u_parser.add_argument("--instruction-file", type=str, help="Custom path to update_task_instruction.txt file")
    u_parser.add_argument("--model", type=str, help="Gemini model name (e.g. gemini-2.5-flash, gemini-1.5-flash)")
    u_parser.add_argument("--config-file", type=str, help="Path to JSON/TXT file containing list_id to drive_item_id mappings (default: list_config.json)")

    # Subcommand 10: upload-gcs
    gcs_parser = subparsers.add_parser("upload-gcs", help="Uploads local files or an entire folder to Google Cloud Storage bucket for multimedia ticket context")
    gcs_parser.add_argument("--folder", type=str, choices=["Codigo", "Imagenes_Capturas", "Transcripciones"], required=True, help="Destination folder in GCS bucket")
    gcs_parser.add_argument("--files", type=str, nargs="*", help="List of local file paths to upload")
    gcs_parser.add_argument("--dir", type=str, help="Directory path to scan and upload all files from")
    gcs_parser.add_argument("--bucket", type=str, default="pm_clickup_data", help="GCS Bucket name (default: pm_clickup_data)")

    # Subcommand 11: create-list
    create_list_parser = subparsers.add_parser("create-list", help="Creates a new list in ClickUp inside a Folder or Space and optionally saves it to list_config.json")
    create_list_parser.add_argument("--name", type=str, required=True, help="Name of the new ClickUp List")
    create_list_parser.add_argument("--folder-id", type=str, help="Folder ID where the list will be created")
    create_list_parser.add_argument("--space-id", type=str, help="Space ID where the list will be created (if creating list outside a folder)")
    create_list_parser.add_argument("--content", type=str, help="Description/content for the new list")
    create_list_parser.add_argument("--save-config", action="store_true", help="Save the new list entry automatically to list_config.json")
    create_list_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the associated Excel file")
    create_list_parser.add_argument("--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file")
    create_list_parser.add_argument("--excel-file-name", type=str, help="Associated Excel file name")
    create_list_parser.add_argument("--sheet-name", type=str, default="Tareas", help="Worksheet name in Excel (default: Tareas)")
    create_list_parser.add_argument("--config-file", type=str, help="Path to JSON/TXT file containing list mappings (default: list_config.json)")

    args = parser.parse_args()
    
    if args.command == "diagnose":
        run_diagnose()
    elif args.command == "search-excel":
        run_search_excel(file_name=args.name, user_email=args.user_email)
    elif args.command == "fetch-activities":
        list_ids = parse_list_ids_arg(args.list_ids)
        run_fetch_activities(list_ids=list_ids, sync_bq=args.sync_bq, inter_list_delay=args.delay)
    elif args.command == "sync-dataframe":
        config_file = getattr(args, "config_file", None)
        list_ids = parse_list_ids_arg(args.list_ids, config_file=config_file)
        run_sync_dataframe_to_bigquery(
            list_ids=list_ids,
            inter_list_delay=args.delay,
            update_excel=args.update_excel,
            drive_item_id=args.drive_item_id,
            user_email=args.user_email,
            sheet_name=args.sheet_name,
            config_file=config_file
        )
    elif args.command == "sync-datastore":
        config_file = getattr(args, "config_file", None)
        list_ids = parse_list_ids_arg(args.list_ids, config_file=config_file)
        run_sync_datastore(
            list_ids=list_ids,
            inter_list_delay=args.delay,
            sync_bq=not args.skip_bq,
            update_excel=args.update_excel,
            drive_item_id=args.drive_item_id,
            user_email=args.user_email,
            config_file=config_file
        )
    elif args.command == "sync-excel-to-clickup":
        config_file = getattr(args, "config_file", None)
        list_ids = parse_list_ids_arg(args.list_ids, config_file=config_file)
        update_dur = args.update_duration or (not args.update_dates)
        run_sync_excel_to_clickup(
            list_ids=list_ids,
            update_duration=update_dur,
            update_dates=args.update_dates,
            inter_list_delay=args.delay,
            drive_item_id=args.drive_item_id,
            user_email=args.user_email,
            sheet_name=args.sheet_name,
            config_file=config_file
        )
    elif args.command == "sync-clickup-to-excel":
        config_file = getattr(args, "config_file", None)
        list_ids = parse_list_ids_arg(args.list_ids, config_file=config_file)
        clickup_client = ClickUpAPI()
        cfg_map = get_config_mappings(config_file)
        for idx, list_id in enumerate(list_ids, start=1):
            raw_tasks = clickup_client.get_tasks_in_list(list_id)
            list_cfg = cfg_map.get(list_id, {})
            target_drive_id = list_cfg.get("drive_item_id") or args.drive_item_id
            target_email = list_cfg.get("user_email") or args.user_email
            target_sheet = list_cfg.get("sheet_name") or args.sheet_name
            if target_drive_id:
                sync_clickup_to_excel(
                    list_id=list_id,
                    raw_tasks=raw_tasks,
                    drive_item_id=target_drive_id,
                    user_email=target_email,
                    sheet_name=target_sheet
                )
    elif args.command == "create-tasks-from-excel":
        config_file = getattr(args, "config_file", None)
        run_create_tasks_from_excel(
            list_id=args.list_id,
            execution_limit=args.limit,
            drive_item_id=args.drive_item_id,
            user_email=args.user_email,
            sheet_name=args.sheet_name,
            instruction_path=args.instruction_file,
            model_name=args.model,
            config_file=config_file,
            no_ai=args.no_ai
        )
    elif args.command == "update-tasks-from-excel":
        config_file = getattr(args, "config_file", None)
        run_update_tasks_from_excel(
            execution_limit=args.limit,
            drive_item_id=args.drive_item_id,
            user_email=args.user_email,
            sheet_name=args.sheet_name,
            instruction_path=args.instruction_file,
            model_name=args.model,
            config_file=config_file
        )
    elif args.command == "upload-gcs":
        run_upload_gcs(
            folder_choice=args.folder,
            file_paths=args.files,
            dir_path=args.dir,
            bucket_name=args.bucket
        )
    elif args.command == "clean-gcs-bucket":
        run_clean_gcs_bucket(
            bucket_name=args.bucket,
            exclude_folders=not args.include_folders
        )
    elif args.command == "create-list":
        config_file = getattr(args, "config_file", None)
        run_create_list(
            name=args.name,
            folder_id=args.folder_id,
            space_id=args.space_id,
            content=args.content,
            save_to_config=args.save_config,
            drive_item_id=args.drive_item_id,
            user_email=args.user_email,
            excel_file_name=args.excel_file_name,
            sheet_name=args.sheet_name,
            config_file=config_file
        )
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
