import argparse
import os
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
from src.gemini_datastore_client import GeminiDatastoreManager
from src.ms_graph_client import MSGraphClient
from src.utils import (
    calculate_status_progress,
    clickup_ms_to_excel_hours,
    excel_hours_to_clickup_ms,
    format_assignees,
    format_tags,
    format_timestamp_date_only,
    map_clickup_status_to_excel,
)


def get_config_mappings(config_file: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """
    Returns a dictionary mapping list_id -> config dict from JSON/TXT file.
    Only returns active items (is_active != False).
    """
    mappings = load_list_mappings(config_file, active_only=True)
    result = {}
    for item in mappings:
        lid = str(item.get("list_id", "")).strip()
        if lid:
            result[lid] = item
    return result

def parse_list_ids_arg(arg_value: Optional[str], config_file: Optional[str] = None) -> List[str]:
    """
    Parses list IDs from command line argument (comma-separated or single),
    or reads active ones from the JSON configuration file, or falls back to environment CLICKUP_LIST_IDS.
    """
    if arg_value:
        return [lid.strip() for lid in arg_value.split(",") if lid.strip()]
    
    cfg_map = get_config_mappings(config_file)
    if cfg_map:
        return list(cfg_map.keys())
        
    return CLICKUP_LIST_IDS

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

        activities = clickup_client.parse_and_show_activities(list_id)

        if not activities:
            print(f"⚠️ No activities retrieved for List ID: {list_id}")
        else:
            df = pd.DataFrame(activities)
            results[list_id] = df
            print(f"✅ Successfully retrieved {len(df)} activities for List ID: {list_id}")
            print(df.head(10))

            if sync_bq and bq_manager:
                print(f"\n--- Syncing activities with BigQuery ---")
                table_name = clickup_client.get_table_name_for_list(list_id)
                bq_manager.sync_activities(table_name, activities, list_id=list_id)

        if idx < len(list_ids) and inter_list_delay > 0:
            print(f"⏳ Preventive pause of {inter_list_delay}s before the next list...")
            time.sleep(inter_list_delay)

    return results

def get_excel_column_letter(df: pd.DataFrame, target_column_name: str) -> Optional[str]:
    """
    Finds the 1-based column index in Excel for target_column_name and converts it to letter (e.g. A, B... Z, AA).
    """
    cols = list(df.columns)
    for idx, col in enumerate(cols):
        if str(col).strip().upper() == target_column_name.strip().upper():
            col_num = idx + 1
            string = ""
            while col_num > 0:
                col_num, remainder = divmod(col_num - 1, 26)
                string = chr(65 + remainder) + string
            return string
    return None

def sync_clickup_to_excel(
    list_id: str,
    raw_tasks: List[dict],
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = "Tareas"
):
    """
    Reverse Sync: Reads the Excel file on OneDrive via MSGraph, finds rows matching CLICKUP ID,
    and updates status, start_date, due_date, RESPONSABLE, and CORREO RESPONSABLE in Excel Online.
    """
    print(f"\n📊 Starting Excel reverse sync for List ID '{list_id}'...")
    try:
        ms_client = MSGraphClient(drive_item_id=drive_item_id, user_email=user_email)
        df_excel = ms_client.download_excel_dataframe(sheet_name=sheet_name)
    except Exception as e:
        print(f"⚠️ Could not download Excel file from OneDrive/MS Graph: {e}")
        print("   Skipping Excel update step for this list.")
        return

    if "CLICKUP ID" not in df_excel.columns:
        print("⚠️ Excel sheet does not contain a 'CLICKUP ID' column. Skipping Excel reverse sync.")
        return

    col_responsable_letter = get_excel_column_letter(df_excel, "RESPONSABLE")
    col_correo_letter = get_excel_column_letter(df_excel, "CORREO RESPONSABLE")
    col_horas_letter = get_excel_column_letter(df_excel, "HORAS")
    col_tags_letter = get_excel_column_letter(df_excel, "TAGS")
    col_porcentaje_letter = get_excel_column_letter(df_excel, "% AVANCE") or get_excel_column_letter(df_excel, "PORCENTAJEDEAVANCE") or get_excel_column_letter(df_excel, "PORCENTAJE DE AVANCE")

    df_excel["CLICKUP ID"] = df_excel["CLICKUP ID"].fillna("").astype(str).str.strip()

    # Build lookup dictionary for ClickUp tasks: {clickup_id: task_dict}
    task_map = {str(t.get("id")).strip(): t for t in raw_tasks if t.get("id")}

    updated_count = 0
    # Header is line 2 (1-based row=2 in Excel), so data row index 0 corresponds to Excel row=3
    for idx, row in df_excel.iterrows():
        clickup_id_excel = str(row.get("CLICKUP ID", "")).strip()
        if not clickup_id_excel or clickup_id_excel not in task_map:
            continue

        task_data = task_map[clickup_id_excel]
        excel_row_num = idx + 3

        # Prepare new status and dates
        cu_status_raw = task_data.get("status", {}).get("status") if isinstance(task_data.get("status"), dict) else task_data.get("status")
        new_status = map_clickup_status_to_excel(cu_status_raw)

        start_raw = task_data.get("start_date")
        new_start = format_timestamp_date_only(start_raw)

        due_raw = task_data.get("due_date")
        new_due = format_timestamp_date_only(due_raw)

        # Prepare new assignees (RESPONSABLE & CORREO RESPONSABLE)
        assignees_raw = task_data.get("assignees", [])
        formatted_assignees = format_assignees(assignees_raw)
        new_responsable = formatted_assignees["names"]
        new_correo = formatted_assignees["emails"]

        # Prepare HORAS (Time Estimate in ClickUp -> Excel HORAS)
        ms_estimate = task_data.get("time_estimate")
        new_horas = clickup_ms_to_excel_hours(ms_estimate) if ms_estimate is not None else None

        # Prepare TAGS (ClickUp tags -> Excel TAGS)
        tags_raw = task_data.get("tags", [])
        new_tags = format_tags(tags_raw)

        # Prepare % AVANCE (Percentage calculated from status & special backend rules)
        # Check special flags from task or custom fields if available
        curr_excel_prog = row.get("% AVANCE") if "% AVANCE" in row else row.get("PORCENTAJE DE AVANCE")
        new_porcentaje = calculate_status_progress(
            status_raw=cu_status_raw,
            current_excel_progress=curr_excel_prog
        )

        print(
            f"   🔄 Updating Excel Row {excel_row_num} (ClickUp ID: {clickup_id_excel}): "
            f"Status='{new_status}', Start='{new_start}', Due='{new_due}', "
            f"Responsable='{new_responsable}', Correo='{new_correo}', "
            f"Horas={new_horas}, Tags='{new_tags}', % Avance={new_porcentaje*100:.0f}%"
        )
        
        ok = ms_client.update_excel_row_task_data(
            row_index=excel_row_num,
            status=new_status,
            start_date=new_start,
            due_date=new_due,
            responsable=new_responsable if col_responsable_letter else None,
            correo_responsable=new_correo if col_correo_letter else None,
            horas=new_horas if col_horas_letter else None,
            tags=new_tags if col_tags_letter else None,
            porcentaje_avance=new_porcentaje if col_porcentaje_letter else None,
            col_responsable=col_responsable_letter,
            col_correo=col_correo_letter,
            col_horas=col_horas_letter,
            col_tags=col_tags_letter,
            col_porcentaje=col_porcentaje_letter,
            sheet_name=sheet_name
        )
        if ok:
            updated_count += 1
        time.sleep(0.3)

    print(f"✅ Excel reverse sync completed for List ID '{list_id}': {updated_count} row(s) updated.")

def run_sync_excel_to_clickup(
    list_ids: List[str],
    update_duration: bool = True,
    inter_list_delay: float = 1.5,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = "Tareas",
    config_file: Optional[str] = None
):
    """
    Forward Sync (Excel -> ClickUp): Reads the Excel file via MS Graph and updates requested task fields in ClickUp
    for matching CLICKUP ID rows. Currently supports updating 'time_estimate' (Duración estimada) using the 'HORAS' column.
    """
    print(f"\n--- Mode: Syncing Excel -> ClickUp Tickets ({len(list_ids)} List(s)) ---")
    clickup_client = ClickUpAPI()
    cfg_map = get_config_mappings(config_file)

    for idx, list_id in enumerate(list_ids, start=1):
        print(f"\n======================================================================")
        print(f"📌 [{idx}/{len(list_ids)}] Processing List ID: {list_id}")
        print(f"======================================================================\n")

        list_cfg = cfg_map.get(list_id, {})
        target_drive_id = list_cfg.get("drive_item_id") or drive_item_id
        target_email = list_cfg.get("user_email") or user_email
        target_sheet = list_cfg.get("sheet_name") or sheet_name

        if not target_drive_id:
            print(f"⚠️ No drive_item_id configured for List ID '{list_id}'. Skipping Excel -> ClickUp sync.")
            continue

        try:
            ms_client = MSGraphClient(drive_item_id=target_drive_id, user_email=target_email)
            df_excel = ms_client.download_excel_dataframe(sheet_name=target_sheet)
        except Exception as e:
            print(f"❌ Error downloading Excel file from OneDrive for List ID '{list_id}': {e}")
            continue

        if "CLICKUP ID" not in df_excel.columns:
            print(f"⚠️ Excel sheet '{target_sheet}' does not contain 'CLICKUP ID'. Skipping List ID '{list_id}'.")
            continue

        if update_duration and "HORAS" not in df_excel.columns:
            print(f"⚠️ Excel sheet '{target_sheet}' does not contain 'HORAS' column. Skipping duration update.")
            continue

        try:
            raw_tasks = clickup_client.get_tasks_in_list(list_id)
            valid_task_ids = {str(t.get("id")).strip() for t in raw_tasks if t.get("id")}
        except Exception as e:
            print(f"⚠️ Could not fetch active tasks for List ID '{list_id}': {e}")
            valid_task_ids = set()

        updated_count = 0
        df_excel["CLICKUP ID"] = df_excel["CLICKUP ID"].fillna("").astype(str).str.strip()

        for excel_idx, row in df_excel.iterrows():
            clickup_id = str(row.get("CLICKUP ID", "")).strip()
            if not clickup_id or clickup_id.lower() == "nan":
                continue

            if valid_task_ids and clickup_id not in valid_task_ids:
                print(f"   ⚠️ Task ID '{clickup_id}' no existe o fue eliminada en ClickUp. Omitiendo...")
                continue

            if update_duration:
                horas_val = row.get("HORAS")
                time_ms = excel_hours_to_clickup_ms(horas_val)
                if time_ms is not None:
                    hours_display = float(horas_val)
                    print(f"   ⏱️ Updating ClickUp Task ID '{clickup_id}': Duración estimada = {hours_display} hrs ({time_ms} ms)...")
                    ok = clickup_client.update_task_time_estimate(clickup_id, time_ms)
                    if ok:
                        updated_count += 1
                        print(f"   ✅ Task '{clickup_id}' duration updated successfully.")
                    else:
                        print(f"   ❌ Failed to update duration for task '{clickup_id}'.")
                    time.sleep(0.3)

        print(f"✅ Excel -> ClickUp sync completed for List ID '{list_id}': {updated_count} task(s) updated.")

        if idx < len(list_ids) and inter_list_delay > 0:
            print(f"\n⏳ Preventive pause of {inter_list_delay}s before processing next list...")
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
    Dedicated process: Extracts activities from multiple ClickUp lists,
    converts them to Pandas DataFrames, sends/updates directly to BigQuery,
    and optionally reverse-syncs status, dates, and assignees back to OneDrive Excel using CLICKUP ID.
    Per-list drive_item_id and user_email are retrieved from JSON config if present.
    """
    print(f"\n--- Mode: Extraction & Sending Pandas DataFrames to BigQuery ({len(list_ids)} List(s)) ---")
    clickup_client = ClickUpAPI()
    bq_manager = BigQuerySyncManager()
    cfg_map = get_config_mappings(config_file)
    
    results = {}

    for idx, list_id in enumerate(list_ids, start=1):
        print(f"\n======================================================================")
        print(f"📌 [{idx}/{len(list_ids)}] Processing List ID: {list_id}")
        print(f"======================================================================\n")

        print(f"1. Fetching raw tasks and activities from ClickUp...")
        raw_tasks = clickup_client.get_tasks_in_list(list_id)
        activities = clickup_client.parse_and_show_activities(list_id)
        
        if not activities:
            print(f"❌ No activities found for List ID: {list_id}")
        else:
            df = pd.DataFrame(activities)
            results[list_id] = df
            print(f"2. Pandas DataFrame generated successfully ({len(df)} rows x {len(df.columns)} columns).")

            table_name = clickup_client.get_table_name_for_list(list_id)
            print(f"3. Sending DataFrame to table '{table_name}' in BigQuery...")
            bq_manager.sync_dataframe(table_name, df, list_id=list_id)

            if update_excel:
                # Lookup per-list configuration from JSON file if available
                list_cfg = cfg_map.get(list_id, {})
                target_drive_id = list_cfg.get("drive_item_id") or drive_item_id
                target_email = list_cfg.get("user_email") or user_email
                target_sheet = list_cfg.get("sheet_name") or sheet_name

                if not target_drive_id:
                    print(f"⚠️ No drive_item_id configured for List ID '{list_id}'. Skipping Excel update for this list.")
                else:
                    print(f"4. Updating Excel Online task status, dates & assignees via CLICKUP ID (Drive Item ID: {target_drive_id})...")
                    sync_clickup_to_excel(
                        list_id=list_id,
                        raw_tasks=raw_tasks,
                        drive_item_id=target_drive_id,
                        user_email=target_email,
                        sheet_name=target_sheet
                    )

        if idx < len(list_ids) and inter_list_delay > 0:
            print(f"\n⏳ Preventive pause of {inter_list_delay}s before processing next list...")
            time.sleep(inter_list_delay)

    return results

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
    Dedicated process: Extracts activities from ClickUp lists, syncs them to BigQuery (and optionally Excel),
    and imports/configures them into a Gemini Enterprise Structured Data Store.
    """
    print(f"\n--- Mode: Syncing ClickUp -> BigQuery -> Gemini Enterprise Datastore ({len(list_ids)} List(s)) ---")
    
    # Step 1: Execute ClickUp -> BigQuery Sync
    if sync_bq:
        print("\n📥 Step 1/2: Updating BigQuery tables with latest ClickUp data...")
        run_sync_dataframe_to_bigquery(
            list_ids=list_ids,
            inter_list_delay=inter_list_delay,
            update_excel=update_excel,
            drive_item_id=drive_item_id,
            user_email=user_email,
            config_file=config_file
        )
    
    # Step 2: Sync BigQuery tables to Gemini Enterprise Datastore
    print("\n✨ Step 2/2: Connecting BigQuery tables to Gemini Enterprise Structured Datastore...")
    clickup_client = ClickUpAPI()
    gemini_mgr = GeminiDatastoreManager()
    
    for idx, list_id in enumerate(list_ids, start=1):
        table_name = clickup_client.get_table_name_for_list(list_id)
        print(f"\n🔗 [{idx}/{len(list_ids)}] Connecting BigQuery table '{table_name}' to Gemini Datastore...")
        gemini_mgr.sync_with_gemini(table_id=table_name)

    print("\n✅ ClickUp -> BigQuery -> Gemini Enterprise Datastore sync triggered successfully!")

def main():
    parser = argparse.ArgumentParser(
        description="CLI for ClickUp, BigQuery, Excel Online & Gemini Enterprise Datastore Integration"
    )
    
    subparsers = parser.add_subparsers(dest="command", help="Command to execute")
    
    # Subcommand 1: diagnose
    subparsers.add_parser("diagnose", help="Explores and diagnoses ClickUp API token access tree")
    
    # Subcommand 2: search-excel
    search_parser = subparsers.add_parser("search-excel", help="Searches OneDrive for an Excel file by name and returns its drive_item_id")
    search_parser.add_argument("--name", type=str, required=True, help="File name to search for (e.g. Plan_de_Trabajo)")
    search_parser.add_argument("--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file")

    # Subcommand 3: fetch-activities
    fetch_parser = subparsers.add_parser("fetch-activities", help="Extracts activities from one or multiple lists (comma-separated)")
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
    e2c_parser = subparsers.add_parser("sync-excel-to-clickup", help="Reads Excel data and updates specific fields in ClickUp tickets (e.g. HORAS -> Duración estimada)")
    e2c_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma")
    e2c_parser.add_argument("--update-duration", action="store_true", default=True, help="Updates ClickUp task time_estimate (Duración estimada) using Excel HORAS column")
    e2c_parser.add_argument("--delay", type=float, default=1.5, help="Pause in seconds between processing lists (default: 1.5s)")
    e2c_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    e2c_parser.add_argument("--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file")
    e2c_parser.add_argument("--sheet-name", type=str, default="Tareas", help="Worksheet name in Excel (default: Tareas)")
    e2c_parser.add_argument("--config-file", type=str, help="Path to JSON/TXT file containing list_id to drive_item_id mappings (default: list_config.json)")

    # Subcommand 7: sync-clickup-to-excel
    c2e_parser = subparsers.add_parser("sync-clickup-to-excel", help="Reads ClickUp tasks and updates status, dates, assignees, HORAS, TAGS, and %% AVANCE in Excel Online")
    c2e_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma")
    c2e_parser.add_argument("--delay", type=float, default=1.5, help="Pause in seconds between processing lists (default: 1.5s)")
    c2e_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    c2e_parser.add_argument("--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file")
    c2e_parser.add_argument("--sheet-name", type=str, default="Tareas", help="Worksheet name in Excel (default: Tareas)")
    c2e_parser.add_argument("--config-file", type=str, help="Path to JSON/TXT file containing list_id to drive_item_id mappings (default: list_config.json)")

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
        run_sync_excel_to_clickup(
            list_ids=list_ids,
            update_duration=args.update_duration,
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
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
