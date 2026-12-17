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
from modules.xlsx_management.planner import build_task_removal_plan, parse_task_ids_arg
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
    clickup_repo: Optional[ClickUpRepository] = None,
) -> None:
    """
    Updates Excel Online rows matched by 'CLICKUP ID' with ClickUp task status,
    % avance, assignees, estimated hours, and tags.
    """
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

    # Recover any linked tasks moved to Sprints/other lists or archived so closed/finalizado tasks are never skipped
    tasks_by_id: Dict[str, Dict[str, Any]] = {
        str(t.get("id", "")).strip(): t for t in raw_tasks if str(t.get("id", "")).strip()
    }
    missing_linked_ids = [cid for cid in excel_map if cid not in tasks_by_id]
    if missing_linked_ids:
        cu_repo = clickup_repo or ClickUpRepository()
        for cid in missing_linked_ids:
            detail = cu_repo.get_task_details(cid)
            if detail and detail.get("id"):
                tasks_by_id[str(detail["id"]).strip()] = detail

    col_status = col_letters.get("ESTATUS")
    col_avance = (
        col_letters.get("% AVANCE") or col_letters.get("%AVANCE") or col_letters.get("AVANCE")
    )
    col_horas = col_letters.get("HORAS")
    col_resp = col_letters.get("RESPONSABLE")
    col_correo = col_letters.get("CORREO RESPONSABLE")
    col_tags = col_letters.get("TAGS")

    updated_count = 0
    for tid, (excel_row_index, current_row) in excel_map.items():
        task = tasks_by_id.get(tid)
        if not task:
            continue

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
                clickup_repo=clickup_repo,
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


def _resolve_single_excel_target(
    list_id: Optional[str] = None,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: Optional[str] = None,
    config_file: Optional[str] = None,
) -> Optional[Dict[str, str]]:
    """Resolves a single unambiguous Excel Online target from CLI args or list_config.json."""
    if drive_item_id:
        email = user_email
        if not email:
            mappings = load_list_mappings(config_file, active_only=False)
            match = next(
                (m for m in mappings if m.get("drive_item_id") == drive_item_id),
                mappings[0] if mappings else {},
            )
            email = match.get("user_email")
        return {
            "drive_item_id": drive_item_id,
            "user_email": email or "",
            "sheet_name": sheet_name or DEFAULT_EXCEL_SHEET,
            "label": f"Drive Item {drive_item_id}",
        }

    if list_id:
        cfg_map = get_config_mappings(config_file)
        cfg = cfg_map.get(str(list_id).strip())
        if not cfg or not cfg.get("drive_item_id"):
            print(f"❌ List ID '{list_id}' not found (or missing drive_item_id) in configuration.")
            return None
        return {
            "drive_item_id": cfg["drive_item_id"],
            "user_email": user_email or cfg.get("user_email", ""),
            "sheet_name": sheet_name or cfg.get("sheet_name") or DEFAULT_EXCEL_SHEET,
            "label": f"{cfg.get('excel_file_name') or cfg.get('list_name') or list_id} (List {list_id})",
        }

    active_mappings = load_list_mappings(config_file, active_only=True)
    if len(active_mappings) == 1:
        cfg = active_mappings[0]
        return {
            "drive_item_id": cfg.get("drive_item_id", ""),
            "user_email": user_email or cfg.get("user_email", ""),
            "sheet_name": sheet_name or cfg.get("sheet_name") or DEFAULT_EXCEL_SHEET,
            "label": f"{cfg.get('excel_file_name') or cfg.get('list_name') or cfg.get('list_id')}",
        }

    if len(active_mappings) > 1:
        print(
            "❌ Multiple active lists exist in list_config.json. "
            "Specify '--list-id' or '--drive-item-id' so tasks are removed from the intended Excel file:"
        )
        for item in active_mappings:
            print(
                f"   • --list-id {item.get('list_id')}  "
                f"({item.get('excel_file_name') or item.get('list_name') or 'Unnamed'})"
            )
        return None

    return {
        "drive_item_id": "",
        "user_email": user_email or "",
        "sheet_name": sheet_name or DEFAULT_EXCEL_SHEET,
        "label": "Default .env Excel target",
    }


def remove_excel_tasks_service(
    raw_task_ids: str,
    list_id: Optional[str] = None,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: Optional[str] = None,
    config_file: Optional[str] = None,
    dry_run: bool = False,
) -> None:
    """
    Removes task rows by Column 'ID' from Excel Online without breaking formulas/structure,
    bridges transitive dependencies ('-, '1, '13 15 16), and renumbers remaining IDs sequentially.
    """
    try:
        ids_to_remove = parse_task_ids_arg(raw_task_ids)
    except ValueError as err:
        print(f"❌ {err}")
        return

    target = _resolve_single_excel_target(
        list_id=list_id,
        drive_item_id=drive_item_id,
        user_email=user_email,
        sheet_name=sheet_name,
        config_file=config_file,
    )
    if not target:
        return

    target_sheet = target["sheet_name"]
    print(
        f"\n🗑️  Preparing to remove {len(ids_to_remove)} task ID(s) from: {target['label']} [Sheet: '{target_sheet}']"
    )

    ms_repo = MSGraphRepository(
        user_email=target["user_email"] or None,
        drive_item_id=target["drive_item_id"] or None,
    )

    try:
        excel_df = ms_repo.download_excel_dataframe(sheet_name=target_sheet)
    except Exception as err:
        print(f"❌ Failed to load Excel Online worksheet '{target_sheet}': {err}")
        return

    if excel_df.empty:
        print(f"⚠️ Excel sheet '{target_sheet}' is empty.")
        return

    id_col_name = None
    id_col_letter = None
    dep_col_name = None
    dep_col_letter = None

    for idx_col, col in enumerate(excel_df.columns, start=1):
        clean_c = str(col).strip().upper()
        if clean_c == "ID" and id_col_name is None:
            id_col_name = col
            id_col_letter = col_index_to_letter(idx_col)
        elif clean_c in {"DEPENDENCIAS", "DEPENDENCIA"} and dep_col_name is None:
            dep_col_name = col
            dep_col_letter = col_index_to_letter(idx_col)

    if not id_col_name or not id_col_letter or not dep_col_name or not dep_col_letter:
        print("❌ Required columns 'ID' and/or 'DEPENDENCIAS' were not found in worksheet headers.")
        return

    try:
        plan = build_task_removal_plan(
            df=excel_df,
            ids_to_remove_list=ids_to_remove,
            id_col_letter=id_col_letter,
            dep_col_letter=dep_col_letter,
            id_col_name=id_col_name,
            dep_col_name=dep_col_name,
        )
    except ValueError as err:
        print(f"❌ Aborted before modifying Excel: {err}")
        return

    print(f"\n📋 Tasks scheduled for removal ({len(plan.removed_tasks)}):")
    for rm in plan.removed_tasks:
        cu_note = f" | ClickUp ID: {rm.clickup_id}" if rm.clickup_id else ""
        print(f"   • ID {rm.old_id:<4} (Excel Row {rm.excel_row:<4}) -> {rm.title}{cu_note}")

    print(
        f"\n🔗 Dependency & ID renumbering summary:\n"
        f"   • Surviving tasks: {plan.surviving_count} (renumbered sequentially 1..{plan.surviving_count})\n"
        f"   • IDs shifted:     {plan.renumbered_count}\n"
        f"   • Dependencies updated: {len(plan.bridged_changes)}"
    )
    for chg in plan.bridged_changes[:15]:
        print(
            f"     └ Task {chg.old_id} ➡️ {chg.new_id}: "
            f"DEPENDENCIAS {chg.old_deps_formatted} ➡️ {chg.new_deps_formatted}"
        )
    if len(plan.bridged_changes) > 15:
        print(f"     └ ... and {len(plan.bridged_changes) - 15} more updated dependency row(s).")

    if dry_run:
        print("\n🧪 DRY RUN complete: No rows or cells were modified in Excel Online.")
        return

    ms_repo.open_workbook_session(persist_changes=True)
    try:
        print(
            "\n🚀 Step 1/2: Deleting Excel rows bottom-to-top (preserving sheet structure & formulas)..."
        )
        for start_row, end_row in plan.delete_row_ranges_desc:
            label = f"Row {start_row}" if start_row == end_row else f"Rows {start_row}:{end_row}"
            if not ms_repo.delete_excel_row_range(start_row, end_row, sheet_name=target_sheet):
                raise RuntimeError(
                    f"Failed deleting {label}. Stopping immediately to prevent row-offset misalignment."
                )
            print(f"   ✅ Deleted {label} (shift Up)")

        print("🚀 Step 2/2: Updating sequential IDs and formatted DEPENDENCIAS...")
        for patch in plan.range_patches:
            id_start = f"{plan.id_col_letter}{patch.start_row}"
            id_end = f"{plan.id_col_letter}{patch.end_row}"
            if not ms_repo.update_excel_range(
                id_start, id_end, patch.id_values, sheet_name=target_sheet
            ):
                raise RuntimeError(f"Failed updating ID range {id_start}:{id_end}.")

            dep_start = f"{plan.dep_col_letter}{patch.start_row}"
            dep_end = f"{plan.dep_col_letter}{patch.end_row}"
            if not ms_repo.update_excel_range(
                dep_start, dep_end, patch.dep_values, sheet_name=target_sheet
            ):
                raise RuntimeError(f"Failed updating DEPENDENCIAS range {dep_start}:{dep_end}.")

            print(
                f"   ✅ Updated IDs ({id_start}:{id_end}) and DEPENDENCIAS ({dep_start}:{dep_end})"
            )

        print(
            f"\n✨ Successfully removed {len(plan.removed_tasks)} task(s) and renumbered "
            f"1..{plan.surviving_count} without breaking workbook structure."
        )
    except Exception as err:
        print(f"\n❌ Execution error during Excel update: {err}")
    finally:
        ms_repo.close_workbook_session()
