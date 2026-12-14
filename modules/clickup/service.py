"""
Business logic for ClickUp list management and activity extraction.
"""

import json
import time
from typing import Any, Dict, List, Optional

from modules.clickup.repository import ClickUpRepository
from modules.config import load_list_mappings, resolve_config_path
from modules.constants import DEFAULT_EXCEL_SHEET
from modules.error_messages import ERR_MISSING_LIST_LOCATION


def create_clickup_list_service(
    name: str,
    folder_id: Optional[str] = None,
    space_id: Optional[str] = None,
    content: Optional[str] = None,
    save_to_config: bool = False,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    excel_file_name: Optional[str] = None,
    sheet_name: str = DEFAULT_EXCEL_SHEET,
    config_file: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Creates a new List in ClickUp and optionally persists its metadata to list_config.json."""
    print(f"\n--- Mode: Create New ClickUp List ('{name}') ---")
    if not folder_id and not space_id:
        print(f"❌ Error: {ERR_MISSING_LIST_LOCATION}")
        return None

    clickup_repo = ClickUpRepository()
    location_desc = f"Folder ID '{folder_id}'" if folder_id else f"Space ID '{space_id}'"
    print(f"📌 Location: {location_desc}")
    print(f"📝 List Name: '{name}'")

    res = clickup_repo.create_list(
        name=name,
        folder_id=folder_id,
        space_id=space_id,
        content=content,
    )

    if not res or "id" not in res:
        print(f"❌ Failed to create ClickUp list '{name}'.")
        return None

    new_list_id = res.get("id")
    list_name = res.get("name", name)
    print("\n✅ Successfully created ClickUp List!")
    print(f"   • List Name: {list_name}")
    print(f"   • List ID:   {new_list_id}")

    if save_to_config:
        resolved_cfg_path = resolve_config_path(config_file)
        print(f"\n💾 Saving new list configuration to '{resolved_cfg_path}'...")

        raw_items = load_list_mappings(resolved_cfg_path, active_only=False)
        new_entry = {
            "list_id": str(new_list_id),
            "list_name": list_name,
            "drive_item_id": drive_item_id or "",
            "user_email": user_email or "",
            "excel_file_name": excel_file_name or "",
            "sheet_name": sheet_name,
            "is_active": True,
        }

        existing_idx = next(
            (i for i, item in enumerate(raw_items) if str(item.get("list_id")) == str(new_list_id)),
            None,
        )
        if existing_idx is not None:
            raw_items[existing_idx] = new_entry
        else:
            raw_items.append(new_entry)

        try:
            with open(resolved_cfg_path, "w", encoding="utf-8") as f:
                json.dump(raw_items, f, indent=2, ensure_ascii=False)
            print(f"✅ Configuration updated in '{resolved_cfg_path}'.")
        except Exception as e:
            print(f"⚠️ Could not save entry to config file: {e}")

    return res


def fetch_activities_service(
    list_ids: List[str],
    sync_bq: bool = False,
    inter_list_delay: float = 1.5,
) -> Dict[str, List[Dict[str, Any]]]:
    """Extracts activities from ClickUp lists and optionally syncs them into BigQuery."""
    print(f"\n--- Mode: Activity Extraction ({len(list_ids)} List(s)) ---")
    clickup_repo = ClickUpRepository()

    bq_repo = None
    if sync_bq:
        from modules.bigquery_sync.repository import BigQueryRepository

        bq_repo = BigQueryRepository()

    results: Dict[str, List[Dict[str, Any]]] = {}

    for idx, list_id in enumerate(list_ids, start=1):
        print("\n----------------------------------------------------------------------")
        print(f"📌 [{idx}/{len(list_ids)}] Processing List ID: {list_id}")
        print("----------------------------------------------------------------------")

        raw_tasks = clickup_repo.get_tasks_in_list(list_id)
        if not raw_tasks:
            print(f"⚠️ No tasks found or failed to fetch tasks for list {list_id}.")
            continue

        structured_data = clickup_repo.display_and_parse_activities(
            raw_tasks, max_comments=3, comment_delay=0.1
        )
        results[list_id] = structured_data

        if sync_bq and bq_repo and structured_data:
            table_name = clickup_repo.get_table_name_for_list(list_id)
            print(f"\n🚀 Syncing list {list_id} with BigQuery Table '{table_name}'...")
            bq_repo.sync_activities(
                table_name=table_name, activities=structured_data, list_id=list_id
            )

        if idx < len(list_ids) and inter_list_delay > 0:
            print(f"⏱️ Sleeping for {inter_list_delay:.1f} seconds to respect API rate limits...")
            time.sleep(inter_list_delay)

    print(f"\n✅ Processing completed for all {len(list_ids)} list(s).")
    return results
