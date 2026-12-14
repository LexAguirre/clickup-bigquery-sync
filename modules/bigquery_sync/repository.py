"""
Google BigQuery Repository for dataset/table provisioning and atomic MERGE upserts.
"""

from typing import Any, Dict, List, Optional

import google.auth
import pandas as pd
from google.api_core.exceptions import NotFound
from google.cloud import bigquery

from modules.bigquery_sync.schemas import get_clickup_tasks_schema
from modules.config import BIGQUERY_DATASET_ID, GCP_PROJECT_ID
from modules.error_messages import ERR_MISSING_GCP_PROJECT
from modules.utils import prepare_record_for_bigquery, sanitize_table_name


class BigQueryRepository:
    """Handles BigQuery ADC authentication, schema management, and staging + MERGE upserts."""

    def __init__(
        self,
        project_id: Optional[str] = GCP_PROJECT_ID,
        dataset_id: str = BIGQUERY_DATASET_ID,
    ):
        self.dataset_id = dataset_id
        try:
            credentials, default_project = google.auth.default()
            self.project_id = project_id or default_project
            if not self.project_id:
                raise ValueError(ERR_MISSING_GCP_PROJECT)

            self.client = bigquery.Client(credentials=credentials, project=self.project_id)
            print(
                f"🔐 BigQuery Client initialized with Application Default Credentials (Project: {self.project_id})."
            )
        except Exception as e:
            print(f"❌ Failed to obtain Application Default Credentials (ADC): {e}")
            print(
                "💡 Tip: Run 'gcloud auth application-default login' or set GOOGLE_APPLICATION_CREDENTIALS in .env"
            )
            raise e

        self.dataset_ref = bigquery.DatasetReference(self.client.project, self.dataset_id)

    def ensure_dataset_exists(self) -> None:
        try:
            self.client.get_dataset(self.dataset_ref)
            print(f"✅ Dataset '{self.dataset_id}' exists in BigQuery.")
        except NotFound:
            dataset = bigquery.Dataset(self.dataset_ref)
            dataset.location = "US"
            self.client.create_dataset(dataset, timeout=30)
            print(f"✨ Created missing Dataset '{self.dataset_id}'.")

    def ensure_table_exists(
        self, table_id: str, schema: Optional[List[bigquery.SchemaField]] = None
    ) -> bigquery.Table:
        table_ref = self.dataset_ref.table(table_id)
        try:
            table = self.client.get_table(table_ref)
            print(f"✅ Table '{self.dataset_id}.{table_id}' exists.")
            return table
        except NotFound:
            target_schema = schema or get_clickup_tasks_schema()
            table = bigquery.Table(table_ref, schema=target_schema)
            created_table = self.client.create_table(table)
            print(f"✨ Created missing Table '{self.dataset_id}.{table_id}'.")
            return created_table

    @staticmethod
    def create_dataframe(activities: List[Dict[str, Any]]) -> pd.DataFrame:
        processed_data = [prepare_record_for_bigquery(act) for act in activities]
        return pd.DataFrame(processed_data)

    def sync_dataframe(
        self, table_name: str, df: pd.DataFrame, list_id: Optional[str] = None
    ) -> None:
        """Upserts a Pandas DataFrame into BigQuery via a temporary staging table + MERGE."""
        if df.empty:
            print("⚠️ The DataFrame is empty. Nothing to sync to BigQuery.")
            return

        clean_table_id = sanitize_table_name(table_name)
        schema = get_clickup_tasks_schema()

        self.ensure_dataset_exists()
        self.ensure_table_exists(clean_table_id, schema=schema)

        df_sync = df.copy()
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

        schema_fields = [f.name for f in schema]
        df_sync = df_sync[[col for col in schema_fields if col in df_sync.columns]]

        temp_table_id = f"staging_{clean_table_id}_{int(pd.Timestamp.utcnow().timestamp())}"
        staging_table_ref = self.dataset_ref.table(temp_table_id)

        job_config = bigquery.LoadJobConfig(
            schema=schema,
            write_disposition="WRITE_TRUNCATE",
        )
        load_job = self.client.load_table_from_dataframe(
            df_sync, staging_table_ref, job_config=job_config
        )
        load_job.result()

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

        try:
            query_job = self.client.query(merge_query)
            query_job.result()
            print(
                f"🚀 Successfully merged {len(df_sync)} rows from Pandas DataFrame "
                f"into BigQuery table '{clean_table_id}'."
            )
        finally:
            self.client.delete_table(staging_table_ref, not_found_ok=True)

    def sync_activities(
        self,
        table_name: str,
        activities: List[Dict[str, Any]],
        list_id: Optional[str] = None,
    ) -> None:
        if not activities:
            print("⚠️ No activities to sync.")
            return
        df = self.create_dataframe(activities)
        self.sync_dataframe(table_name=table_name, df=df, list_id=list_id)
