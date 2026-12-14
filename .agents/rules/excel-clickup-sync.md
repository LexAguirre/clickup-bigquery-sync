---
trigger: model_decision
description: "Apply whenever reading, writing, or debugging Excel Online (MS Graph / OneDrive) or ClickUp task synchronization, dates, hours, statuses, or dependencies."
---

# Excel Online <-> ClickUp Sync Invariants

1. **Row Indexing (`idx + 3`):**
   - `MSGraphRepository.download_excel_dataframe()` calls `pd.read_excel(..., header=1)` because Excel Row 1 is a banner and Row 2 holds column headers.
   - DataFrame row `idx = 0` corresponds to **Excel Row 3**. Always compute `excel_row_num = idx + 3` before calling `ms_repo.update_excel_cell(...)`.
   - Column letters are 1-based via `col_index_to_letter(col_i)` (`1 -> A`, `27 -> AA`). Resolve header positions dynamically (`str(col).strip().upper()`) rather than hardcoding column letters, except fallback `"AF"` when creating a missing `CLICKUP ID` column.

2. **Date Conversion & Weekend Warnings (`12:00:00 UTC`):**
   - Outbound dates (`INICIO ACT`, `FIN ACT`) MUST convert via `excel_date_to_clickup_ms()`, which anchors timestamps at **12:00:00 UTC** and sets `start_date_time: False` / `due_date_time: False` on ClickUp `PUT /task/{id}`. Never send midnight (`00:00:00`) timestamps—in `UTC-6` ClickUp renders them on the previous calendar day.
   - Inbound date comparisons (`compare-dates`) MUST use `format_timestamp_date_only()` in `timezone.utc` and run `check_weekend_date()` to warn on Saturday/Sunday dates.

3. **Time Estimates (`HORAS` <-> Milliseconds):**
   - Excel `HORAS` uses decimal hours where `.25 = 15m`, `.50 = 30m`, `.75 = 45m`. Always use `excel_hours_to_clickup_ms()` and `clickup_ms_to_excel_hours()` in `modules/xlsx_management/utils.py`.

4. **Status, `% AVANCE`, and Blocked Preservation:**
   - Use `STATUS_MAP_EXCEL_TO_CLICKUP`, `STATUS_MAP_CLICKUP_TO_EXCEL`, and `calculate_status_progress()`.
   - When a task is `BLOQUEADO` or `STOPPER D&A`, `calculate_status_progress()` preserves the existing Excel `% AVANCE` instead of resetting progress to `0.0`.

5. **ClickUp API Rate Limits & Deferred Dependencies:**
   - All ClickUp HTTP calls MUST go through `ClickUpRepository._request_with_retry()` (honors `Retry-After` and exponential backoff on HTTP `429`).
   - When creating tasks from Excel (`DEPENDENCIAS`), if a blocking Excel `ID` has not been created yet in the current pass, append it to `deferred_dependencies` and link it in the second pass after the row loop completes.
