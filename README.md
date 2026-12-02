# ClickUp -> BigQuery & Gemini Enterprise Data Sync

Integración en Python para sincronizar automáticamente actividades y tareas de **ClickUp** con **Google BigQuery**, **Gemini Enterprise Data Stores (Vertex AI Search)**, y actualización inversa en **Excel Online (OneDrive)**.

---

## 🚀 Características

1. **Extracción Completa de ClickUp:**
   - 13 campos clave de negocio: `id`, `task_type`, `parent_id`, `depends_on`, `blocking`, `name`, `status`, `assignees`, `start_date`, `due_date`, `priority`, `description`, `comments`.
   - Manejo automático de paginación y retries de límite de tasa (HTTP 429).
2. **Sincronización Determinística en BigQuery:**
   - Creación y actualización de tablas basadas en `Folder_List_ID` (ej: `Folder_List_name`).
   - UPSERT atomico vía MERGE usando staging tables limpiadas inmediatamente.
3. **Búsqueda de Archivos Excel en OneDrive:**
   - Búsqueda de archivos `.xlsx` por nombre mediante el comando `search-excel` para obtener automáticamente su `drive_item_id`.
4. **Sincronización Inversa en Excel Online (OneDrive):**
   - Actualización de `estatus`, `start_date` (`INICIO ACT`), y `due_date` (`FIN ACT`) directamente en Excel Online vía MS Graph API usando la columna `CLICKUP ID` y mapeo multilista desde `list_config.json`.
5. **Conector Estructurado Gemini Enterprise:**
   - Sincronización diaria con Data Stores estructurados en Vertex AI Search (`NO_CONTENT`, `auto_generate_ids=True`).
   - Manejo de límites de nombre (63 caracteres) y sufixación aleatoria para superar bloqueos de purga (`FAILED_PRECONDITION`).

---

## ⚙️ Configuración (`.env` y `list_config.json`)

1. Configura tus variables de entorno en `.env`:
```bash
# ClickUp API Configuration
CLICKUP_BASE_URL=https://api.clickup.com/api/v2
CLICKUP_TOKEN=CLICKUP_TOKEN
CLICKUP_LIST_IDS=CLICKUP_LIST_ID ,CLICKUP_LIST_ID

# Google Cloud BigQuery Configuration
GCP_PROJECT_ID=GCP_PROJECT_ID
BIGQUERY_DATASET_ID=BIGQUERY_DATASET_ID

# Gemini Enterprise / Vertex AI Search Datastore Configuration
DATASTORE_LOCATION=DATASTORE_LOCATION
DATASTORE_ID=DATASTORE_ID

# Microsoft Graph API / OneDrive Excel Configuration
MS_TENANT_ID=MS_TENANT_ID
MS_CLIENT_ID=MS_CLIENT_ID
MS_CLIENT_SECRET=MS_CLIENT_SECRET
MS_USER_EMAIL=MS_USER_EMAIL
```

2. Configura los mapeos multilista en `list_config.json`:
```json
[
  {
    "list_id": "list_id",
    "list_name": "list_name",
    "drive_item_id": "drive_item_id",
    "user_email": "user_email",
    "excel_file_name": "excel_file_name",
    "sheet_name": "sheet_name",
    "is_active": true
  },
  {
    "list_id": "list_id",
    "list_name": "list_name",
    "drive_item_id": "drive_item_id",
    "user_email": "user_email",
    "excel_file_name": "excel_file_name",
    "sheet_name": "sheet_name",
    "is_active": false 
  }
]
```

---

## 💻 Uso de la CLI

### 1. Diagnóstico de Accesos ClickUp
```bash
python main.py diagnose
```

### 2. Buscar archivo Excel en OneDrive (para obtener `drive_item_id`)
```bash
python main.py search-excel --name "Plan_de_Trabajo"
```

### 3. Extracción y Sincronización a BigQuery + Excel
```bash
# Sync normal a BigQuery
python main.py sync-dataframe

# Sync a BigQuery y actualización inversa en Excel Online
python main.py sync-dataframe --update-excel
```

### 4. Sincronización Completa a Gemini Enterprise Data Store
```bash
python main.py sync-datastore --update-excel
```
