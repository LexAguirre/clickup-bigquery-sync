---
description: "Core architecture, commands, safety invariants, and Compound Engineering routing for clickup-bigquery-sync."
---

# AGENTS.md — clickup-bigquery-sync

CLI toolkit synchronizing **ClickUp API v2**, **Forgejo Git API v1**, **Excel Online (MS Graph)**, **BigQuery**, **GCS**, **Vertex AI Search**, and **Gemini AI**.

## 1. Exact Commands (Always use `.venv/bin/`)
Global `python` is unavailable in macOS default `PATH`. Always invoke binaries from `.venv/bin/`:

```bash
.venv/bin/pytest                                  # Unit & regression suite (offline, <2s)
.venv/bin/ruff check --fix . && .venv/bin/ruff format .
.venv/bin/python scripts/check_architecture.py    # Layer boundaries + file size budgets
.venv/bin/pre-commit run --all-files              # Full Git gate (hygiene + ruff + arch + pytest)
.venv/bin/python main.py --help                   # Inspect registered CLI subcommands
```

## 2. Layered Architecture Map
Strict downward dependency flow: `main.py` ➔ `commands.py` ➔ `service.py` ➔ `repository.py` / `schemas.py` / `utils.py`.

- `main.py`: Pure CLI entry point (`argparse` registration & dispatch only, **≤100 lines**, zero SDK/HTTP imports).
- `modules/<domain>/`:
  - `commands.py`: CLI flags (`register_commands`) delegating immediately to `service.py`.
  - `service.py`: Domain orchestration and console reporting. Never imports `commands.py`.
  - `repository.py`: External I/O (`requests`, `bigquery`, `msal`, `genai`, `storage`). Never imports `service.py` or `commands.py`.
  - `schemas.py` / `utils.py`: Pure schemas and stateless data helpers.
- Shared root modules: `modules/{config,constants,error_messages,regex_constants,utils}.py`.
- `instructions/*.txt`: Runtime system prompts sent to Gemini AI (business templates, not coding-agent configs).

## 3. Critical Universal Invariants
1. **Production Mutation Gate:** Never execute live mutating subcommands (`sync-excel-to-clickup`, `sync-clickup-to-excel`, `remove-excel-tasks`, `sync-clickup-to-forgejo`, `sync-forgejo-to-clickup`, `create-tasks-from-excel`, `create-extra-tasks`, `update-tasks-from-excel`, `clean-gcs-bucket`, `create-list`, `upload-gcs`, or `crud-usage-logs --action create|update|delete|recalculate-costs`) without explicit user approval; pass `--limit` or `--dry-run` whenever supported.
2. **Secrets & Local Mapping Hygiene:** Never commit or force-add `.env` or `list_config.json` (contains real OneDrive IDs and corporate emails). Use `.env.example` for new variables.
3. **UTC Noon Date Anchor:** Outbound Excel -> ClickUp dates MUST use `excel_date_to_clickup_ms` (`12:00:00 UTC`) so `UTC-6` never shifts dates backward by 1 day.
4. **Excel Row Offset:** `MSGraphRepository.download_excel_dataframe` reads with `header=1` (Excel Row 2); DataFrame index `idx` ALWAYS maps to Excel Online row `idx + 3`.
5. **Context Budget:** Keep `AGENTS.md` **≤120 lines** (enforced by `scripts/check_architecture.py`).

## 4. Golden Rule of Compound Engineering
Every bug fix, non-obvious failure, or repeated workflow MUST leave a durable artifact at the most deterministic layer possible—never rely on prose when code can enforce it:

| Lesson Type | Target Artifact |
| :--- | :--- |
| Recurrent bug / math / parsing edge case | Regression test in `tests/` (`pytest`) |
| Non-negotiable structural or safety rule | Check in `scripts/check_architecture.py` + `.pre-commit-config.yaml` + `.agents/hooks.json` |
| Domain convention linter cannot express | Conditional rule in `.agents/rules/*.md` (`trigger: model_decision`) |
| Repeatable multi-step workflow | On-demand skill in `.agents/skills/<name>/SKILL.md` |
| Expensive architectural decision / trade-off | Numbered ADR in `docs/adr/NNN-slug.md` |

## 5. Knowledge Index (Progressive Disclosure)
- **Domain Rules (`.agents/rules/`):**
  - `excel-clickup-sync.md` — Row `idx + 3` offset, `HORAS` <-> ms math, `12:00 UTC` dates, HTTP 429 backoff, deferred dependencies.
  - `bigquery-gemini-gcp.md` — BigQuery Streaming Buffer vs. `staging_*` `MERGE`, Gemini token pricing, GCS filename sanitization.
- **Skills (`.agents/skills/`):**
  - `compound-lesson` — Capture lessons, promote prose to deterministic checks, and prune `AGENTS.md` below 120 lines.
  - `new-cli-process` — End-to-end runbook for adding/extending a layered CLI subcommand with tests and docs.
- **Architecture Decisions (`docs/adr/`):**
  - `000-template.md` — Lightweight ADR template.
  - `001-compound-engineering.md` — Compound Engineering architecture & agent compatibility design.
