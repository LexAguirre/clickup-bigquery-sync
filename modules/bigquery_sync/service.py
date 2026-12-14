"""
Business logic for extracting ClickUp lists into Pandas DataFrames and syncing to BigQuery.
"""

import time
from typing import List, Optional

from modules.bigquery_sync.repository import BigQueryRepository
from modules.clickup.repository import ClickUpRepository
from modules.config import get_config_mappings
from modules.constants import DEFAULT_EXCEL_SHEET
from modules.xlsx_management.service import sync_clickup_list_to_excel


def sync_dataframe_to_bigquery_service(
    list_ids: List[str],
    inter_list_delay: float = 1.5,
    update_excel: bool = False,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    sheet_name: str = DEFAULT_EXCEL_SHEET,
    config_file: Optional[str] = None,
) -> None:
    """
    Extracts ClickUp activities, generates Pandas DataFrames, and merges them into BigQuery.
    Optionally syncs task progress and fields back into Excel Online.
    """
    print(f"\n--- Mode: DataFrame -> BigQuery Sync ({len(list_ids)} List(s)) ---")
    clickup_repo = ClickUpRepository()
    bq_repo = BigQueryRepository()
    cfg_map = get_config_mappings(config_file)

    for idx, list_id in enumerate(list_ids, start=1):
        print("\n----------------------------------------------------------------------")
        print(f"📌 [{idx}/{len(list_ids)}] Processing List ID: {list_id}")
        print("----------------------------------------------------------------------")

        raw_tasks = clickup_repo.get_tasks_in_list(list_id)
        if not raw_tasks:
            print(f"⚠️ No tasks found for list {list_id}.")
            continue

        structured_data = clickup_repo.display_and_parse_activities(
            raw_tasks, max_comments=3, comment_delay=0.1
        )

        if structured_data:
            table_name = clickup_repo.get_table_name_for_list(list_id)
            df = bq_repo.create_dataframe(structured_data)
            print(f"📊 DataFrame generated with {len(df)} rows and {len(df.columns)} columns.")

            bq_repo.sync_dataframe(table_name=table_name, df=df, list_id=list_id)

            if update_excel:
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
                    print(
                        f"⚠️ --update-excel requested but no drive_item_id configured for list {list_id}."
                    )

        if idx < len(list_ids) and inter_list_delay > 0:
            print(f"⏱️ Sleeping for {inter_list_delay:.1f} seconds to respect API rate limits...")
            time.sleep(inter_list_delay)

    print("\n✅ All DataFrames processed and synced successfully.")
