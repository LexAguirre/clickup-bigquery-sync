"""
Google Cloud Discovery Engine (Vertex AI Search / Gemini Enterprise) Repository.
"""

import random
import string
from typing import Optional

import google.auth
from google.api_core.exceptions import FailedPrecondition, NotFound
from google.cloud import discoveryengine_v1 as discoveryengine

from modules.config import BIGQUERY_DATASET_ID, DATASTORE_LOCATION, GCP_PROJECT_ID
from modules.error_messages import ERR_MISSING_GCP_PROJECT
from modules.utils import sanitize_table_name


class GeminiDatastoreRepository:
    """Manages Vertex AI Search / Gemini Enterprise Structured Data Stores connected to BigQuery."""

    def __init__(
        self,
        project_id: Optional[str] = GCP_PROJECT_ID,
        location: str = DATASTORE_LOCATION,
    ):
        self.location = location
        try:
            credentials, default_project = google.auth.default()
            self.project_id = project_id or default_project
            if not self.project_id:
                raise ValueError(ERR_MISSING_GCP_PROJECT)

            self.client_options = (
                {"api_endpoint": f"{self.location}-discoveryengine.googleapis.com"}
                if self.location != "global"
                else None
            )
            self.ds_client = discoveryengine.DataStoreServiceClient(
                credentials=credentials, client_options=self.client_options
            )
            self.import_client = discoveryengine.DocumentServiceClient(
                credentials=credentials, client_options=self.client_options
            )
            print(
                f"🔐 Gemini Enterprise Datastore Manager initialized "
                f"(Project: {self.project_id}, Location: {self.location})."
            )
        except Exception as e:
            print(f"❌ Failed to initialize Discovery Engine SDK: {e}")
            raise e

    @staticmethod
    def _truncate_and_format_datastore_id(raw_id: str, suffix: str = "") -> str:
        clean_base = sanitize_table_name(raw_id).lower()
        max_base_length = 63 - len(suffix)
        trimmed_base = clean_base[:max_base_length].rstrip("_-")
        return f"{trimmed_base}{suffix}"[:63]

    def ensure_datastore_exists(self, base_datastore_id: str, display_name: str) -> str:
        """Creates or retrieves a structured Data Store with 63-char and purge-lockout handling."""
        parent = (
            f"projects/{self.project_id}/locations/{self.location}/collections/default_collection"
        )
        target_id = self._truncate_and_format_datastore_id(base_datastore_id)
        datastore_name = f"{parent}/dataStores/{target_id}"

        try:
            self.ds_client.get_data_store(name=datastore_name)
            print(f"✅ Gemini Datastore '{target_id}' exists and is ready.")
            return target_id
        except NotFound:
            pass
        except Exception as e:
            print(f"⚠️ Notice checking Data Store '{target_id}': {e}")

        max_attempts = 5
        current_id = target_id

        for attempts in range(1, max_attempts + 1):
            print(
                f"✨ Creating Structured Gemini Datastore '{current_id}' (Attempt {attempts}/{max_attempts})..."
            )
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
                if (
                    "FAILED_PRECONDITION" in err_msg
                    or "soft-deleted" in err_msg.lower()
                    or "purge" in err_msg.lower()
                ):
                    rand_suffix = "".join(
                        random.choices(string.ascii_lowercase + string.digits, k=4)
                    )
                    current_id = self._truncate_and_format_datastore_id(
                        base_datastore_id, suffix=f"_{rand_suffix}"
                    )
                    print(
                        "⚠️ [FAILED_PRECONDITION] Original Data Store ID is in soft-deleted purge lock."
                    )
                    print(f"🔄 Switching to dynamic ID with suffix: '{current_id}'")
                    continue
                if (
                    "INVALID_ARGUMENT" in err_msg
                    or "maximum length limit" in err_msg.lower()
                    or "63" in err_msg
                ):
                    current_id = self._truncate_and_format_datastore_id(base_datastore_id[:50])
                    print(f"✂️ Truncated ID to valid length: '{current_id}'")
                    continue
                if "already exists" in err_msg.lower() or "already_exists" in err_msg.lower():
                    print(f"ℹ️ Gemini Datastore '{current_id}' already exists.")
                    return current_id
                raise e

        raise RuntimeError(f"❌ Failed to create Gemini Datastore after {max_attempts} attempts.")

    def sync_bigquery_table_to_datastore(
        self,
        table_name: str,
        datastore_id: Optional[str] = None,
        dataset_id: str = BIGQUERY_DATASET_ID,
        reconciliation_mode: str = "FULL",
    ) -> None:
        """Triggers a BigQuery source import into a structured Vertex AI Search Data Store."""
        clean_table_id = sanitize_table_name(table_name)
        actual_ds_id = datastore_id or self.ensure_datastore_exists(
            base_datastore_id=f"conector_bq_{clean_table_id}",
            display_name=f"Conector BigQuery - {clean_table_id}",
        )

        parent = (
            f"projects/{self.project_id}/locations/{self.location}"
            f"/collections/default_collection/dataStores/{actual_ds_id}/branches/0"
        )
        bigquery_source = discoveryengine.BigQuerySource(
            project_id=self.project_id,
            dataset_id=dataset_id,
            table_id=clean_table_id,
            data_schema="custom",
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
        print(f"   ⚙️ Data Store ID: {actual_ds_id} | Mode: {mode.name}")
        operation = self.import_client.import_documents(request=request)
        print(f"⏳ Re-indexing launched in background (Operation ID: {operation.operation.name}).")
