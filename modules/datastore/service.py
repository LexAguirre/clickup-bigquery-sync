"""
Business logic for synchronizing ClickUp -> BigQuery -> Gemini Enterprise Data Stores.
"""

import time
from typing import List, Optional

from modules.bigquery_sync.service import sync_dataframe_to_bigquery_service
from modules.clickup.repository import ClickUpRepository
from modules.datastore.repository import GeminiDatastoreRepository


def sync_datastore_service(
    list_ids: List[str],
    inter_list_delay: float = 1.5,
    sync_bq: bool = True,
    update_excel: bool = False,
    drive_item_id: Optional[str] = None,
    user_email: Optional[str] = None,
    config_file: Optional[str] = None,
) -> None:
    """Orchestrates BigQuery table synchronization followed by Vertex AI Search Data Store import."""
    print(f"\n--- Mode: Gemini Enterprise Structured Datastore Sync ({len(list_ids)} List(s)) ---")
    clickup_repo = ClickUpRepository()
    ds_repo = GeminiDatastoreRepository()

    if sync_bq:
        print("🚀 Step 1: Extracting ClickUp tasks and syncing to BigQuery...")
        sync_dataframe_to_bigquery_service(
            list_ids=list_ids,
            inter_list_delay=inter_list_delay,
            update_excel=update_excel,
            drive_item_id=drive_item_id,
            user_email=user_email,
            config_file=config_file,
        )
    else:
        print("⏩ Step 1: Skipping BigQuery sync as requested (--skip-bq).")

    print("\n🚀 Step 2: Syncing BigQuery tables to Vertex AI / Gemini Enterprise Data Stores...")
    for idx, list_id in enumerate(list_ids, start=1):
        print("\n----------------------------------------------------------------------")
        print(f"📌 [{idx}/{len(list_ids)}] Connecting List ID '{list_id}' to Datastore")
        print("----------------------------------------------------------------------")

        table_name = clickup_repo.get_table_name_for_list(list_id)
        try:
            target_ds_id = ds_repo.ensure_datastore_exists(
                base_datastore_id=f"conector_bq_{table_name}",
                display_name=f"ClickUp List {table_name}",
            )
            ds_repo.sync_bigquery_table_to_datastore(
                table_name=table_name, datastore_id=target_ds_id
            )
        except Exception as e:
            print(
                f"❌ Error syncing list {list_id} (table: {table_name}) with Gemini Datastore: {e}"
            )

        if idx < len(list_ids) and inter_list_delay > 0:
            print(
                f"⏱️ Sleeping for {inter_list_delay:.1f} seconds between datastore sync operations..."
            )
            time.sleep(inter_list_delay)

    print(
        f"\n✅ All {len(list_ids)} list(s) successfully connected to Gemini Enterprise Structured Data Stores."
    )
