"""
BigQuery table schema definitions for ClickUp tasks and Gemini process usage metrics.
"""

from typing import List

from google.cloud import bigquery


def get_clickup_tasks_schema() -> List[bigquery.SchemaField]:
    """Returns the BigQuery schema for ClickUp activity tables."""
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


def get_process_usage_schema() -> List[bigquery.SchemaField]:
    """Returns the BigQuery schema for the Gemini process usage metrics logging table."""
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
