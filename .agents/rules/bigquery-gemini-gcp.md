---
trigger: model_decision
description: "Apply whenever modifying BigQuery repositories/schemas, Gemini AI story generation, token/cost usage logs, Google Cloud Storage uploads, or Vertex AI Search datastores."
---

# BigQuery, Gemini AI & GCP Invariants

1. **BigQuery Streaming Buffer vs. Staging `MERGE`:**
   - `UsageLogsRepository.create()` uses streaming inserts (`client.insert_rows_json`). BigQuery **forbids `UPDATE` and `DELETE` DML** on streamed rows for **30 to 90 minutes** while they sit in the streaming buffer (`400 BadRequest: ... streaming buffer`). Always catch `BadRequest` checking `"streaming buffer" in str(err).lower()` in DML methods and surface a clear warning.
   - `BigQueryRepository.sync_dataframe()` avoids streaming buffer limits on task tables by using `load_table_from_dataframe` into `staging_<table_id>_<ts>` (`WRITE_TRUNCATE`) followed by an atomic `MERGE` inside `try / finally: delete_table(staging_table_ref, not_found_ok=True)`. Never remove the `finally` cleanup block.
   - All SQL filters accepting user/CLI input MUST use `bigquery.ScalarQueryParameter` (`@param`), never f-string interpolation of values. Table names MUST pass through `sanitize_table_name()`.

2. **Gemini Token & Cost Accounting:**
   - Whenever recording usage in `gemini_process_usage_logs` (automatically via `GeminiStoryRepository.log_metrics_to_bigquery` or manually via `crud-usage-logs --action create`), compute missing costs via `get_gemini_model_pricing(model_name)` (`(tokens / 1_000_000.0) * rate`).
   - When adding support for a new Gemini model, add its per-1M input/output USD rates to `GEMINI_MODEL_PRICING` in `modules/constants.py`.
   - Keep business system prompts inside `instructions/*.txt`; never hardcode multi-paragraph task templates in Python modules.

3. **Google Cloud Storage (`multimedia`) & Datastore (`datastore`):**
   - Uploaded filenames MUST be ASCII-normalized and sanitized via `DISALLOWED_FILENAME_CHARS_PATTERN` before constructing `gs://<bucket>/<folder>/<filename>` URIs, and restricted to valid target folders (`Codigo`, `Imagenes_Capturas`, `Transcripciones`).
   - GCP clients authenticate via Application Default Credentials (`google.auth.default()`); never hardcode service-account JSON paths in code.
