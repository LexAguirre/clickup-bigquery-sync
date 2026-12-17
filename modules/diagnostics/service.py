"""
Business logic for ClickUp hierarchy diagnostics, Excel vs ClickUp date comparisons,
and ClickUp ID existence verification.
"""

import time
from typing import List, Optional

from modules.clickup.repository import ClickUpRepository
from modules.config import get_config_mappings
from modules.constants import DEFAULT_EXCEL_SHEET
from modules.utils import format_timestamp_date_only, parse_excel_date
from modules.xlsx_management.repository import MSGraphRepository


def diagnose_workspace_service() -> None:
    """Hierarchically explores and prints accessible ClickUp Workspaces, Spaces, Folders, and Lists."""
    print("\n--- Mode: Workspace Diagnostic ---")
    clickup_repo = ClickUpRepository()

    print("🔍 Starting token scope diagnostic in ClickUp...")
    teams = clickup_repo.get_teams()

    if not teams:
        print("❌ Token does not have access to any Workspace (Team) or is invalid.")
        return

    print(f"✅ Token Valid. Access granted to {len(teams)} Workspace(s):")
    for team in teams:
        team_id = team.get("id")
        team_name = team.get("name")
        print(f"\n🏢 Workspace: '{team_name}' (ID: {team_id})")

        spaces = clickup_repo.get_spaces(team_id)
        if not spaces:
            print("   └── 📁 No accessible Spaces found in this Workspace.")
            continue

        for space in spaces:
            space_id = space.get("id")
            space_name = space.get("name")
            print(f"   └── 🌌 Space: '{space_name}' (ID: {space_id})")

            for fl in clickup_repo.get_folderless_lists(space_id):
                print(f"       ├── 📋 [Direct List] '{fl.get('name')}' (ID: {fl.get('id')})")

            for folder in clickup_repo.get_folders(space_id):
                folder_id = folder.get("id")
                folder_name = folder.get("name")
                print(f"       └── 📁 Folder: '{folder_name}' (ID: {folder_id})")

                for lst in clickup_repo.get_lists_in_folder(folder_id):
                    print(f"           └── 📋 [List] '{lst.get('name')}' (ID: {lst.get('id')})")


def compare_dates_service(
    list_ids: List[str],
    inter_list_delay: float = 1.5,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = DEFAULT_EXCEL_SHEET,
    config_file: Optional[str] = None,
) -> None:
    """
    Compares start date (INICIO ACT) and due date (FIN ACT) between Excel Online and ClickUp tasks,
    flagging weekend dates (Saturday / Sunday).
    """
    print(
        f"\n--- Mode: Comparing Start & Due Dates (Excel Online 🆚 ClickUp) [{len(list_ids)} List(s)] ---"
    )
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
        inicio_act_col = None
        fin_act_col = None

        for col in excel_df.columns:
            clean_c = str(col).strip().upper()
            if clean_c == "CLICKUP ID":
                clickup_id_col = col
            elif clean_c == "INICIO ACT":
                inicio_act_col = col
            elif clean_c == "FIN ACT":
                fin_act_col = col

        if not clickup_id_col:
            print(
                f"❌ 'CLICKUP ID' column not found in Excel sheet '{target_sheet}'. Skipping list."
            )
            continue

        excel_cids = [
            str(r.get(clickup_id_col, "")).strip()
            for _, r in excel_df.iterrows()
            if str(r.get(clickup_id_col, "")).strip().lower() not in {"", "nan"}
        ]
        clickup_task_map = clickup_repo.fetch_list_and_missing_tasks(list_id, excel_cids)
        if not clickup_task_map:
            print(f"⚠️ No tasks found in ClickUp for list {list_id}.")
            continue

        matched_count = 0
        mismatched_count = 0
        missing_in_clickup = 0

        print(
            f"🔍 Comparing {len(excel_df)} Excel rows against {len(clickup_task_map)} ClickUp tasks...\n"
        )

        for excel_idx, row in excel_df.iterrows():
            cid = str(row.get(clickup_id_col, "")).strip()
            if not cid or cid.lower() == "nan":
                continue

            excel_row_num = excel_idx + 3
            task = clickup_task_map.get(cid)

            if not task:
                print(
                    f"  ⚠️ Row {excel_row_num} (ClickUp ID: {cid}): Task not found in ClickUp list."
                )
                missing_in_clickup += 1
                continue

            task_name = task.get("name", "Sin Nombre")

            excel_start_dt = parse_excel_date(row.get(inicio_act_col)) if inicio_act_col else None
            excel_due_dt = parse_excel_date(row.get(fin_act_col)) if fin_act_col else None

            excel_start_str = excel_start_dt.strftime("%Y-%m-%d") if excel_start_dt else "N/A"
            excel_due_str = excel_due_dt.strftime("%Y-%m-%d") if excel_due_dt else "N/A"

            cu_start_str = format_timestamp_date_only(task.get("start_date")) or "N/A"
            cu_due_str = format_timestamp_date_only(task.get("due_date")) or "N/A"

            start_match = excel_start_str == cu_start_str
            due_match = excel_due_str == cu_due_str

            weekend_warnings = []
            if excel_start_dt:
                if excel_start_dt.weekday() == 5:
                    weekend_warnings.append(f"Start Date ({excel_start_str}) is Saturday ⚠️")
                elif excel_start_dt.weekday() == 6:
                    weekend_warnings.append(f"Start Date ({excel_start_str}) is Sunday ⚠️")

            if excel_due_dt:
                if excel_due_dt.weekday() == 5:
                    weekend_warnings.append(f"Due Date ({excel_due_str}) is Saturday ⚠️")
                elif excel_due_dt.weekday() == 6:
                    weekend_warnings.append(f"Due Date ({excel_due_str}) is Sunday ⚠️")

            warning_str = (
                f" | ⚠️ WEEKEND WARNING: {', '.join(weekend_warnings)}" if weekend_warnings else ""
            )

            if start_match and due_match:
                matched_count += 1
                print(
                    f"  ✅ Row {excel_row_num} | ID: {cid} | '{task_name[:40]}...': "
                    f"DATES MATCH (Start: {excel_start_str}, Due: {excel_due_str}){warning_str}"
                )
            else:
                mismatched_count += 1
                print(
                    f"  ❌ Row {excel_row_num} | ID: {cid} | '{task_name[:40]}...': "
                    f"DATE MISMATCH DETECTED{warning_str}"
                )
                if not start_match:
                    print(
                        f"     └ 📅 Start Date -> Excel: '{excel_start_str}' 🆚 ClickUp: '{cu_start_str}'"
                    )
                if not due_match:
                    print(
                        f"     └ 📅 Due Date   -> Excel: '{excel_due_str}' 🆚 ClickUp: '{cu_due_str}'"
                    )

        print(f"\n📊 Summary for List ID {list_id}:")
        print(f"   🟢 Matching Dates: {matched_count}")
        print(f"   🔴 Mismatched Dates: {mismatched_count}")
        print(f"   ⚪ Missing in ClickUp: {missing_in_clickup}")

        if idx < len(list_ids) and inter_list_delay > 0:
            time.sleep(inter_list_delay)


def verify_clickup_ids_service(
    list_ids: List[str],
    inter_list_delay: float = 1.5,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = DEFAULT_EXCEL_SHEET,
    config_file: Optional[str] = None,
) -> None:
    """
    Verifies that ClickUp IDs present in Excel Online exist in ClickUp.
    Silent for existing tasks; prints Row Number, ClickUp ID, CLICKUP TITLE ID, and DESCRIPCIÓN ACTIVIDAD for missing ones.
    """
    print(
        f"\n--- Mode: Verifying ClickUp IDs in Excel Online 🆚 ClickUp [{len(list_ids)} List(s)] ---"
    )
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
        title_id_col = None
        desc_actividad_col = None

        for col in excel_df.columns:
            clean_c = str(col).strip().upper()
            if clean_c == "CLICKUP ID":
                clickup_id_col = col
            elif clean_c == "CLICKUP TITLE ID":
                title_id_col = col
            elif clean_c in ["DESCRIPCIÓN ACTIVIDAD", "DESCRIPCION ACTIVIDAD"]:
                desc_actividad_col = col

        if not clickup_id_col:
            print(
                f"❌ 'CLICKUP ID' column not found in Excel sheet '{target_sheet}'. Skipping list."
            )
            continue

        excel_cids = [
            str(r.get(clickup_id_col, "")).strip()
            for _, r in excel_df.iterrows()
            if str(r.get(clickup_id_col, "")).strip().lower() not in {"", "nan"}
        ]
        clickup_task_map = clickup_repo.fetch_list_and_missing_tasks(list_id, excel_cids)

        missing_count = 0
        total_checked = 0

        for excel_idx, row in excel_df.iterrows():
            cid = str(row.get(clickup_id_col, "")).strip()
            if not cid or cid.lower() == "nan":
                continue

            total_checked += 1
            excel_row_num = excel_idx + 3

            if cid not in clickup_task_map:
                missing_count += 1
                title_id_val = str(row.get(title_id_col, "")).strip() if title_id_col else "N/A"
                desc_act_val = (
                    str(row.get(desc_actividad_col, "")).strip() if desc_actividad_col else "N/A"
                )
                print(
                    f"❌ NOT FOUND IN CLICKUP | Fila Excel: {excel_row_num} | "
                    f"ClickUp ID: {cid} | CLICKUP TITLE ID: {title_id_val} | "
                    f"DESCRIPCIÓN ACTIVIDAD: {desc_act_val}"
                )

        print(f"\n📊 Summary for List ID {list_id}:")
        print(
            f"   🟢 Verified & Existing in ClickUp: {total_checked - missing_count}/{total_checked}"
        )
        print(f"   🔴 Missing in ClickUp: {missing_count}")

        if idx < len(list_ids) and inter_list_delay > 0:
            time.sleep(inter_list_delay)
