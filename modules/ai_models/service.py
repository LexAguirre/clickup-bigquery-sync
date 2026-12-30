"""
Business logic for AI-powered ClickUp story creation and updates driven by Excel Online.
"""

import time
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from modules.ai_models.repository import (
    DEFAULT_UPDATE_INSTRUCTION_FILE,
    GeminiStoryRepository,
)
from modules.clickup.repository import ClickUpRepository
from modules.config import load_list_mappings
from modules.constants import (
    DEFAULT_EXCEL_SHEET,
    EXTRA_TASK_SHEETS,
    STATUS_MAP_EXCEL_TO_CLICKUP,
)
from modules.error_messages import ERR_NO_ACTIVE_LISTS
from modules.forgejo.repository import ForgejoRepository
from modules.forgejo.service import (
    create_single_forgejo_issue_for_task,
    sync_updated_task_to_forgejo_issue,
)
from modules.forgejo.utils import resolve_target_forgejo_repo
from modules.utils import check_weekend_date, excel_date_to_clickup_ms
from modules.xlsx_management.repository import MSGraphRepository
from modules.xlsx_management.utils import (
    clean_row_str,
    col_index_to_letter,
    excel_hours_to_clickup_ms,
    normalize_excel_id_str,
    parse_dependency_ids_from_cell,
    parse_multiple_assignees,
    parse_priority_val,
    parse_tags_list,
)


def create_tasks_from_excel_service(
    list_id: Optional[str] = None,
    execution_limit: int = 30,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = DEFAULT_EXCEL_SHEET,
    instruction_path: Optional[str] = None,
    model_name: Optional[str] = None,
    config_file: Optional[str] = None,
    no_ai: bool = False,
    create_forgejo_issues: bool = True,
) -> None:
    """
    Reads unlinked rows from Excel Online, generates task descriptions via Gemini AI (unless --no-ai),
    creates ClickUp tasks, writes CLICKUP ID back to Excel, and resolves deferred dependencies.
    """
    config_data = load_list_mappings(config_file, active_only=True)

    if list_id:
        target = next((c for c in config_data if str(c.get("list_id")) == str(list_id)), None)
        if target:
            targets = [target]
        else:
            targets = [
                {
                    "list_id": list_id,
                    "drive_item_id": drive_item_id,
                    "user_email": user_email,
                    "sheet_name": sheet_name,
                }
            ]
    elif config_data:
        targets = config_data
    else:
        print(f"❌ Error: {ERR_NO_ACTIVE_LISTS}")
        return

    print(f"\n--- Mode: Creating Tasks Excel ➡️ ClickUp ({len(targets)} List(s)) ---")

    clickup_repo = ClickUpRepository()
    fg_repo = ForgejoRepository() if create_forgejo_issues else None
    fg_issues_cache = {} if create_forgejo_issues else None
    fg_collab_cache = {} if create_forgejo_issues else None
    story_gen = (
        None
        if no_ai
        else GeminiStoryRepository(instruction_path=instruction_path, model=model_name)
    )
    if story_gen:
        story_gen.start_chat()

    total_created_across_lists = 0

    for idx, target in enumerate(targets, start=1):
        target_list_id = target.get("list_id")
        target_drive_id = target.get("drive_item_id") or drive_item_id
        target_email = target.get("user_email") or user_email
        target_sheet = target.get("sheet_name") or sheet_name

        print("\n======================================================================")
        print(f"📌 [{idx}/{len(targets)}] Processing List ID: {target_list_id}")
        print("======================================================================")

        ms_repo = MSGraphRepository(user_email=target_email, drive_item_id=target_drive_id)

        try:
            df_raw = ms_repo.download_excel_dataframe(sheet_name=target_sheet)
        except Exception as e:
            print(f"❌ Failed to download Excel dataframe for list {target_list_id}: {e}")
            continue

        if df_raw.empty:
            print(f"⚠️ Excel sheet '{target_sheet}' is empty.")
            continue

        clickup_col_idx = None
        clickup_col_name = "CLICKUP ID"
        for col_i, col in enumerate(df_raw.columns, start=1):
            if str(col).strip().upper() == "CLICKUP ID":
                clickup_col_idx = col_i
                clickup_col_name = col
                break

        if clickup_col_idx:
            clickup_col_letter = col_index_to_letter(clickup_col_idx)
        else:
            df_raw["CLICKUP ID"] = ""
            clickup_col_letter = "AF"

        df_raw[clickup_col_name] = df_raw[clickup_col_name].astype(object).fillna("")

        id_map_excel_to_clickup = {}
        for _, row in df_raw.iterrows():
            excel_id = str(row.get("ID", "")).strip()
            c_id = str(row.get(clickup_col_name, "")).strip()
            if excel_id and c_id and c_id.lower() != "nan":
                id_map_excel_to_clickup[excel_id] = c_id

        print(
            f"📋 Linked tasks discovered from previous executions: {len(id_map_excel_to_clickup)}"
        )

        processed_count = 0
        deferred_dependencies = []

        for index, row in df_raw.iterrows():
            current_excel_id = str(row.get("ID", "")).strip()
            existing_clickup_id = str(row.get(clickup_col_name, "")).strip()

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
                    if pd.notna(comments_val)
                    and str(comments_val).strip().lower() not in ["nan", ""]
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

            assignee_ids = parse_multiple_assignees(row, clickup_repo)
            final_tags = parse_tags_list(row)
            priority_clickup = parse_priority_val(row)

            excel_status = str(row.get("ESTATUS", "")).strip().upper()
            clickup_status = STATUS_MAP_EXCEL_TO_CLICKUP.get(excel_status, "pendiente")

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
            if start_ms:
                payload["start_date"] = start_ms
            if due_ms:
                payload["due_date"] = due_ms

            print(f"📤 Creating ClickUp task: '{task_name}'...")
            response = clickup_repo.create_task(target_list_id, payload)

            if response and response.status_code in [200, 201]:
                new_task_id = response.json().get("id")
                excel_row_index = index + 3

                success = ms_repo.update_excel_cell(
                    excel_row_index, clickup_col_letter, new_task_id, sheet_name=target_sheet
                )
                if current_excel_id:
                    id_map_excel_to_clickup[current_excel_id] = new_task_id

                dep_raw = row.get("DEPENDENCIAS", "")
                dependency_excel_ids = parse_dependency_ids_from_cell(dep_raw)

                if dependency_excel_ids:
                    print(
                        f"  🔗 Processing dependencies for Excel ID {current_excel_id}: {dependency_excel_ids}"
                    )
                    for dep_excel_id in dependency_excel_ids:
                        blocking_clickup_id = id_map_excel_to_clickup.get(dep_excel_id)
                        if blocking_clickup_id:
                            clickup_repo.create_dependency(
                                blocked_task_id=new_task_id,
                                blocking_task_id=blocking_clickup_id,
                            )
                        else:
                            deferred_dependencies.append(
                                {
                                    "blocked_task_id": new_task_id,
                                    "dep_excel_id": dep_excel_id,
                                }
                            )

                if success:
                    print(
                        f"✅ ClickUp ID {new_task_id} saved to Excel row {excel_row_index} "
                        f"(Column {clickup_col_letter}, Excel ID: {current_excel_id})"
                    )
                else:
                    print(
                        f"⚠️ Task created, but failed to write ClickUp ID {new_task_id} "
                        f"back to Excel row {excel_row_index} (Column {clickup_col_letter})"
                    )

                if create_forgejo_issues and fg_repo is not None and target.get("forgejo_repos"):
                    created_task_json = response.json()
                    try:
                        create_single_forgejo_issue_for_task(
                            fg_repo=fg_repo,
                            cu_repo=clickup_repo,
                            list_cfg=target,
                            task_id=new_task_id,
                            task_name=task_name,
                            markdown_description=task_description,
                            tags_or_areas=[area_str, *final_tags],
                            clickup_assignees=created_task_json.get("assignees") or [],
                            due_date_ms=due_ms,
                            issues_cache=fg_issues_cache,
                            collab_cache=fg_collab_cache,
                        )
                    except (ValueError, PermissionError, RuntimeError) as fg_err:
                        print(f"  ⚠️ Skipped Forgejo Issue creation: {fg_err}")
            else:
                error_msg = response.text if response else "No response returned"
                print(f"❌ Failed to create task '{task_name}': {error_msg}")

            if processed_count >= execution_limit:
                print(
                    f"\n🛑 Reached execution limit of {execution_limit} runs for list {target_list_id}."
                )
                break
            time.sleep(1)

        if deferred_dependencies:
            print(f"\n🔄 Resolving {len(deferred_dependencies)} pending deferred dependencies...")
            for item in deferred_dependencies:
                blocked_id = item["blocked_task_id"]
                dep_id = item["dep_excel_id"]
                blocking_clickup_id = id_map_excel_to_clickup.get(dep_id)

                if blocking_clickup_id:
                    clickup_repo.create_dependency(
                        blocked_task_id=blocked_id,
                        blocking_task_id=blocking_clickup_id,
                    )
                else:
                    print(
                        f"⚠️ Failed to link dependency: Excel ID {dep_id} does not have a mapped ClickUp ID."
                    )

        if idx < len(targets):
            time.sleep(1.5)

    if story_gen and total_created_across_lists > 0:
        story_gen.print_metrics_summary()
        story_gen.log_metrics_to_bigquery(process_name="create-tasks-from-excel")
    elif total_created_across_lists == 0:
        print("\nNo pending Excel tasks were found to process across any target lists.")


def update_tasks_from_excel_service(
    execution_limit: int = 5,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = DEFAULT_EXCEL_SHEET,
    instruction_path: Optional[str] = None,
    model_name: Optional[str] = None,
    config_file: Optional[str] = None,
    sync_forgejo_issues: bool = True,
) -> None:
    """
    Filters Excel rows where 'NEEDS UPDATE' == TRUE, fetches current ClickUp description,
    applies 'UPDATE PROMPT' + GCS media via Gemini AI, updates ClickUp (and its Forgejo Issue),
    and resets 'NEEDS UPDATE' to FALSE.
    """
    print("\n🚀 Starting update process: Excel ('NEEDS UPDATE') ➡️ ClickUp + Forgejo...")

    update_inst_path = instruction_path or DEFAULT_UPDATE_INSTRUCTION_FILE

    config_data = load_list_mappings(config_file, active_only=False)
    matched_cfg = {}
    if config_data:
        if drive_item_id:
            matched_cfg = next(
                (c for c in config_data if c.get("drive_item_id") == drive_item_id),
                config_data[0],
            )
        else:
            matched_cfg = next((c for c in config_data if c.get("is_active")), config_data[0])
        drive_item_id = drive_item_id or matched_cfg.get("drive_item_id")
        user_email = user_email or matched_cfg.get("user_email")
        sheet_name = sheet_name or matched_cfg.get("sheet_name", DEFAULT_EXCEL_SHEET)

    ms_repo = MSGraphRepository(user_email=user_email, drive_item_id=drive_item_id)
    clickup_repo = ClickUpRepository()
    fg_repo = ForgejoRepository() if sync_forgejo_issues else None
    fg_issues_cache = {} if sync_forgejo_issues else None
    fg_collab_cache = {} if sync_forgejo_issues else None
    story_gen = GeminiStoryRepository(instruction_path=update_inst_path, model=model_name)
    story_gen.start_chat()

    loaded_sheets = ms_repo.download_workbook_sheets_with_offsets([sheet_name])
    if sheet_name not in loaded_sheets:
        print(f"⚠️ Worksheet '{sheet_name}' was not found in Excel Online workbook.")
        return
    df_raw, row_offset, actual_sheet_name = loaded_sheets[sheet_name]
    if df_raw.empty:
        print(f"⚠️ Excel sheet '{actual_sheet_name}' is empty.")
        return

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
        excel_row_num = index + row_offset
        needs_update_val = row.get(needs_update_col)
        clickup_id = str(row.get(clickup_id_col, "")).strip()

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
        print(
            f"\n📌 [{processed_count}] Processing update for Excel Row {excel_row_num} (ClickUp ID: {clickup_id})..."
        )

        task_details = clickup_repo.get_task_details(clickup_id)
        if not task_details:
            print(f"❌ Could not fetch ClickUp task details for ID '{clickup_id}'.")
            continue

        current_description = (
            task_details.get("text_content") or task_details.get("description") or ""
        )
        update_prompt = clean_row_str(row, update_prompt_col) if update_prompt_col else ""

        ai_content = [
            f"Here is the CURRENT task description in ClickUp:\n"
            f"```markdown\n{current_description}\n```\n\n"
            f"Here are the NEW UPDATE INSTRUCTIONS / PROMPT:\n"
            f"{update_prompt}\n\n"
            f"Please update and rewrite the task description according to the new requirements "
            f"while preserving the required Markdown structure."
        ]

        for media_col in ["LINK IMAGENES", "LINK TRANSCRIPCION", "LINK CODIGO"]:
            links = row.get(media_col, "")
            ai_content.extend(story_gen.prepare_multimedia_parts(links))

        print("🤖 Generating updated description with Gemini AI...")
        ai_response = story_gen.send_chat_message(ai_content)
        new_description = getattr(ai_response, "text", str(ai_response))

        print(f"📤 Updating ClickUp task '{clickup_id}' description...")
        if clickup_repo.update_task_description(clickup_id, new_description):
            updated_count += 1
            print(f"✅ ClickUp Task ID '{clickup_id}' description successfully updated.")

            if sync_forgejo_issues and fg_repo is not None and matched_cfg.get("forgejo_repos"):
                area_val = clean_row_str(row, "ÁREA")
                row_tags = parse_tags_list(row)
                cu_tags = [str(tg.get("name") or "") for tg in (task_details.get("tags") or [])]
                try:
                    sync_updated_task_to_forgejo_issue(
                        fg_repo=fg_repo,
                        cu_repo=clickup_repo,
                        list_cfg=matched_cfg,
                        task_id=clickup_id,
                        task_name=str(task_details.get("name") or "").strip(),
                        new_markdown_description=new_description,
                        tags_or_areas=[area_val, *row_tags, *cu_tags],
                        clickup_assignees=task_details.get("assignees") or [],
                        due_date_ms=task_details.get("due_date"),
                        issues_cache=fg_issues_cache,
                        collab_cache=fg_collab_cache,
                    )
                except (ValueError, PermissionError, RuntimeError) as fg_err:
                    print(f"  └ ⚠️ Skipped Forgejo Issue update: {fg_err}")

            needs_update_col_idx = list(df_raw.columns).index(needs_update_col) + 1
            col_letter = col_index_to_letter(needs_update_col_idx)
            if ms_repo.update_excel_cell(
                excel_row_num, col_letter, False, sheet_name=actual_sheet_name
            ):
                print(
                    f"  └ 🟩 Excel Row {excel_row_num} '{needs_update_col}' (Col {col_letter}) status updated: TRUE ➡️ FALSE"
                )
            else:
                print(
                    f"  └ ⚠️ Could not update Excel Row {excel_row_num} '{needs_update_col}' (Col {col_letter}) cell."
                )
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


def _find_first_matching_col(df: pd.DataFrame, candidates: Tuple[str, ...]) -> Optional[str]:
    """Finds the first column in `df` whose uppercase name matches one of `candidates`."""
    by_upper = {str(c).strip().upper(): str(c) for c in df.columns}
    for cand in candidates:
        if cand.upper() in by_upper:
            return by_upper[cand.upper()]
    return None


def _build_tareas_reference_map(df_tareas: pd.DataFrame) -> Dict[str, Tuple[str, str]]:
    """
    Maps normalized Excel ID from the main 'Tareas' sheet to `(clickup_id, task_title)`
    so `TAREA_DEPENDENCIA` in 'Secundarias' / 'Tickets' can link ClickUp dependencies.
    """
    if df_tareas.empty:
        return {}

    id_col = _find_first_matching_col(df_tareas, ("ID",))
    cu_col = _find_first_matching_col(df_tareas, ("CLICKUP ID",))
    act_col = _find_first_matching_col(
        df_tareas,
        ("DESCRIPCIÓN ACTIVIDAD", "DESCRIPCION ACTIVIDAD", "TITULO ACTIVIDAD", "TÍTULO ACTIVIDAD"),
    )
    title_id_col = _find_first_matching_col(df_tareas, ("CLICKUP TITLE ID",))
    if not id_col:
        return {}

    ref_map: Dict[str, Tuple[str, str]] = {}
    for _, row in df_tareas.iterrows():
        norm_id = normalize_excel_id_str(row.get(id_col))
        if not norm_id:
            continue
        cu_id = clean_row_str(row, cu_col) if cu_col else ""
        act_txt = clean_row_str(row, act_col) if act_col else ""
        code_txt = clean_row_str(row, title_id_col) if title_id_col else ""
        full_title = f"{code_txt} - {act_txt}" if code_txt and act_txt else (act_txt or code_txt)
        ref_map[norm_id] = (cu_id, full_title)
    return ref_map


def create_extra_tasks_from_excel_service(
    list_id: Optional[str] = None,
    sheets: Optional[List[str]] = None,
    execution_limit: int = 10,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    base_sheet_name: str = DEFAULT_EXCEL_SHEET,
    instruction_path: Optional[str] = None,
    model_name: Optional[str] = None,
    config_file: Optional[str] = None,
    no_ai: bool = False,
    create_forgejo_issues: bool = True,
    dry_run: bool = False,
) -> None:
    """
    Processes 'Secundarias' and 'Tickets' worksheets: generates user stories with Gemini AI,
    creates tasks in ClickUp, links `TAREA_DEPENDENCIA` against 'Tareas' (`depends_on`),
    writes `CLICKUP ID` back to the sheet, and creates the routed Forgejo Issue.
    """
    target_sheets = [s.strip() for s in (sheets or list(EXTRA_TASK_SHEETS)) if s and s.strip()]
    all_mappings = load_list_mappings(config_file, active_only=False)
    active_mappings = load_list_mappings(config_file, active_only=True)

    if list_id:
        matched = next((c for c in all_mappings if str(c.get("list_id")) == str(list_id)), None)
        targets = (
            [matched]
            if matched
            else [
                {
                    "list_id": list_id,
                    "drive_item_id": drive_item_id,
                    "user_email": user_email,
                    "sheet_name": base_sheet_name,
                }
            ]
        )
    elif active_mappings:
        targets = active_mappings
    else:
        print(f"❌ Error: {ERR_NO_ACTIVE_LISTS}")
        return

    mode_tag = " [DRY RUN]" if dry_run else ""
    print(
        f"\n--- Mode: Creating Extra Tasks ({', '.join(target_sheets)}) ➡️ ClickUp + Forgejo{mode_tag} "
        f"[{len(targets)} List(s)] ---"
    )

    clickup_repo = ClickUpRepository()
    fg_repo = ForgejoRepository() if (create_forgejo_issues and not dry_run) else None
    fg_issues_cache: Optional[Dict[str, List[Dict[str, Any]]]] = (
        {} if create_forgejo_issues else None
    )
    fg_collab_cache: Optional[Dict[str, List[Dict[str, Any]]]] = (
        {} if create_forgejo_issues else None
    )
    story_gen: Optional[GeminiStoryRepository] = None

    total_created_across_lists = 0

    for idx, target in enumerate(targets, start=1):
        target_list_id = str(target.get("list_id") or "").strip()
        target_drive_id = target.get("drive_item_id") or drive_item_id
        target_email = target.get("user_email") or user_email
        tareas_sheet = target.get("sheet_name") or base_sheet_name

        print("\n======================================================================")
        print(
            f"📌 [{idx}/{len(targets)}] Processing List '{target.get('list_name') or target_list_id}' ({target_list_id})"
        )
        print("======================================================================")

        ms_repo = MSGraphRepository(user_email=target_email, drive_item_id=target_drive_id)
        requested_names = [tareas_sheet, *[s for s in target_sheets if s != tareas_sheet]]

        try:
            workbook_sheets = ms_repo.download_workbook_sheets_with_offsets(requested_names)
        except Exception as err:
            print(f"❌ Failed to download workbook for list {target_list_id}: {err}")
            continue

        tareas_tuple = workbook_sheets.get(tareas_sheet)
        tareas_ref_map: Dict[str, Tuple[str, str]] = (
            _build_tareas_reference_map(tareas_tuple[0]) if tareas_tuple else {}
        )
        linked_in_tareas = sum(1 for cid, _ in tareas_ref_map.values() if cid)
        print(
            f"📋 Loaded reference sheet '{tareas_sheet}': {len(tareas_ref_map)} row ID(s) "
            f"({linked_in_tareas} with CLICKUP ID)."
        )

        list_processed = 0

        for req_sheet in target_sheets:
            if list_processed >= execution_limit:
                break

            if req_sheet not in workbook_sheets:
                print(f"⚠️ Sheet '{req_sheet}' not found in workbook. Skipping sheet.")
                continue

            df_sheet, row_offset, actual_sheet = workbook_sheets[req_sheet]
            if df_sheet.empty:
                print(f"⚠️ Sheet '{actual_sheet}' is empty. Skipping.")
                continue

            activity_col = _find_first_matching_col(
                df_sheet,
                (
                    "TITULO ACTIVIDAD",
                    "TÍTULO ACTIVIDAD",
                    "DESCRIPCIÓN ACTIVIDAD",
                    "DESCRIPCION ACTIVIDAD",
                ),
            )
            if not activity_col:
                print(
                    f"❌ Sheet '{actual_sheet}' is missing 'TITULO ACTIVIDAD' / 'DESCRIPCIÓN ACTIVIDAD'."
                )
                continue

            clickup_col_name = _find_first_matching_col(df_sheet, ("CLICKUP ID",))
            if clickup_col_name:
                clickup_col_idx = list(df_sheet.columns).index(clickup_col_name) + 1
                clickup_col_letter = col_index_to_letter(clickup_col_idx)
            else:
                clickup_col_name = "CLICKUP ID"
                df_sheet[clickup_col_name] = ""
                clickup_col_letter = col_index_to_letter(len(df_sheet.columns))

            dep_col = _find_first_matching_col(
                df_sheet, ("TAREA_DEPENDENCIA", "TAREA DEPENDENCIA", "DEPENDENCIAS")
            )
            prompt_col = _find_first_matching_col(df_sheet, ("PROMPT",))
            comentarios_col = _find_first_matching_col(df_sheet, ("COMENTARIOS",))

            print(
                f"\n📄 Scanning sheet '{actual_sheet}' "
                f"(first data row = Excel Row {row_offset}, CLICKUP ID col = {clickup_col_letter})..."
            )

            sheet_candidates_found = 0

            for row_idx, row in df_sheet.iterrows():
                if list_processed >= execution_limit:
                    print(
                        f"\n🛑 Reached limit of {execution_limit} task(s) for list {target_list_id}."
                    )
                    break

                existing_clickup_id = clean_row_str(row, clickup_col_name)
                if existing_clickup_id:
                    continue

                activity_str = clean_row_str(row, activity_col)
                if not activity_str:
                    # Skip pre-filled empty template rows that have no activity title yet
                    continue

                sheet_candidates_found += 1
                list_processed += 1
                excel_row_num = row_idx + row_offset
                row_excel_id = normalize_excel_id_str(row.get("ID"))

                area_str = clean_row_str(row, "ÁREA")
                empresa_str = clean_row_str(row, "EMPRESA")
                tags_str = clean_row_str(row, "TAGS")
                final_tags = parse_tags_list(row)
                title_id_str = clean_row_str(row, "CLICKUP TITLE ID")
                task_name = f"{title_id_str} - {activity_str}" if title_id_str else activity_str

                prompt_parts: List[str] = []
                if prompt_col:
                    p_val = clean_row_str(row, prompt_col)
                    if p_val:
                        prompt_parts.append(p_val)
                if comentarios_col and comentarios_col != prompt_col:
                    c_val = clean_row_str(row, comentarios_col)
                    if c_val:
                        prompt_parts.append(c_val)
                extra_prompt_text = " | ".join(prompt_parts)

                dep_tareas_ids = parse_dependency_ids_from_cell(row.get(dep_col)) if dep_col else []
                resolved_deps: List[Tuple[str, str, str]] = []
                missing_deps: List[str] = []
                for dep_tid in dep_tareas_ids:
                    if dep_tid in tareas_ref_map and tareas_ref_map[dep_tid][0]:
                        resolved_deps.append(
                            (dep_tid, tareas_ref_map[dep_tid][0], tareas_ref_map[dep_tid][1])
                        )
                    else:
                        missing_deps.append(dep_tid)

                default_cu_status = (
                    "tickets" if actual_sheet.strip().lower() == "tickets" else "pendiente"
                )
                excel_status = clean_row_str(row, "ESTATUS").upper()
                clickup_status = (
                    STATUS_MAP_EXCEL_TO_CLICKUP.get(excel_status, default_cu_status)
                    if excel_status
                    else default_cu_status
                )

                start_raw = row.get("INICIO ACT")
                due_raw = row.get("FIN ACT")
                if start_raw is not None:
                    check_weekend_date(
                        start_raw, f"[{actual_sheet} Fila {excel_row_num}] INICIO ACT"
                    )
                if due_raw is not None:
                    check_weekend_date(due_raw, f"[{actual_sheet} Fila {excel_row_num}] FIN ACT")
                start_ms = excel_date_to_clickup_ms(start_raw)
                due_ms = excel_date_to_clickup_ms(due_raw)
                time_ms = excel_hours_to_clickup_ms(row.get("HORAS"))

                target_fg_repo = (
                    resolve_target_forgejo_repo([area_str, *final_tags], task_name, target)
                    if create_forgejo_issues and target.get("forgejo_repos")
                    else None
                )

                if dry_run:
                    emails_preview = clean_row_str(row, "CORREO RESPONSABLE") or "Unassigned"
                    deps_preview = (
                        ", ".join(f"Tareas#{d_id}->{cu_id}" for d_id, cu_id, _ in resolved_deps)
                        if resolved_deps
                        else "None"
                    )
                    print(
                        f"   🧪 [DRY RUN] [{actual_sheet} | Row {excel_row_num} | ID {row_excel_id or '?'}] "
                        f"'{task_name[:68]}'\n"
                        f"      ├─ ClickUp: status='{clickup_status}' | assignees='{emails_preview}' | "
                        f"write CLICKUP ID -> {clickup_col_letter}{excel_row_num}\n"
                        f"      ├─ Dependency (Tareas): {deps_preview}"
                        + (f" (⚠️ unresolved Tareas IDs: {missing_deps})" if missing_deps else "")
                        + f"\n      └─ Forgejo Repo: {target_fg_repo or 'Omitted (non-code area / disabled)'}"
                    )
                    continue

                if no_ai:
                    body_lines = [activity_str]
                    if extra_prompt_text:
                        body_lines.append(f"\n**Contexto / Prompt:** {extra_prompt_text}")
                    body_lines.append("\n*Nota: Creado sin IA para pruebas*")
                    task_description = "\n".join(body_lines)
                else:
                    if story_gen is None:
                        story_gen = GeminiStoryRepository(
                            instruction_path=instruction_path, model=model_name
                        )
                        story_gen.start_chat()

                    company_ctx = f", Company: {empresa_str}" if empresa_str else ""
                    tags_ctx = f", Associated Tags: {tags_str}" if tags_str else ""
                    prompt_ctx = (
                        f", Specific instructions / context: {extra_prompt_text}"
                        if extra_prompt_text
                        else ""
                    )
                    parent_titles = [t_title for _, _, t_title in resolved_deps if t_title]
                    dep_ctx = (
                        f", Related predecessor task(s) in project plan: {'; '.join(parent_titles)}"
                        if parent_titles
                        else ""
                    )

                    ai_prompt = (
                        f"I now need a ticket for {area_str or 'General'}{company_ctx} "
                        f"(Sheet category: {actual_sheet}) where the following task is performed: "
                        f"{activity_str}{prompt_ctx}{dep_ctx}{tags_ctx}. "
                        f"The response you deliver must be unique since this is not a conversation; "
                        f"it must not contain an introduction or conclusion to the message."
                    )
                    ai_content: List[Any] = [ai_prompt]
                    for media_column in ["LINK IMAGENES", "LINK TRANSCRIPCION", "LINK CODIGO"]:
                        links = row.get(media_column, "")
                        ai_content.extend(story_gen.prepare_multimedia_parts(links))

                    print(
                        f"\n🤖 [{actual_sheet} Row {excel_row_num}] Generating description with Gemini AI..."
                    )
                    ai_response = story_gen.send_chat_message(ai_content)
                    task_description = getattr(ai_response, "text", str(ai_response))

                assignee_ids = parse_multiple_assignees(row, clickup_repo)
                priority_clickup = parse_priority_val(row)

                payload: Dict[str, Any] = {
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
                if time_ms:
                    payload["time_estimate"] = time_ms
                if start_ms:
                    payload["start_date"] = start_ms
                    payload["start_date_time"] = False
                if due_ms:
                    payload["due_date"] = due_ms
                    payload["due_date_time"] = False

                print(f"📤 Creating ClickUp task ({actual_sheet}): '{task_name}'...")
                response = clickup_repo.create_task(target_list_id, payload)

                if response and response.status_code in [200, 201]:
                    created_json = response.json()
                    new_task_id = created_json.get("id")
                    total_created_across_lists += 1

                    saved_ok = ms_repo.update_excel_cell(
                        excel_row_num,
                        clickup_col_letter,
                        new_task_id,
                        sheet_name=actual_sheet,
                    )
                    if saved_ok:
                        print(
                            f"✅ ClickUp ID {new_task_id} saved to '{actual_sheet}' Row {excel_row_num} "
                            f"(Col {clickup_col_letter}, ID: {row_excel_id})"
                        )
                    else:
                        print(
                            f"⚠️ Task created ({new_task_id}), but failed writing to "
                            f"'{actual_sheet}' {clickup_col_letter}{excel_row_num}"
                        )

                    for dep_tid, blocking_cu_id, _ in resolved_deps:
                        clickup_repo.create_dependency(
                            blocked_task_id=new_task_id,
                            blocking_task_id=blocking_cu_id,
                        )
                        print(
                            f"  🔗 Linked TAREA_DEPENDENCIA Tareas#{dep_tid} ({blocking_cu_id}) ➡️ {new_task_id}"
                        )

                    for missing_tid in missing_deps:
                        print(
                            f"  ⚠️ TAREA_DEPENDENCIA ID '{missing_tid}' in sheet '{tareas_sheet}' "
                            f"has no CLICKUP ID (or does not exist); dependency skipped."
                        )

                    if (
                        create_forgejo_issues
                        and fg_repo is not None
                        and target.get("forgejo_repos")
                    ):
                        try:
                            create_single_forgejo_issue_for_task(
                                fg_repo=fg_repo,
                                cu_repo=clickup_repo,
                                list_cfg=target,
                                task_id=new_task_id,
                                task_name=task_name,
                                markdown_description=task_description,
                                tags_or_areas=[area_str, *final_tags],
                                clickup_assignees=created_json.get("assignees") or [],
                                due_date_ms=due_ms,
                                issues_cache=fg_issues_cache,
                                collab_cache=fg_collab_cache,
                            )
                        except (ValueError, PermissionError, RuntimeError) as fg_err:
                            print(f"  ⚠️ Skipped Forgejo Issue creation: {fg_err}")
                else:
                    error_msg = response.text if response else "No response returned"
                    print(f"❌ Failed to create task '{task_name}': {error_msg}")

                time.sleep(1)

            if sheet_candidates_found == 0:
                print(f"   ℹ️ No pending unlinked activities with title found in '{actual_sheet}'.")

        if idx < len(targets) and not dry_run:
            time.sleep(1.5)

    if story_gen and total_created_across_lists > 0:
        story_gen.print_metrics_summary()
        story_gen.log_metrics_to_bigquery(process_name="create-extra-tasks")
    elif not dry_run and total_created_across_lists == 0:
        print("\nNo pending tasks were created across 'Secundarias' / 'Tickets'.")
