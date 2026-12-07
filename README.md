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
   - **ClickUp ➔ Excel:** Updates task status, `% AVANCE` (progress), dates (`INICIO ACT`, `FIN ACT`), assignees (`RESPONSABLE`, `CORREO RESPONSABLE`), time estimate (`HORAS`), and tags (`TAGS`).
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
CLICKUP_LIST_IDS=1600210000001089,901705208158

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
    "list_id": "1600210000001089",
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
| `search-excel` | Searches OneDrive for `.xlsx` files by name and returns their `drive_item_id` and web URL. |
| `fetch-activities` | Extracts activities from ClickUp lists and prints structured summaries to the console. |
| `sync-dataframe` | Extracts activities, generates DataFrames, and performs UPSERT into Google BigQuery (optionally updates Excel). |
| `sync-datastore` | Triggers BigQuery sync and connects tables to Vertex AI Search / Gemini Enterprise Data Stores. |
| `sync-excel-to-clickup` | Reads Excel data and updates time estimates (`HORAS`) and/or dates (`INICIO ACT`/`FIN ACT`) in ClickUp. |
| `sync-clickup-to-excel` | Reads ClickUp tasks and updates status, dates, assignees, time estimates, tags, and progress (`% AVANCE`) in Excel. |
| `create-tasks-from-excel` | Generates new user stories in ClickUp via Gemini AI from unlinked Excel rows, links dependencies, and records `CLICKUP ID`. |
| `update-tasks-from-excel` | Updates existing ClickUp task descriptions for rows marked with `NEEDS UPDATE` = `TRUE`. |
| `upload-gcs` | Uploads local files with sanitized names to Google Cloud Storage (`pm_clickup_data`). |
| `clean-gcs-bucket` | Deletes objects stored in the specified Google Cloud Storage bucket. |

---

### 📋 Detailed Command Reference

#### 1. ClickUp Workspace Diagnostics
```bash
python main.py diagnose
```

#### 2. Search Excel File in OneDrive
Finds your target file to obtain its `drive_item_id`:
```bash
python main.py search-excel --name "Plan_Trabajo" --user-email "user@domain.com"
```

#### 3. Activity Extraction
Displays activities in console or syncs directly to BigQuery:
```bash
python main.py fetch-activities --list-ids "1600210000001089" --sync-bq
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

#### 7. ClickUp ➔ Excel Online Sync
Syncs ClickUp board progress back into your Excel Online spreadsheet:
```bash
python main.py sync-clickup-to-excel --config-file list_config.json
```

#### 8. Create User Stories with Gemini AI (`create-tasks-from-excel`)
Generates enriched tickets in ClickUp from unlinked Excel rows using instructions from `instructions/system_instruction.txt`:
```bash
python main.py create-tasks-from-excel --list-id 1600210000001089 --limit 3
```

#### 9. Update User Stories with Gemini AI (`update-tasks-from-excel`)
Filters rows where `NEEDS UPDATE` = `TRUE`, retrieves the current ClickUp task description, applies updates requested in `UPDATE PROMPT` and GCS media attachments using `instructions/update_task_instruction.txt`, updates ClickUp, and unchecks the cell in Excel:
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

---

## 📁 Project Structure

```
clickup-bigquery-sync/
├── instructions/
│   ├── system_instruction.txt          # Base system prompt for ticket creation with Gemini AI
│   └── update_task_instruction.txt     # System prompt for ticket update and refinement
├── src/
│   ├── bigquery_client.py              # Google BigQuery sync manager
│   ├── clickup_client.py               # ClickUp API client (tasks, lists, dates, dependencies)
│   ├── config.py                       # Environment variables and list_config.json loader
│   ├── gcs_client.py                   # Google Cloud Storage helper (upload/delete)
│   ├── gemini_datastore_client.py      # Vertex AI Search / Gemini Datastores manager
│   ├── gemini_story_generator.py       # Gemini GenAI wrapper for story creation/updates
│   ├── ms_graph_client.py              # Microsoft Graph API client for OneDrive & Excel Online
│   └── utils.py                        # Helper functions for formatting, dates, and progress math
├── list_config.json                    # Configuration for List IDs and OneDrive Item IDs
├── main.py                             # Main CLI entrypoint and subcommand orchestrator
└── requirements.txt
```
