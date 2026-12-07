import os
import time
import pandas as pd
from typing import Optional, List, Dict, Any
from google.cloud import bigquery
from google.api_core.exceptions import NotFound

from src.config import GCP_PROJECT_ID, BIGQUERY_DATASET_ID
from src.utils import sanitize_table_name, prepare_record_for_bigquery

class BigQuerySchemaManager:
    """Handles dataset verification, table creation, unified view creation, and schema definition for BigQuery."""

    def __init__(self, client: bigquery.Client, dataset_id: str = BIGQUERY_DATASET_ID):
        self.client = client
        self.dataset_id = dataset_id
        self.dataset_ref = bigquery.DatasetReference(self.client.project, self.dataset_id)

    def ensure_dataset_exists(self) -> None:
        """Verifies if the BigQuery dataset exists; creates it if missing."""
        try:
            self.client.get_dataset(self.dataset_ref)
            print(f"✅ Dataset '{self.dataset_id}' exists in BigQuery.")
        except NotFound:
            dataset = bigquery.Dataset(self.dataset_ref)
            dataset.location = "US"
            self.client.create_dataset(dataset, timeout=30)
            print(f"✨ Created missing Dataset '{self.dataset_id}'.")

    def get_table_schema(self) -> List[bigquery.SchemaField]:
        """Returns the default BigQuery schema for ClickUp activities."""
        return [
            bigquery.SchemaField("id", "STRING", mode="REQUIRED"),
            bigquery.SchemaField("task_type", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("parent_id", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("depends_on", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("blocking", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("name", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("status", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("assignees", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("start_date", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("due_date", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("priority", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("description", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("comments", "STRING", mode="NULLABLE"),
        ]

    def get_process_usage_schema(self) -> List[bigquery.SchemaField]:
        """Returns the schema for process usage metrics logging table."""
        return [
            bigquery.SchemaField("log_id", "STRING", mode="REQUIRED"),
            bigquery.SchemaField("process_name", "STRING", mode="REQUIRED"),
            bigquery.SchemaField("model_name", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("amount_of_calls", "INTEGER", mode="REQUIRED"),
            bigquery.SchemaField("context_tokens", "INTEGER", mode="REQUIRED"),
            bigquery.SchemaField("output_tokens", "INTEGER", mode="REQUIRED"),
            bigquery.SchemaField("total_tokens", "INTEGER", mode="REQUIRED"),
            bigquery.SchemaField("context_cost", "FLOAT", mode="REQUIRED"),
            bigquery.SchemaField("output_cost", "FLOAT", mode="REQUIRED"),
            bigquery.SchemaField("total_cost", "FLOAT", mode="REQUIRED"),
            bigquery.SchemaField("date", "TIMESTAMP", mode="REQUIRED"),
        ]

    def ensure_process_usage_table_exists(self, table_id: str = "gemini_process_usage_logs") -> bigquery.Table:
        """Ensures that the process usage logging table exists in BigQuery."""
        table_ref = self.dataset_ref.table(table_id)
        try:
            table = self.client.get_table(table_ref)
            return table
        except NotFound:
            schema = self.get_process_usage_schema()
            table = bigquery.Table(table_ref, schema=schema)
            created_table = self.client.create_table(table)
            print(f"✨ Created missing Usage Logs Table '{self.dataset_id}.{table_id}'.")
            return created_table

    def ensure_table_exists(self, table_id: str) -> bigquery.Table:
        """Checks if a table exists; creates it with schema if it does not."""
        table_ref = self.dataset_ref.table(table_id)
        try:
            table = self.client.get_table(table_ref)
            print(f"✅ Table '{self.dataset_id}.{table_id}' exists.")
            return table
        except NotFound:
            schema = self.get_table_schema()
            table = bigquery.Table(table_ref, schema=schema)
            created_table = self.client.create_table(table)
            print(f"✨ Created missing Table '{self.dataset_id}.{table_id}'.")
            return created_table

# View creation disabled per requirements


class BigQuerySyncManager:
    """
    Handles UPSERT (MERGE) operations into BigQuery tables using
    Application Default Credentials (ADC).
    """

    def __init__(self, project_id: Optional[str] = GCP_PROJECT_ID, dataset_id: str = BIGQUERY_DATASET_ID):
        self.dataset_id = dataset_id

        try:
            import google.auth
            credentials, default_project = google.auth.default()
            self.project_id = project_id or default_project
            if not self.project_id:
                raise ValueError("GCP Project ID could not be resolved from ADC or environment variables.")
            
            self.client = bigquery.Client(credentials=credentials, project=self.project_id)
            print(f"🔐 BigQuery Client initialized with Application Default Credentials (Project: {self.project_id}).")
        except Exception as e:
            print(f"❌ Failed to obtain Application Default Credentials (ADC): {e}")
            print("💡 Tip: Run 'gcloud auth application-default login' or set GOOGLE_APPLICATION_CREDENTIALS in your .env")
            raise e

        self.schema_manager = BigQuerySchemaManager(self.client, self.dataset_id)

    def sync_dataframe(self, table_name: str, df: pd.DataFrame, list_id: Optional[str] = None) -> None:
        """
        Upserts (inserts new or updates existing based on 'id') a Pandas DataFrame directly into BigQuery.
        """
        if df.empty:
            print("⚠️ The DataFrame is empty. Nothing to sync to BigQuery.")
            return

        clean_table_id = sanitize_table_name(table_name)

        # 1. Ensure dataset and target table exist
        self.schema_manager.ensure_dataset_exists()
        self.schema_manager.ensure_table_exists(clean_table_id)

        # 2. Prepare DataFrame copy and standardize column names
        df_sync = df.copy()

        # Rename legacy Spanish columns if present
        rename_map = {
            "ID": "id",
            "Tipo": "task_type",
            "Padre_ID": "parent_id",
            "Nombre": "name",
            "Estado": "status",
            "Responsables": "assignees",
            "Fecha_Inicio": "start_date",
            "Fecha_Vencimiento": "due_date",
            "Prioridad": "priority",
            "Descripcion": "description",
            "Comentarios": "comments",
            "Lista_ID": "list_id",
            "Nombre_Tabla": "table_name"
        }
        df_sync.rename(columns=rename_map, inplace=True)

        if "comments" in df_sync.columns:
            df_sync["comments"] = df_sync["comments"].apply(
                lambda c: str(c) if isinstance(c, (list, dict)) else c
            )

        if "depends_on" not in df_sync.columns:
            df_sync["depends_on"] = None
        if "blocking" not in df_sync.columns:
            df_sync["blocking"] = None

        # Keep only fields declared in the target schema
        schema_fields = [f.name for f in self.schema_manager.get_table_schema()]
        df_sync = df_sync[[col for col in schema_fields if col in df_sync.columns]]

        # 3. Load DataFrame into a temporary staging table
        temp_table_id = f"staging_{clean_table_id}_{int(pd.Timestamp.utcnow().timestamp())}"
        staging_table_ref = self.schema_manager.dataset_ref.table(temp_table_id)

        job_config = bigquery.LoadJobConfig(
            schema=self.schema_manager.get_table_schema(),
            write_disposition="WRITE_TRUNCATE",
        )

        load_job = self.client.load_table_from_dataframe(
            df_sync, staging_table_ref, job_config=job_config
        )
        load_job.result()  # Wait for staging load to complete

        # 4. Perform MERGE (UPSERT) query matching on id
        target_table_full = f"`{self.client.project}.{self.dataset_id}.{clean_table_id}`"
        staging_table_full = f"`{self.client.project}.{self.dataset_id}.{temp_table_id}`"

        merge_query = f"""
        MERGE {target_table_full} T
        USING {staging_table_full} S
        ON T.id = S.id
        WHEN MATCHED THEN
          UPDATE SET
            T.task_type = S.task_type,
            T.parent_id = S.parent_id,
            T.depends_on = S.depends_on,
            T.blocking = S.blocking,
            T.name = S.name,
            T.status = S.status,
            T.assignees = S.assignees,
            T.start_date = S.start_date,
            T.due_date = S.due_date,
            T.priority = S.priority,
            T.description = S.description,
            T.comments = S.comments
        WHEN NOT MATCHED THEN
          INSERT (id, task_type, parent_id, depends_on, blocking, name, status, assignees, start_date, due_date, priority, description, comments)
          VALUES (S.id, S.task_type, S.parent_id, S.depends_on, S.blocking, S.name, S.status, S.assignees, S.start_date, S.due_date, S.priority, S.description, S.comments)
        """

        query_job = self.client.query(merge_query)
        query_job.result()

        print(f"🚀 Successfully merged {len(df_sync)} rows from Pandas DataFrame into BigQuery table '{clean_table_id}'.")

        # 5. Clean up staging table immediately after MERGE
        self.client.delete_table(staging_table_ref, not_found_ok=True)

    def log_process_usage(
        self,
        process_name: str,
        model_name: str,
        amount_of_calls: int,
        context_tokens: int,
        output_tokens: int,
        total_tokens: int,
        context_cost: float,
        output_cost: float,
        total_cost: float,
        table_id: str = "gemini_process_usage_logs"
    ) -> None:
        """
        Inserts a process usage log record into BigQuery.
        """
        import uuid
        self.schema_manager.ensure_dataset_exists()
        self.schema_manager.ensure_process_usage_table_exists(table_id)

        record = [{
            "log_id": str(uuid.uuid4()),
            "process_name": process_name,
            "model_name": model_name,
            "amount_of_calls": amount_of_calls,
            "context_tokens": context_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
            "context_cost": round(context_cost, 6),
            "output_cost": round(output_cost, 6),
            "total_cost": round(total_cost, 6),
            "date": pd.Timestamp.utcnow().isoformat()
        }]

        table_ref = self.schema_manager.dataset_ref.table(table_id)
        errors = self.client.insert_rows_json(table_ref, record)
        if not errors:
            print(f"📊 Process usage logged to BigQuery table '{self.dataset_id}.{table_id}'.")
        else:
            print(f"⚠️ Error logging usage to BigQuery: {errors}")

    def sync_activities(self, table_name: str, activities: List[Dict[str, Any]], list_id: Optional[str] = None) -> None:
        """
        Upserts activity dictionaries into BigQuery by converting them into a DataFrame first.
        """
        if not activities:
            print("⚠️ No activities to sync.")
            return

        processed_data = [prepare_record_for_bigquery(act) for act in activities]
        df = pd.DataFrame(processed_data)
        self.sync_dataframe(table_name, df, list_id=list_id)
