import os
import time
import random
import string
from typing import Optional, Dict, Any, List
from google.cloud import discoveryengine_v1 as discoveryengine
from google.api_core.exceptions import NotFound, AlreadyExists, FailedPrecondition, InvalidArgument
import google.auth

from src.config import GCP_PROJECT_ID, BIGQUERY_DATASET_ID, DATASTORE_LOCATION
from src.utils import sanitize_table_name

class GeminiDatastoreManager:
    """
    Handles creation, schema setup, and periodic BigQuery sync for 
    Vertex AI Search / Gemini Enterprise Structured Data Stores per table.
    Includes automated recovery for length limits (63 chars max) and purge soft-delete lockouts (FAILED_PRECONDITION).
    """

    def __init__(self, project_id: Optional[str] = GCP_PROJECT_ID, location: str = DATASTORE_LOCATION):
        self.location = location
        try:
            credentials, default_project = google.auth.default()
            self.project_id = project_id or default_project
            if not self.project_id:
                raise ValueError("GCP Project ID could not be resolved from ADC or environment variables.")
            
            self.client_options = {"api_endpoint": f"{self.location}-discoveryengine.googleapis.com"} if self.location != "global" else None
            self.ds_client = discoveryengine.DataStoreServiceClient(credentials=credentials, client_options=self.client_options)
            self.schema_client = discoveryengine.SchemaServiceClient(credentials=credentials, client_options=self.client_options)
            self.import_client = discoveryengine.DocumentServiceClient(credentials=credentials, client_options=self.client_options)
            
            print(f"🔐 Gemini Enterprise Datastore Manager initialized (Project: {self.project_id}, Location: {self.location}).")
        except Exception as e:
            print(f"❌ Failed to initialize Discovery Engine SDK: {e}")
            raise e

    def _truncate_and_format_datastore_id(self, raw_id: str, suffix: str = "") -> str:
        """
        Ensures dataStoreId conforms strictly to Google Cloud Vertex AI limits:
        - Maximum 63 characters total length.
        - Lowercase alphanumeric and underscores/hyphens.
        """
        clean_base = sanitize_table_name(raw_id).lower()
        
        # Calculate space reserved for suffix (e.g., _a1b2 or timestamp)
        max_base_length = 63 - len(suffix)
        trimmed_base = clean_base[:max_base_length].rstrip("_-")
        
        final_id = f"{trimmed_base}{suffix}"
        return final_id[:63]

    def ensure_datastore_exists(self, base_datastore_id: str, display_name: str) -> str:
        """
        Creates or retrieves a structured Data Store in Vertex AI Search / Gemini Enterprise.
        Automatically handles:
        1. 63-character limit truncation (INVALID_ARGUMENT).
        2. Soft-deleted Data Store purge locks (FAILED_PRECONDITION) by appending random suffixes.
        """
        parent = f"projects/{self.project_id}/locations/{self.location}/collections/default_collection"
        
        target_id = self._truncate_and_format_datastore_id(base_datastore_id)
        datastore_name = f"{parent}/dataStores/{target_id}"

        # 1. Check if Data Store already exists and is active
        try:
            ds = self.ds_client.get_data_store(name=datastore_name)
            print(f"✅ Gemini Datastore '{target_id}' exists and is ready.")
            return target_id
        except NotFound:
            pass  # Proceed to creation
        except Exception as e:
            print(f"⚠️ Notice checking Data Store '{target_id}': {e}")

        # 2. Attempt creation with fallback retries for soft-deleted purge lockouts (FAILED_PRECONDITION)
        attempts = 0
        max_attempts = 5
        current_id = target_id

        while attempts < max_attempts:
            attempts += 1
            print(f"✨ Creating Structured Gemini Datastore '{current_id}' (Attempt {attempts}/{max_attempts})...")
            
            datastore = discoveryengine.DataStore(
                display_name=display_name,
                industry_vertical=discoveryengine.IndustryVertical.GENERIC,
                solution_types=[discoveryengine.SolutionType.SOLUTION_TYPE_SEARCH],
                content_config=discoveryengine.DataStore.ContentConfig.NO_CONTENT,
            )
            request = discoveryengine.CreateDataStoreRequest(
                parent=parent,
                data_store=datastore,
                data_store_id=current_id,
            )

            try:
                operation = self.ds_client.create_data_store(request=request)
                operation.result()
                print(f"✅ Successfully created Gemini Datastore '{current_id}'.")
                return current_id
            except (FailedPrecondition, Exception) as e:
                err_msg = str(e)
                
                # Handling Scenario A: FAILED_PRECONDITION (Purge/Soft-Delete lockout state)
                if "FAILED_PRECONDITION" in err_msg or "soft-deleted" in err_msg.lower() or "purge" in err_msg.lower():
                    rand_suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
                    current_id = self._truncate_and_format_datastore_id(base_datastore_id, suffix=f"_{rand_suffix}")
                    print(f"⚠️ [FAILED_PRECONDITION] Original Data Store ID is in soft-deleted purge lock.")
                    print(f"🔄 Switching to dynamic ID with suffix: '{current_id}'")
                    continue
                
                # Handling Scenario B: INVALID_ARGUMENT (Length limit exceeded)
                elif "INVALID_ARGUMENT" in err_msg or "maximum length limit" in err_msg.lower() or "63" in err_msg:
                    current_id = self._truncate_and_format_datastore_id(base_datastore_id[:50])
                    print(f"⚠️ [INVALID_ARGUMENT] Data Store ID exceeded 63 characters.")
                    print(f"✂️ Truncated ID to valid length: '{current_id}'")
                    continue

                elif "already exists" in err_msg.lower() or "already_exists" in err_msg.lower():
                    print(f"ℹ️ Gemini Datastore '{current_id}' already exists.")
                    return current_id
                else:
                    raise e

        raise RuntimeError(f"❌ Failed to create Gemini Datastore after {max_attempts} attempts.")

    def sync_with_gemini(
        self,
        table_id: str,
        dataset_id: str = BIGQUERY_DATASET_ID,
        reconciliation_mode: str = "FULL"
    ) -> None:
        """
        Re-indexes/syncs a BigQuery table in Vertex AI / Gemini Enterprise.
        Ensures a table-specific Data Store named 'conector_bq_<table_id>' (truncated to 63 chars max).
        """
        clean_table_id = sanitize_table_name(table_id)
        raw_ds_id = f"conector_bq_{clean_table_id}"
        display_name = f"Conector BigQuery - {clean_table_id}"

        print(f"\n🔄 Syncing structured table '{clean_table_id}' with Gemini Enterprise...")

        # 1. Create or verify Data Store with length control & purge lockout fallback
        actual_ds_id = self.ensure_datastore_exists(base_datastore_id=raw_ds_id, display_name=display_name)

        # 2. Trigger import from BigQuery table into table-specific Data Store
        parent = f"projects/{self.project_id}/locations/{self.location}/collections/default_collection/dataStores/{actual_ds_id}/branches/0"

        bigquery_source = discoveryengine.BigQuerySource(
            project_id=self.project_id,
            dataset_id=dataset_id,
            table_id=clean_table_id,
            data_schema="custom"
        )

        mode = (
            discoveryengine.ImportDocumentsRequest.ReconciliationMode.FULL
            if reconciliation_mode.upper() == "FULL"
            else discoveryengine.ImportDocumentsRequest.ReconciliationMode.INCREMENTAL
        )

        request = discoveryengine.ImportDocumentsRequest(
            parent=parent,
            bigquery_source=bigquery_source,
            reconciliation_mode=mode,
            auto_generate_ids=True,
        )

        print(f"🚀 Triggering BigQuery source import for table '{dataset_id}.{clean_table_id}'...")
        print(f"   ⚙️ Data Store ID: {actual_ds_id}")
        print(f"   ⚙️ Mode: {mode.name} (Periodic FULL sync)")

        operation = self.import_client.import_documents(request=request)
        print(f"⏳ Re-indexing launched in background (Operation ID: {operation.operation.name}).")
