"""
Repository for CRUD operations on the BigQuery Gemini usage statistics table.
"""

import uuid
from typing import Any, Dict, List, Optional

import pandas as pd
from google.api_core.exceptions import BadRequest, NotFound
from google.cloud import bigquery

from modules.bigquery_sync.repository import BigQueryRepository
from modules.bigquery_sync.schemas import get_process_usage_schema
from modules.constants import DEFAULT_USAGE_LOGS_TABLE


class UsageLogsRepository:
    """Manages persistence and DML queries for gemini_process_usage_logs in BigQuery."""

    def __init__(
        self, bq_repo: Optional[BigQueryRepository] = None, table_id: str = DEFAULT_USAGE_LOGS_TABLE
    ):
        self.bq_repo = bq_repo or BigQueryRepository()
        self.table_id = table_id

    def _ensure_table(self) -> bigquery.TableReference:
        self.bq_repo.ensure_dataset_exists()
        table_ref = self.bq_repo.dataset_ref.table(self.table_id)
        try:
            self.bq_repo.client.get_table(table_ref)
        except NotFound:
            table = bigquery.Table(table_ref, schema=get_process_usage_schema())
            self.bq_repo.client.create_table(table)
            print(
                f"✨ Created missing Usage Logs Table '{self.bq_repo.dataset_id}.{self.table_id}'."
            )
        return table_ref

    @property
    def _full_table_name(self) -> str:
        return f"`{self.bq_repo.client.project}.{self.bq_repo.dataset_id}.{self.table_id}`"

    def create(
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
    ) -> str:
        """CREATE: Inserts a single process usage record and returns the generated log_id."""
        table_ref = self._ensure_table()
        log_id = str(uuid.uuid4())
        record = [
            {
                "log_id": log_id,
                "process_name": process_name,
                "model_name": model_name,
                "amount_of_calls": int(amount_of_calls),
                "context_tokens": int(context_tokens),
                "output_tokens": int(output_tokens),
                "total_tokens": int(total_tokens),
                "context_cost": round(float(context_cost), 6),
                "output_cost": round(float(output_cost), 6),
                "total_cost": round(float(total_cost), 6),
                "date": pd.Timestamp.utcnow().isoformat(),
            }
        ]
        errors = self.bq_repo.client.insert_rows_json(table_ref, record)
        if errors:
            raise RuntimeError(f"Error inserting usage log to BigQuery: {errors}")
        return log_id

    def read(
        self,
        log_id: Optional[str] = None,
        process_name: Optional[str] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """READ: Queries process usage records ordered by date DESC."""
        self._ensure_table()
        query_params = []
        where_clauses = []

        if log_id:
            where_clauses.append("log_id = @log_id")
            query_params.append(bigquery.ScalarQueryParameter("log_id", "STRING", log_id))
        if process_name:
            where_clauses.append("process_name = @process_name")
            query_params.append(
                bigquery.ScalarQueryParameter("process_name", "STRING", process_name)
            )

        where_str = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        query = f"SELECT * FROM {self._full_table_name} {where_str} ORDER BY date DESC LIMIT {int(limit)}"

        job_config = bigquery.QueryJobConfig(query_parameters=query_params)
        query_job = self.bq_repo.client.query(query, job_config=job_config)
        return [dict(row) for row in query_job.result()]

    def update(self, log_id: str, updates: Dict[str, Any]) -> bool:
        """UPDATE: Modifies specified columns for a given log_id."""
        if not log_id:
            raise ValueError("log_id is required for UPDATE operation.")
        if not updates:
            return False

        self._ensure_table()
        set_clauses = []
        query_params = [bigquery.ScalarQueryParameter("log_id", "STRING", log_id)]

        for key, val in updates.items():
            param_name = f"val_{key}"
            set_clauses.append(f"{key} = @{param_name}")
            if isinstance(val, int):
                query_params.append(bigquery.ScalarQueryParameter(param_name, "INT64", val))
            elif isinstance(val, float):
                query_params.append(bigquery.ScalarQueryParameter(param_name, "FLOAT64", val))
            else:
                query_params.append(bigquery.ScalarQueryParameter(param_name, "STRING", str(val)))

        update_query = (
            f"UPDATE {self._full_table_name} SET {', '.join(set_clauses)} WHERE log_id = @log_id"
        )
        job_config = bigquery.QueryJobConfig(query_parameters=query_params)
        try:
            query_job = self.bq_repo.client.query(update_query, job_config=job_config)
            query_job.result()
            return True
        except BadRequest as err:
            if "streaming buffer" in str(err).lower():
                print(
                    f"⚠️ Cannot UPDATE log '{log_id}': Row is currently in BigQuery's streaming buffer.\n"
                    f"   BigQuery requires ~30 to 90 minutes after insertion to flush streamed rows into persistent columnar storage before UPDATE/DELETE statements can be executed."
                )
                return False
            raise err

    def delete(self, log_id: str) -> bool:
        """DELETE: Deletes a specific process usage record by log_id."""
        if not log_id:
            raise ValueError("log_id is required for DELETE operation.")

        self._ensure_table()
        delete_query = f"DELETE FROM {self._full_table_name} WHERE log_id = @log_id"
        job_config = bigquery.QueryJobConfig(
            query_parameters=[bigquery.ScalarQueryParameter("log_id", "STRING", log_id)]
        )
        try:
            query_job = self.bq_repo.client.query(delete_query, job_config=job_config)
            query_job.result()
            return True
        except BadRequest as err:
            if "streaming buffer" in str(err).lower():
                print(
                    f"⚠️ Cannot DELETE log '{log_id}': Row is currently in BigQuery's streaming buffer.\n"
                    f"   BigQuery requires ~30 to 90 minutes after insertion to flush streamed rows into persistent columnar storage before UPDATE/DELETE statements can be executed."
                )
                return False
            raise err

    def get_stats(
        self,
        process_name: Optional[str] = None,
        model_name: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        group_by: Optional[str] = "process",
    ) -> Dict[str, Any]:
        """Queries aggregated usage statistics and costs from BigQuery."""
        self._ensure_table()
        where_clauses = []
        query_params = []

        if process_name:
            where_clauses.append("process_name = @process_name")
            query_params.append(
                bigquery.ScalarQueryParameter("process_name", "STRING", process_name)
            )
        if model_name:
            where_clauses.append("model_name = @model_name")
            query_params.append(bigquery.ScalarQueryParameter("model_name", "STRING", model_name))
        if start_date:
            where_clauses.append("date >= TIMESTAMP(@start_date)")
            query_params.append(bigquery.ScalarQueryParameter("start_date", "STRING", start_date))
        if end_date:
            where_clauses.append("date <= TIMESTAMP(@end_date)")
            query_params.append(bigquery.ScalarQueryParameter("end_date", "STRING", end_date))

        where_str = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        summary_query = f"""
            SELECT
                COUNT(*) as total_records,
                COALESCE(SUM(amount_of_calls), 0) as total_calls,
                COALESCE(SUM(context_tokens), 0) as total_context_tokens,
                COALESCE(SUM(output_tokens), 0) as total_output_tokens,
                COALESCE(SUM(total_tokens), 0) as total_tokens,
                COALESCE(SUM(context_cost), 0.0) as total_context_cost,
                COALESCE(SUM(output_cost), 0.0) as total_output_cost,
                COALESCE(SUM(total_cost), 0.0) as total_cost,
                COALESCE(SAFE_DIVIDE(SUM(total_tokens), SUM(amount_of_calls)), 0.0) as avg_tokens_per_call,
                COALESCE(SAFE_DIVIDE(SUM(total_cost), SUM(amount_of_calls)), 0.0) as avg_cost_per_call
            FROM {self._full_table_name}
            {where_str}
        """

        job_config = bigquery.QueryJobConfig(query_parameters=query_params)
        summary_job = self.bq_repo.client.query(summary_query, job_config=job_config)
        summary_result = [dict(row) for row in summary_job.result()]
        summary = summary_result[0] if summary_result else {}

        group_results = []
        group_col = None
        if group_by == "process":
            group_col = "process_name"
        elif group_by == "model":
            group_col = "model_name"
        elif group_by == "day":
            group_col = "CAST(DATE(date) AS STRING)"

        if group_col:
            grouped_query = f"""
                SELECT
                    {group_col} as group_key,
                    COUNT(*) as total_records,
                    COALESCE(SUM(amount_of_calls), 0) as total_calls,
                    COALESCE(SUM(context_tokens), 0) as total_context_tokens,
                    COALESCE(SUM(output_tokens), 0) as total_output_tokens,
                    COALESCE(SUM(total_tokens), 0) as total_tokens,
                    COALESCE(SUM(context_cost), 0.0) as total_context_cost,
                    COALESCE(SUM(output_cost), 0.0) as total_output_cost,
                    COALESCE(SUM(total_cost), 0.0) as total_cost,
                    COALESCE(SAFE_DIVIDE(SUM(total_tokens), SUM(amount_of_calls)), 0.0) as avg_tokens_per_call,
                    COALESCE(SAFE_DIVIDE(SUM(total_cost), SUM(amount_of_calls)), 0.0) as avg_cost_per_call
                FROM {self._full_table_name}
                {where_str}
                GROUP BY group_key
                ORDER BY total_cost DESC
            """
            grouped_job = self.bq_repo.client.query(grouped_query, job_config=job_config)
            group_results = [dict(row) for row in grouped_job.result()]

        return {
            "summary": summary,
            "breakdown": group_results,
            "group_by": group_by,
        }

    def get_distinct_models(self) -> List[str]:
        """Returns distinct non-null model_name values recorded in gemini_process_usage_logs."""
        self._ensure_table()
        query = (
            f"SELECT DISTINCT model_name FROM {self._full_table_name} WHERE model_name IS NOT NULL"
        )
        query_job = self.bq_repo.client.query(query)
        return [str(row["model_name"]).strip() for row in query_job.result() if row["model_name"]]

    def recalculate_costs_for_model(
        self, model_name: str, input_rate_per_m: float, output_rate_per_m: float
    ) -> int:
        """Recalculates context_cost, output_cost, and total_cost for all rows of a given model."""
        self._ensure_table()
        dml_query = f"""
            UPDATE {self._full_table_name}
            SET
                context_cost = ROUND((context_tokens / 1000000.0) * @in_rate, 6),
                output_cost = ROUND((output_tokens / 1000000.0) * @out_rate, 6),
                total_cost = ROUND(
                    ((context_tokens / 1000000.0) * @in_rate)
                    + ((output_tokens / 1000000.0) * @out_rate),
                    6
                )
            WHERE model_name = @model_name
        """
        job_config = bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("model_name", "STRING", model_name),
                bigquery.ScalarQueryParameter("in_rate", "FLOAT64", float(input_rate_per_m)),
                bigquery.ScalarQueryParameter("out_rate", "FLOAT64", float(output_rate_per_m)),
            ]
        )
        try:
            query_job = self.bq_repo.client.query(dml_query, job_config=job_config)
            query_job.result()
            return int(query_job.num_dml_affected_rows or 0)
        except BadRequest as err:
            if "streaming buffer" in str(err).lower():
                print(
                    f"⚠️ Cannot recalculate rows for model '{model_name}' right now: "
                    "one or more rows are still in BigQuery's 30–90 min streaming buffer."
                )
                return 0
            raise err
