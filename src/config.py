import os
import json
from typing import Optional, Dict, Any, List
from dotenv import load_dotenv

load_dotenv()

# ClickUp API Base Configuration
CLICKUP_BASE_URL: str = os.getenv("CLICKUP_BASE_URL", "https://api.clickup.com/api/v2")
CLICKUP_TOKEN: Optional[str] = os.getenv("CLICKUP_TOKEN")

# Configuration file path (JSON or TXT containing JSON)
CONFIG_FILE_PATH: str = os.getenv("CONFIG_FILE_PATH", "list_config.json")

def load_list_mappings(config_path: Optional[str] = None, active_only: bool = True) -> List[Dict[str, Any]]:
    """
    Loads list and drive item mappings from a JSON file (or txt containing JSON array).
    If active_only=True, filters out entries where is_active is explicitly False.
    """
    target_path = config_path or CONFIG_FILE_PATH
    
    # Resolve relative paths against workspace root if target_path does not exist as-is
    if not os.path.isabs(target_path) and not os.path.exists(target_path):
        # Try relative to src/.. directory
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        alt_path = os.path.join(project_root, target_path)
        if os.path.exists(alt_path):
            target_path = alt_path

    if not os.path.exists(target_path):
        return []
    try:
        with open(target_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                if active_only:
                    return [item for item in data if item.get("is_active", True) is True]
                return data
    except Exception as e:
        print(f"⚠️ Warning: Could not parse config file '{target_path}': {e}")
    return []

# Fallback ClickUp List IDs from environment
raw_list_ids = os.getenv("CLICKUP_LIST_IDS") or os.getenv("CLICKUP_LIST_ID")
CLICKUP_LIST_IDS: List[str] = [lid.strip() for lid in raw_list_ids.split(",") if lid.strip()]

# Google Cloud BigQuery Configuration
GCP_PROJECT_ID: Optional[str] = os.getenv("GCP_PROJECT_ID")
BIGQUERY_DATASET_ID: str = os.getenv("BIGQUERY_DATASET_ID")

# Vertex AI Search / Gemini Enterprise Datastore Configuration
DATASTORE_LOCATION: str = os.getenv("DATASTORE_LOCATION", "global")
DATASTORE_ID: str = os.getenv("DATASTORE_ID")

# Microsoft Graph API / OneDrive Excel Integration Configuration
MS_TENANT_ID: Optional[str] = os.getenv("MS_TENANT_ID") or os.getenv("TENANT_ID")
MS_CLIENT_ID: Optional[str] = os.getenv("MS_CLIENT_ID") or os.getenv("CLIENT_ID")
MS_CLIENT_SECRET: Optional[str] = os.getenv("MS_CLIENT_SECRET") or os.getenv("CLIENT_SECRET")
MS_USER_EMAIL: Optional[str] = os.getenv("MS_USER_EMAIL") or os.getenv("CORREO_USUARIO")
MS_DRIVE_ITEM_ID: Optional[str] = os.getenv("MS_DRIVE_ITEM_ID") or os.getenv("DRIVE_ITEM_ID")

def get_clickup_headers(token: Optional[str] = None) -> Dict[str, str]:
    """Generates standard headers for ClickUp API requests."""
    api_key = token or CLICKUP_TOKEN
    return {
        "Authorization": api_key if api_key else "",
        "Content-Type": "application/json",
    }
