# ClickUp <-> BigQuery <-> Excel Online <-> Gemini Enterprise Data Sync & Automation Toolkit

A Python integration toolkit for automated synchronization and workflow automation between **ClickUp**, **Google BigQuery**, **Gemini Enterprise Data Stores (Vertex AI Search)**, **Google Cloud Storage (GCS)**, and **Excel Online (OneDrive / Microsoft Graph API)**.

---

## 🚀 Key Features

1. **ClickUp Extraction & Diagnostics:**
   - 13 key business fields extracted: `id`, `task_type`, `parent_id`, `depends_on`, `blocking`, `name`, `status`, `assignees`, `start_date`, `due_date`, `priority`, `description`, `comments`.
   - Hierarchical workspace exploration (Spaces, Folders, Lists) with automatic exponential backoff retry on API rate limits (HTTP 429).

2. **Deterministic BigQuery Synchronization:**
   - Table creation and schema management based on sanitized `Folder_List_ID` naming conventions.
   - Atomic UPSERT operations via BigQuery `MERGE` statements utilizing temporary staging tables.

3. **Bidirectional Excel Online (OneDrive) Sync:**
   - **ClickUp ➔ Excel:** Updates task status, `% AVANCE` (progress), assignees (`RESPONSABLE`, `CORREO RESPONSABLE`), time estimate (`HORAS`), and tags (`TAGS`).
   - **Excel ➔ ClickUp:** Updates time estimates (`HORAS`) and/or start & due dates in ClickUp with automated weekend warnings.

4. **Intelligent Story Generation & Updates with Gemini AI:**
   - **Creation (`create-tasks-from-excel`)**: Reads unlinked Excel rows, passes activity context and GCS multimedia attachments (`LINK IMAGENES`, `LINK TRANSCRIPCION`, `LINK CODIGO`) to Gemini AI using a structured Markdown template, creates tasks in ClickUp, writes back the `CLICKUP ID` to Excel, and resolves deferred task dependencies.
   - **Update (`update-tasks-from-excel`)**: Detects rows marked with `NEEDS UPDATE` = `TRUE`, fetches the current ClickUp description, processes the `UPDATE PROMPT` and GCS media with Gemini AI, updates the task description in ClickUp, and automatically unchecks the cell in Excel.

5. **Google Cloud Storage (GCS) Integration:**
   - Sanitized file uploads to GCS bucket folders: `Codigo`, `Imagenes_Capturas`, or `Transcripciones` (`upload-gcs`).
   - Bucket cleanup utility (`clean-gcs-bucket`).

6. **Gemini Enterprise (Vertex AI Search) Structured Connector:**
   - Creation and ingestion management for Vertex AI Search structured Data Stores (`NO_CONTENT`).

---

## ⚙️ Configuration (`.env` and `list_config.json`)

1. Configure your environment variables in `.env`:
```bash
# ClickUp API Configuration
CLICKUP_BASE_URL=https://api.clickup.com/api/v2
CLICKUP_TOKEN=your_clickup_token

# Google Cloud Configuration
GCP_PROJECT_ID=your_gcp_project_id
BIGQUERY_DATASET_ID=your_dataset_id

# Gemini AI Model Configuration
GEMINI_MODEL=gemini-3.5-flash-lite

# Gemini Enterprise / Vertex AI Search Datastore Configuration
DATASTORE_ID=your_datastore_id

# Microsoft Graph API / OneDrive Excel Configuration
MS_TENANT_ID=your_tenant_id
MS_CLIENT_ID=your_client_id
MS_CLIENT_SECRET=your_client_secret
MS_USER_EMAIL=user@domain.com
```

2. Configure multi-list mappings in `list_config.json`:
```json
[
  {
    "list_id": "549854957",
    "list_name": "Proyectos_Desarrollo",
    "drive_item_id": "01ABCDEF12345678",
    "user_email": "user@domain.com",
    "excel_file_name": "Plan_Trabajo_2026.xlsx",
    "sheet_name": "Tareas",
    "is_active": true
  }
]
```

---

## 💻 CLI Process Manual (`main.py`)

Below is the summary of all available CLI subcommands in `main.py`:

| Subcommand | Description |
| :--- | :--- |
| `diagnose` | Explores ClickUp workspace hierarchy to diagnose access to spaces, folders, and lists. |
| `create-list` | Creates a new ClickUp List inside a Folder or Space and optionally saves it to `list_config.json`. |
| `search-excel` | Searches OneDrive for `.xlsx` files by name and returns their `drive_item_id` and web URL. |
| `fetch-activities` | Extracts activities from ClickUp lists and prints structured summaries to the console. |
| `sync-dataframe` | Extracts activities, generates DataFrames, and performs UPSERT into Google BigQuery (optionally updates Excel). |
| `sync-datastore` | Triggers BigQuery sync and connects tables to Vertex AI Search / Gemini Enterprise Data Stores. |
| `sync-excel-to-clickup` | Reads Excel data and updates time estimates (`HORAS`) and/or dates (`INICIO ACT`/`FIN ACT`) in ClickUp. |
| `compare-dates` | Compares start and due dates between Excel Online and ClickUp; warns if dates fall on weekends. |
| `verify-clickup-ids` | Checks that `CLICKUP ID`s in Excel exist in ClickUp; reports missing ones with title ID and activity details. |
| `crud-usage-logs` | Full CRUD operations for Gemini AI process usage and cost metrics logged in BigQuery (`gemini_process_usage_logs`). |
| `usage-stats` | Queries and aggregates token usage, API calls, and USD cost statistics from BigQuery with grouping and date filters. |
| `sync-clickup-to-excel` | Reads ClickUp tasks and updates status, assignees, time estimates, tags, and progress (`% AVANCE`) in Excel. |
| `remove-excel-tasks` | Removes tasks by Column A `ID` from Excel Online without breaking formulas, bridges transitive dependencies (`'-`, `'1`, `'13 15 16`), and renumbers remaining IDs sequentially. |
| `create-tasks-from-excel` | Generates new user stories in ClickUp via Gemini AI from unlinked Excel rows, links dependencies, and records `CLICKUP ID`. |
| `create-extra-tasks` | Generates user stories from `Secundarias` and `Tickets` sheets, creates ClickUp tasks + Forgejo Issues, and links `TAREA_DEPENDENCIA` against `Tareas`. |
| `update-tasks-from-excel` | Updates existing ClickUp task descriptions for rows marked with `NEEDS UPDATE` = `TRUE`. |
| `upload-gcs` | Uploads local files with sanitized names to Google Cloud Storage (`pm_clickup_data`). |
| `clean-gcs-bucket` | Deletes objects stored in the specified Google Cloud Storage bucket. |
| `list-forgejo-repos` | Lists accessible Forgejo repositories and optionally links selected `owner/repo` entries into `list_config.json`. |
| `sync-clickup-to-forgejo` | Creates Forgejo Issues from ClickUp tasks routed automatically by `ÁREA`/`TAGS` (skipping Management/Design tasks). |
| `sync-forgejo-to-clickup` | Detects linked Forgejo Branches & Pull Requests (`open` / `merged`) and advances ClickUp task statuses + comments. |

---

### 📋 Detailed Command Reference

#### 1. ClickUp Workspace Diagnostics
```bash
python main.py diagnose
```

#### 1b. Create New ClickUp List (`create-list`)
Creates a new list inside a ClickUp Folder or Space and optionally registers it in `list_config.json`:
```bash
python main.py create-list --name "Sprint_01" --folder-id 901705208 --save-config
```

#### 2. Search Excel File in OneDrive
Finds your target file to obtain its `drive_item_id`:
```bash
python main.py search-excel --name "Plan_Trabajo" --user-email "user@domain.com"
```

#### 3. Activity Extraction
Displays activities in console or syncs directly to BigQuery:
```bash
python main.py fetch-activities --list-ids "16089" --sync-bq
```

#### 4. DataFrame to BigQuery (and Excel) Sync
Extracts ClickUp tasks, syncs BigQuery tables, and optionally updates Excel Online:
```bash
python main.py sync-dataframe --config-file list_config.json --update-excel
```

#### 5. Gemini Enterprise Data Store Sync
Connects BigQuery tables to Vertex AI Search Data Stores:
```bash
python main.py sync-datastore --config-file list_config.json --update-excel
```

#### 6. Excel ➔ ClickUp Sync (Time Estimates & Dates)
Updates task duration estimates (`HORAS`) and/or start & due dates (`INICIO ACT` and `FIN ACT`) in ClickUp (issues warnings if dates fall on weekends):
```bash
# Update time estimate (HORAS)
python main.py sync-excel-to-clickup --update-duration --config-file list_config.json

# Update start and due dates (INICIO ACT / FIN ACT)
python main.py sync-excel-to-clickup --update-dates --config-file list_config.json
```

#### 6b. Date Comparison (`compare-dates`)
Compares start (`INICIO ACT`) and due dates (`FIN ACT`) between Excel Online and ClickUp tasks to detect discrepancies and flags weekend dates:
```bash
python main.py compare-dates --config-file list_config.json
```

#### 6c. Verify ClickUp IDs (`verify-clickup-ids`)
Verifies that every `CLICKUP ID` registered in Excel Online actually exists in ClickUp. Passes quietly for existing tasks, and outputs Excel Row Number, `CLICKUP ID`, `CLICKUP TITLE ID`, and `DESCRIPCIÓN ACTIVIDAD` for missing ones:
```bash
python main.py verify-clickup-ids --config-file list_config.json
```

#### 6d. Process Usage Logs CRUD (`crud-usage-logs`)
Manages execution statistics, API call counts, token consumption, and estimated USD costs stored in the BigQuery table `gemini_process_usage_logs`:
```bash
# READ: List latest usage logs (or filter by --log-id / --process-name)
python main.py crud-usage-logs --action read --limit 10

# CREATE: Manually insert a process usage record (costs automatically calculated if omitted)
python main.py crud-usage-logs --action create --process-name manual-task --model-name gemini-2.5-flash --calls 1 --context-tokens 2000 --output-tokens 300

# UPDATE: Update fields of a specific log entry by --log-id
python main.py crud-usage-logs --action update --log-id <LOG_ID> --process-name updated-process-name

# DELETE: Remove a log record by --log-id
python main.py crud-usage-logs --action delete --log-id <LOG_ID>

# RECALCULATE-COSTS: Refresh historical USD costs in BigQuery using current GEMINI_MODEL_PRICING rates
python main.py crud-usage-logs --action recalculate-costs
```

#### 6e. Token Usage & Cost Statistics (`usage-stats`)
Queries and aggregates total token consumption (prompt/candidate), total API calls, execution counts, and financial USD cost metrics from BigQuery (`gemini_process_usage_logs`). Offers filtering and flexible grouping:
```bash
# General summary & breakdown by process (default)
python main.py usage-stats

# Group by Gemini Model or Day
python main.py usage-stats --group-by model
python main.py usage-stats --group-by day

# Filter by process name, model, or date range
python main.py usage-stats --process-name create-tasks-from-excel
python main.py usage-stats --model-name gemini-3.5-flash-lite --start-date 2026-11-01 --end-date 2026-12-31
```

#### 7. ClickUp ➔ Excel Online Sync
Syncs ClickUp board progress back into your Excel Online spreadsheet:
```bash
python main.py sync-clickup-to-excel --config-file list_config.json
```

#### 7b. Remove Tasks from Excel Schedule (`remove-excel-tasks`)
Deletes rows matching Column A `ID` values directly in Excel Online (`shift: Up`, preserving all worksheet formulas and styling), automatically reconnects predecessor chains across deleted tasks (`'-`, `'1`, `'13 15 16`), and renumbers surviving `ID`s sequentially with zero gaps:
```bash
# Preview deletions, bridged dependencies, and renumbering without modifying Excel Online
python main.py remove-excel-tasks --ids "34, 56, 78, 90, 284" --list-id 549854957 --dry-run

# Execute task removal and renumbering in Excel Online
python main.py remove-excel-tasks --ids "34, 56, 78, 90, 284" --list-id 549854957
```

#### 8. Create User Stories with Gemini AI (`create-tasks-from-excel`)
Generates enriched tickets in ClickUp from unlinked Excel rows using instructions from `instructions/system_instruction.txt` and automatically creates the corresponding Forgejo Issue routed by `ÁREA`/`TAGS` (pass `--no-forgejo` to skip):
```bash
python main.py create-tasks-from-excel --list-id 95864895645 --limit 3
```

#### 8b. Create Secondary & Ticket Stories (`create-extra-tasks`)
Processes the **`Secundarias`** and **`Tickets`** worksheets (auto-detecting Row 1 vs Row 2 headers and skipping blank template rows), generates stories with Gemini AI using `TITULO ACTIVIDAD` / `PROMPT` / GCS media, creates the task in ClickUp, links `TAREA_DEPENDENCIA` (`depends_on`) to the corresponding `ID` in the `Tareas` sheet, writes `CLICKUP ID` back to the sheet, and creates the routed Forgejo Issue:
```bash
# Preview pending rows across Secundarias & Tickets, TAREA_DEPENDENCIA links, and Forgejo routing
python main.py create-extra-tasks --list-id 1600210000001089 --dry-run

# Create up to 5 tasks across both sheets (or filter to a single sheet via --sheets)
python main.py create-extra-tasks --limit 5
python main.py create-extra-tasks --sheets Secundarias --limit 5
python main.py create-extra-tasks --sheets Tickets --limit 5
```

#### 9. Update User Stories with Gemini AI (`update-tasks-from-excel`)
Filters rows where `NEEDS UPDATE` = `TRUE`, retrieves the current ClickUp task description, applies updates requested in `UPDATE PROMPT` and GCS media attachments using `instructions/update_task_instruction.txt`, updates both ClickUp and its linked Forgejo Issue, and unchecks the cell in Excel:
```bash
python main.py update-tasks-from-excel --limit 5
```

#### 10. File Upload to GCS (`upload-gcs`)
Uploads local resources to your GCS bucket (`pm_clickup_data`):
```bash
python main.py upload-gcs --folder Imagenes_Capturas --files capturas/modulo1.png capturas/modulo2.png
```

#### 11. Clean GCS Bucket (`clean-gcs-bucket`)
Deletes files stored inside the GCS bucket:
```bash
python main.py clean-gcs-bucket --bucket pm_clickup_data
```

#### 12. Forgejo ↔ ClickUp Integration (`list-forgejo-repos`, `sync-clickup-to-forgejo`, `sync-forgejo-to-clickup`)
Discovers Forgejo repositories, creates/updates Forgejo Issues routed automatically by `ÁREA`/`TAGS` (`Frontend`, `Backend` + `IA`, `Infraestructura` — omitting `Base de datos`, `Análisis y diseño`, `Gestión del proyecto`, `QA`, and `HITO` milestones), and evaluates the **Gitflow status & progress lifecycle** across `sync-forgejo-to-clickup` and `sync-clickup-to-excel`:
- `0%` (`TICKETS` / `PENDIENTE`): Issue without branch
- `20%` (`EN PROCESO`): Feature branch created
- `40%` (`TESTING`): Open PR targeting `dev`/`development`
- `60%` (`DOCUMENTANDO`): Manual ClickUp status (preserved when set)
- `70%` (`DEV`): PR merged into `dev`/`development`
- `80%` (`EN REVISIÓN (QA)`): Merged commit promoted into `QA` branch
- `95%` (`READY TO PUBLISH`): Open release PR targeting `prod`/`main` containing the commit
- `100%` (`FINALIZADO` / `COMPLETADO`): Release PR merged into `prod`/`main`

```bash
# Discover accessible Forgejo repositories
python main.py list-forgejo-repos

# Preview / Create Forgejo Issues from open ClickUp tasks
python main.py sync-clickup-to-forgejo --limit 10 --dry-run
python main.py sync-clickup-to-forgejo --limit 10

# Preview / Sync Forgejo Gitflow into ClickUp (and then reflect 20%/40%/60%/70%/80%/95%/100% in Excel)
python main.py sync-forgejo-to-clickup --dry-run
python main.py sync-forgejo-to-clickup
python main.py sync-clickup-to-excel
```

---

## 📁 Project Structure (Modular / Layered Architecture)

Each domain inside `modules/` follows a **Layered / Modular Architecture** separating CLI command registration (`commands.py`), business logic (`service.py`), external API/DB persistence (`repository.py`), schemas (`schemas.py`), and domain helpers (`utils.py`), keeping `main.py` as a lightweight CLI entry point:

```text
clickup-bigquery-sync/
├── instructions/
│   ├── system_instruction.txt          # Base system prompt for ticket creation with Gemini AI
│   └── update_task_instruction.txt     # System prompt for ticket update and refinement
├── modules/
│   ├── ai_models/                      # Gemini GenAI SDK integration & story generation/updates
│   │   ├── commands.py                 # CLI: create-tasks-from-excel, create-extra-tasks, update-tasks-from-excel
│   │   ├── repository.py               # Stateful GenAI chat client, media parts, usage tracking
│   │   └── service.py                  # Excel -> Gemini -> ClickUp orchestration & dependencies
│   ├── bigquery_sync/                  # Google BigQuery ETL & table synchronization
│   │   ├── commands.py                 # CLI: sync-dataframe
│   │   ├── repository.py               # Staging + atomic MERGE upserts
│   │   ├── schemas.py                  # BigQuery table schema definitions
│   │   └── service.py                  # ClickUp -> DataFrame -> BigQuery workflow
│   ├── clickup/                        # ClickUp Workspace, Lists, Tasks & Dependencies
│   │   ├── commands.py                 # CLI: create-list, fetch-activities
│   │   ├── repository.py               # ClickUp HTTP API v2 client with exponential backoff
│   │   ├── service.py                  # List creation & activity extraction logic
│   │   └── utils.py                    # Formatters for tags, assignees, comments, dependencies
│   ├── datastore/                      # Vertex AI Search / Gemini Enterprise Data Stores
│   │   ├── commands.py                 # CLI: sync-datastore
│   │   ├── repository.py               # Discovery Engine SDK client
│   │   └── service.py                  # BigQuery -> Structured Data Store import workflow
│   ├── diagnostics/                    # Workspace diagnostics & Excel-ClickUp integrity checks
│   │   ├── commands.py                 # CLI: diagnose, compare-dates, verify-clickup-ids
│   │   └── service.py                  # Access tree explorer, date/weekend diff, ClickUp ID check
│   ├── forgejo/                        # Forgejo Git REST API v1 integration (Issues, Branches, PRs)
│   │   ├── commands.py                 # CLI: list-forgejo-repos, sync-clickup-to-forgejo, sync-forgejo-to-clickup
│   │   ├── repository.py               # BasicAuth/Token client, Issues, Branches, PRs & Collaborators
│   │   ├── service.py                  # Bidirectional ClickUp <-> Forgejo issue & PR status sync
│   │   └── utils.py                    # Area/Tag repo router, decimal-safe ID matcher & status rules
│   ├── multimedia/                     # Multimedia context management in Google Cloud Storage
│   │   ├── commands.py                 # CLI: upload-gcs, clean-gcs-bucket
│   │   ├── repository.py               # GCS bucket upload/cleanup client
│   │   └── service.py                  # Directory scanning & URI formatting
│   ├── usage_logs/                     # Gemini AI process usage & financial metrics CRUD & analytics
│   │   ├── commands.py                 # CLI: crud-usage-logs, usage-stats
│   │   ├── repository.py               # Parameterized BigQuery CRUD & aggregation queries for gemini_process_usage_logs
│   │   └── service.py                  # CRUD & statistical aggregation business logic
│   ├── xlsx_management/                # Excel Online / OneDrive (Microsoft Graph API) & Sync
│   │   ├── commands.py                 # CLI: search-excel, sync-excel-to-clickup, sync-clickup-to-excel, remove-excel-tasks
│   │   ├── planner.py                  # Transitive dependency bridging & contiguous ID renumbering planner
│   │   ├── repository.py               # MSAL auth, sessions, row deletion, batch range read/write
│   │   ├── service.py                  # Bidirectional Excel <-> ClickUp sync & structural task removal
│   │   └── utils.py                    # Column letter math, hours/ms conversions, row parsers
│   ├── config.py                       # Environment variables and list_config.json loader
│   ├── constants.py                    # Status maps, progress percentages, model pricing tables
│   ├── error_messages.py               # Standardized error messages
│   ├── regex_constants.py              # Shared regular expression patterns
│   └── utils.py                        # Shared date/UTC timestamp helpers and table sanitizers
├── .agents/                            # Antigravity & multi-agent customizations (hooks, rules, skills)
├── docs/adr/                           # Architecture Decision Records (Compound Engineering)
├── scripts/                            # Deterministic architecture & lifecycle hook guardrails
├── tests/                              # Offline pytest regression & domain invariant suite
├── .pre-commit-config.yaml             # Git pre-commit hooks (hygiene + Ruff + arch guard + pytest)
├── AGENTS.md                           # Universal agent root context (<=120 lines)
├── CLAUDE.md                           # Pointer to @AGENTS.md
├── list_config.json                    # Multi-list configuration and OneDrive mappings
├── main.py                             # Lightweight CLI Entry Point (registers modules & dispatches)
├── pyproject.toml                      # Ruff and pytest configuration
└── requirements.txt
```

---

## 🧹 Code Quality, Tests & Compound Engineering

This project uses **pre-commit**, **Ruff**, **pytest**, and deterministic architecture guardrails (`scripts/check_architecture.py`), alongside agent rules/skills/hooks documented in `AGENTS.md` and `docs/adr/001-compound-engineering.md`.

```bash
# Run unit & invariant tests
.venv/bin/pytest

# Validate layered architecture & customization budgets
.venv/bin/python scripts/check_architecture.py

# Install and run full git pre-commit suite
.venv/bin/pre-commit install
.venv/bin/pre-commit run --all-files
```
