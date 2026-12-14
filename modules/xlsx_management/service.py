"""
Business logic for Excel Online search and bidirectional Excel <-> ClickUp synchronization.
"""

import time
from typing import Any, Dict, List, Optional

import pandas as pd

from modules.clickup.repository import ClickUpRepository
from modules.clickup.utils import format_assignees, format_tags
from modules.config import get_config_mappings, load_list_mappings
from modules.constants import DEFAULT_EXCEL_SHEET
from modules.utils import (
    calculate_status_progress,
    check_weekend_date,
    excel_date_to_clickup_ms,
    map_clickup_status_to_excel,
)
from modules.xlsx_management.repository import MSGraphRepository
from modules.xlsx_management.utils import (
    clickup_ms_to_excel_hours,
    col_index_to_letter,
    excel_hours_to_clickup_ms,
)


def search_excel_service(file_name: str, user_email: Optional[str] = None) -> None:
    """Searches OneDrive for matching .xlsx files and prints metadata."""
    print(f"\n🔍 Searching OneDrive for Excel files matching: '{file_name}'...")
    try:
        ms_repo = MSGraphRepository(user_email=user_email)
        results = ms_repo.search_excel_by_name(file_name, user_email=user_email)
    except Exception as e:
        print(f"❌ Error searching OneDrive via MS Graph: {e}")
        return

    if not results:
        print(f"⚠️ No .xlsx files matching '{file_name}' were found in OneDrive.")
        return

    print(f"\n✅ Found {len(results)} matching Excel file(s):\n")
    print(f"{'No.':<4} | {'Name':<45} | {'DRIVE_ITEM_ID':<36}")
    print("-" * 90)
    for idx, item in enumerate(results, start=1):
        print(f"{idx:<4} | {item['name']:<45} | {item['id']:<36}")
        print(f"     Path: {item['webUrl']}\n")


def sync_clickup_list_to_excel(
    list_id: str,
    raw_tasks: List[Dict[str, Any]],
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = DEFAULT_EXCEL_SHEET,
) -> None:
    """
    Updates Excel Online rows matched by 'CLICKUP ID' with ClickUp task status,
    % avance, assignees, estimated hours, and tags.
    """
    if not raw_tasks:
        print(f"⚠️ No tasks found to update Excel for list {list_id}.")
        return

    print(f"\n--- Syncing ClickUp Tasks -> Excel Online (List ID: {list_id}) ---")
    try:
        if not drive_item_id or not user_email:
            config_data = load_list_mappings()
            if config_data:
                active_cfg = next((c for c in config_data if c.get("is_active")), config_data[0])
                drive_item_id = drive_item_id or active_cfg.get("drive_item_id")
                user_email = user_email or active_cfg.get("user_email")
                sheet_name = sheet_name or active_cfg.get("sheet_name", DEFAULT_EXCEL_SHEET)

        ms_repo = MSGraphRepository(user_email=user_email, drive_item_id=drive_item_id)
        excel_df = ms_repo.download_excel_dataframe(sheet_name=sheet_name)
    except Exception as e:
        print(f"❌ Failed to load Excel Online via MS Graph: {e}")
        return

    if excel_df.empty:
        print(f"⚠️ Excel worksheet '{sheet_name}' is empty or could not be loaded.")
        return

    # Map column headers dynamically to 1-based Excel column letters
    col_letters: Dict[str, str] = {}
    clickup_id_col = None
    avance_col_name = None

    for idx_col, col in enumerate(excel_df.columns, start=1):
        clean_c = str(col).strip().upper()
        letter = col_index_to_letter(idx_col)
        col_letters[clean_c] = letter
        if clean_c == "CLICKUP ID":
            clickup_id_col = col
        elif clean_c in ["% AVANCE", "%AVANCE", "AVANCE"]:
            avance_col_name = col

    if not clickup_id_col:
        print("❌ Excel worksheet does not contain a 'CLICKUP ID' column.")
        return

    excel_map: Dict[str, tuple[int, pd.Series]] = {}
    for idx, row in excel_df.iterrows():
        cid = str(row.get(clickup_id_col, "")).strip()
        if cid and cid.lower() != "nan":
            excel_map[cid] = (idx + 3, row)

    print(f"📋 Found {len(excel_map)} task link(s) in Excel sheet '{sheet_name}'.")

    col_status = col_letters.get("ESTATUS")
    col_avance = (
        col_letters.get("% AVANCE") or col_letters.get("%AVANCE") or col_letters.get("AVANCE")
    )
    col_horas = col_letters.get("HORAS")
    col_resp = col_letters.get("RESPONSABLE")
    col_correo = col_letters.get("CORREO RESPONSABLE")
    col_tags = col_letters.get("TAGS")

    updated_count = 0
    for task in raw_tasks:
        tid = str(task.get("id", "")).strip()
        if not tid or tid not in excel_map:
            continue

        excel_row_index, current_row = excel_map[tid]

        status_obj = task.get("status", {})
        status_name = (
            status_obj.get("status", "") if isinstance(status_obj, dict) else str(status_obj)
        )
        excel_status = map_clickup_status_to_excel(status_name)
        current_progress = current_row.get(avance_col_name) if avance_col_name else None
        progress_val = calculate_status_progress(
            status_name, current_excel_progress=current_progress
        )

        horas_estimadas = clickup_ms_to_excel_hours(task.get("time_estimate"))
        assignees_info = format_assignees(task.get("assignees", []))
        assignees_names_str = assignees_info["names"]
        assignees_emails_str = assignees_info["emails"]
        tags_str = format_tags(task.get("tags", []))

        if col_status:
            ms_repo.update_excel_cell(
                excel_row_index, col_status, excel_status, sheet_name=sheet_name
            )
        if col_avance and progress_val is not None:
            ms_repo.update_excel_cell(
                excel_row_index, col_avance, progress_val, sheet_name=sheet_name
            )
        if col_horas and horas_estimadas is not None:
            ms_repo.update_excel_cell(
                excel_row_index, col_horas, horas_estimadas, sheet_name=sheet_name
            )
        if col_resp and assignees_names_str:
            ms_repo.update_excel_cell(
                excel_row_index, col_resp, assignees_names_str, sheet_name=sheet_name
            )
        if col_correo and assignees_emails_str:
            ms_repo.update_excel_cell(
                excel_row_index, col_correo, assignees_emails_str, sheet_name=sheet_name
            )
        if col_tags and tags_str:
            ms_repo.update_excel_cell(excel_row_index, col_tags, tags_str, sheet_name=sheet_name)

        updated_count += 1
        print(
            f"   ✅ Updated Excel row {excel_row_index} for Task '{task.get('name')}' ({tid}) "
            f"[Status: '{excel_status}', Progress: {progress_val * 100:.0f}%, "
            f"Assignee: '{assignees_names_str}', Tags: '{tags_str}']"
        )

    print(f"✨ Successfully updated {updated_count} task(s) in Excel Online.")


def sync_clickup_to_excel_service(
    list_ids: List[str],
    inter_list_delay: float = 1.5,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = DEFAULT_EXCEL_SHEET,
    config_file: Optional[str] = None,
) -> None:
    """Iterates across configured lists and syncs ClickUp tasks into Excel Online."""
    clickup_repo = ClickUpRepository()
    cfg_map = get_config_mappings(config_file)

    for idx, list_id in enumerate(list_ids, start=1):
        raw_tasks = clickup_repo.get_tasks_in_list(list_id)
        list_cfg = cfg_map.get(list_id, {})
        target_drive_id = list_cfg.get("drive_item_id") or drive_item_id
        target_email = list_cfg.get("user_email") or user_email
        target_sheet = list_cfg.get("sheet_name") or sheet_name

        if target_drive_id:
            sync_clickup_list_to_excel(
                list_id=list_id,
                raw_tasks=raw_tasks,
                drive_item_id=target_drive_id,
                user_email=target_email,
                sheet_name=target_sheet,
            )
        else:
            print(f"⚠️ No drive_item_id configured for list {list_id}. Skipping.")

        if idx < len(list_ids) and inter_list_delay > 0:
            time.sleep(inter_list_delay)


def sync_excel_to_clickup_service(
    list_ids: List[str],
    update_duration: bool = True,
    update_dates: bool = False,
    inter_list_delay: float = 1.5,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = DEFAULT_EXCEL_SHEET,
    config_file: Optional[str] = None,
) -> None:
    """Reads Excel Online rows and updates time_estimate (HORAS) and/or dates (INICIO ACT / FIN ACT) in ClickUp."""
    print(f"\n--- Mode: Syncing Excel -> ClickUp Tickets ({len(list_ids)} List(s)) ---")
    clickup_repo = ClickUpRepository()
    cfg_map = get_config_mappings(config_file)

    for idx, list_id in enumerate(list_ids, start=1):
        print("\n======================================================================")
        print(f"📌 [{idx}/{len(list_ids)}] Processing List ID: {list_id}")
        print("======================================================================")

        list_cfg = cfg_map.get(list_id, {})
        target_drive_id = list_cfg.get("drive_item_id") or drive_item_id
        target_email = list_cfg.get("user_email") or user_email
        target_sheet = list_cfg.get("sheet_name") or sheet_name

        try:
            ms_repo = MSGraphRepository(user_email=target_email, drive_item_id=target_drive_id)
            excel_df = ms_repo.download_excel_dataframe(sheet_name=target_sheet)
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
            print(
                f"❌ 'CLICKUP ID' column not found in Excel sheet '{target_sheet}'. Skipping list."
            )
            continue

        success_count = 0
        failed_count = 0

        for excel_idx, row in excel_df.iterrows():
            cid = str(row.get(clickup_id_col, "")).strip()
            if not cid or cid.lower() == "nan":
                continue

            excel_row_num = excel_idx + 3

            if update_duration and horas_col:
                horas_val = row.get(horas_col)
                if pd.notna(horas_val) and str(horas_val).strip() != "":
                    try:
                        time_ms = excel_hours_to_clickup_ms(horas_val)
                        if time_ms is not None:
                            horas_float = float(horas_val)
                            print(
                                f"   ⏱️ Updating ClickUp Task ID '{cid}': "
                                f"Duración estimada = {horas_float} hrs ({time_ms} ms)..."
                            )
                            if clickup_repo.update_task_time_estimate(cid, time_ms):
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
                    check_weekend_date(
                        start_val, f"Fila {excel_row_num} (INICIO ACT - {start_val})"
                    )
                if due_val is not None:
                    check_weekend_date(due_val, f"Fila {excel_row_num} (FIN ACT - {due_val})")

                if start_ms is not None or due_ms is not None:
                    print(
                        f"   📅 Updating ClickUp Task ID '{cid}': "
                        f"Start Date MS = {start_ms}, Due Date MS = {due_ms}..."
                    )
                    if clickup_repo.update_task_dates(
                        cid, start_date_ms=start_ms, due_date_ms=due_ms
                    ):
                        print(f"   ✅ Successfully updated dates for task '{cid}'.")
                        success_count += 1
                    else:
                        print(f"   ❌ Failed to update dates for task '{cid}'.")
                        failed_count += 1

        print(
            f"\n✨ List {list_id} sync finished. Successful updates: {success_count}, Failures: {failed_count}."
        )

        if idx < len(list_ids) and inter_list_delay > 0:
            print(f"⏱️ Sleeping for {inter_list_delay:.1f} seconds before next list...")
            time.sleep(inter_list_delay)
