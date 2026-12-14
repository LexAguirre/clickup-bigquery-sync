---
name: new-cli-process
description: >-
  Step-by-step runbook to create a new CLI subcommand or domain module following the project's
  layered architecture (commands -> service -> repository), tests, and documentation standards.
  Use this skill when adding a new CLI process, subcommand, or integration module.
---

# Add or Extend a Layered CLI Process

Follow this exact sequence so new processes stay consistent and pass `scripts/check_architecture.py`.

## Step 1: Choose Target Domain Module
- Check if the process belongs to an existing domain under `modules/` (`ai_models`, `bigquery_sync`, `clickup`, `datastore`, `diagnostics`, `multimedia`, `usage_logs`, `xlsx_management`).
- Only create `modules/<new_domain>/` (`__init__.py`, `commands.py`, `service.py`, and optionally `repository.py`, `schemas.py`, `utils.py`) if it introduces a distinct bounded context.

## Step 2: Implement Bottom-Up Across Layers
Respect strict downward imports (`commands` ➔ `service` ➔ `repository` ➔ `schemas`/`utils`):

1. **Shared Constants / Errors (if needed):**
   - Put reusable constants/pricing in `modules/constants.py`, regexes in `modules/regex_constants.py`, and error strings in `modules/error_messages.py`.
2. **`repository.py` (External I/O only):**
   - Encapsulate HTTP/SDK/SQL calls (`ClickUpRepository`, `BigQueryRepository`, `MSGraphRepository`, etc.).
   - Parameterize all BigQuery queries (`ScalarQueryParameter`) and handle rate limits / streaming buffer errors.
   - **Never** import `service.py`, `commands.py`, or `argparse`.
3. **`service.py` (Business Logic & Output):**
   - Implement `<process_name>_service(...)` orchestrating repositories, data transformations, weekend/date checks, and user-facing console summaries.
   - **Never** import `commands.py` or `argparse`.
4. **`commands.py` (CLI Wiring only):**
   - Define `_handle_<subcommand>(args: argparse.Namespace) -> None` calling `<process_name>_service(...)`.
   - Register the subparser inside `register_commands(subparsers)` with clear `help=` descriptions and `--limit` / `--config-file` flags if the command mutates external resources.
5. **`main.py` (Only if creating a brand-new domain folder):**
   - Import `register_commands as register_<domain>_commands` and call it in `build_cli()`. Keep `main.py` ≤100 lines.

## Step 3: Guardrails, Tests & Docs
1. If the new subcommand mutates live ClickUp, Excel Online, BigQuery, or GCS data, add its subcommand name to `MUTATING_SUBCOMMANDS` in [scripts/agy_pre_command_guard.py](../../../scripts/agy_pre_command_guard.py).
2. Add unit tests in `tests/` covering any new pure helper, transformation, or CLI flag registration.
3. Add the subcommand to the CLI summary table and usage examples in [README.md](../../../README.md).

## Step 4: Verify
```bash
.venv/bin/python main.py <new-subcommand> --help
.venv/bin/pytest
.venv/bin/python scripts/check_architecture.py
.venv/bin/pre-commit run --all-files
```
