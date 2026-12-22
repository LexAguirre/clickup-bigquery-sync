"""
Environment configuration and list_config.json mapping loader.
"""

import json
import os
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

from modules.constants import GEMINI_MODEL_PRICING

load_dotenv()

PROJECT_ROOT: str = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ClickUp API Configuration
CLICKUP_BASE_URL: str = os.getenv("CLICKUP_BASE_URL", "https://api.clickup.com/api/v2")
CLICKUP_TOKEN: Optional[str] = os.getenv("CLICKUP_TOKEN")

# Configuration file path (JSON or TXT containing JSON)
CONFIG_FILE_PATH: str = os.getenv("CONFIG_FILE_PATH", "list_config.json")

# Fallback ClickUp List IDs from environment
_raw_list_ids = os.getenv("CLICKUP_LIST_IDS") or os.getenv("CLICKUP_LIST_ID") or ""
CLICKUP_LIST_IDS: List[str] = [lid.strip() for lid in _raw_list_ids.split(",") if lid.strip()]

# Google Cloud & BigQuery Configuration
GCP_PROJECT_ID: Optional[str] = os.getenv("GCP_PROJECT_ID")
BIGQUERY_DATASET_ID: str = os.getenv("BIGQUERY_DATASET_ID", "clickup_sync")

# Vertex AI Search / Gemini Enterprise Datastore Configuration
DATASTORE_LOCATION: str = os.getenv("DATASTORE_LOCATION", "global")
DATASTORE_ID: Optional[str] = os.getenv("DATASTORE_ID")

# Gemini AI Model Configuration
GEMINI_LOCATION: str = os.getenv("GEMINI_LOCATION") or os.getenv(
    "DATASTORE_LOCATION", "us-central1"
)
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

# Microsoft Graph API / OneDrive Excel Configuration
MS_TENANT_ID: Optional[str] = os.getenv("MS_TENANT_ID") or os.getenv("TENANT_ID")
MS_CLIENT_ID: Optional[str] = os.getenv("MS_CLIENT_ID") or os.getenv("CLIENT_ID")
MS_CLIENT_SECRET: Optional[str] = os.getenv("MS_CLIENT_SECRET") or os.getenv("CLIENT_SECRET")
MS_USER_EMAIL: Optional[str] = os.getenv("MS_USER_EMAIL") or os.getenv("CORREO_USUARIO")
MS_DRIVE_ITEM_ID: Optional[str] = os.getenv("MS_DRIVE_ITEM_ID") or os.getenv("DRIVE_ITEM_ID")

# Forgejo / Gitea API Configuration (supports both FORGIO_* and FORGEJO_* env keys)
FORGEJO_BASE_URL: str = (
    os.getenv("FORGEJO_BASE_URL")
    or os.getenv("FORGIO_BASE_URL")
    or "https://forgejo.mxmart.mx/api/v1"
).rstrip("/")
FORGEJO_USERNAME: Optional[str] = os.getenv("FORGIO_USERNAME") or os.getenv("FORGEJO_USERNAME")
FORGEJO_PASSWORD: Optional[str] = os.getenv("FORGIO_PASSWORD") or os.getenv("FORGEJO_PASSWORD")
FORGEJO_TOKEN: Optional[str] = os.getenv("FORGIO_TOKEN") or os.getenv("FORGEJO_TOKEN")


def is_truthy(val: Any) -> bool:
    """Evaluates boolean or string truthiness (True, 'true', '1', 'yes')."""
    if val is None:
        return True
    if isinstance(val, bool):
        return val
    val_str = str(val).strip().lower()
    return val_str not in ["false", "0", "no", "none", "null", ""]


def resolve_config_path(config_path: Optional[str] = None) -> str:
    """Resolves a relative or absolute path to list_config.json against PROJECT_ROOT."""
    target_path = config_path or CONFIG_FILE_PATH
    if not os.path.isabs(target_path) and not os.path.exists(target_path):
        alt_path = os.path.join(PROJECT_ROOT, target_path)
        if os.path.exists(alt_path) or os.path.exists(os.path.dirname(alt_path)):
            return alt_path
    return target_path


def load_list_mappings(
    config_path: Optional[str] = None, active_only: bool = True
) -> List[Dict[str, Any]]:
    """
    Loads list and drive item mappings from list_config.json.
    If active_only=True, filters out entries where is_active is explicitly False.
    """
    target_path = resolve_config_path(config_path)
    if not os.path.exists(target_path):
        return []
    try:
        with open(target_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                if active_only:
                    return [item for item in data if is_truthy(item.get("is_active"))]
                return data
    except Exception as e:
        print(f"⚠️ Warning: Could not parse config file '{target_path}': {e}")
    return []


def get_config_mappings(config_file: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Returns a dictionary mapping list_id -> configuration dict from list_config.json."""
    mappings = load_list_mappings(config_file, active_only=False)
    result: Dict[str, Dict[str, Any]] = {}
    for item in mappings:
        lid = str(item.get("list_id", "")).strip()
        if lid:
            result[lid] = item
    return result


def parse_list_ids_arg(arg_value: Optional[str], config_file: Optional[str] = None) -> List[str]:
    """
    Parses list IDs from CLI argument (comma-separated), active entries in list_config.json,
    all entries in list_config.json, or fallback CLICKUP_LIST_IDS env var.
    """
    if arg_value:
        return [lid.strip() for lid in arg_value.split(",") if lid.strip()]

    active_mappings = load_list_mappings(config_file, active_only=True)
    if active_mappings:
        return [str(m.get("list_id", "")).strip() for m in active_mappings if m.get("list_id")]

    all_mappings = load_list_mappings(config_file, active_only=False)
    if all_mappings:
        return [str(m.get("list_id", "")).strip() for m in all_mappings if m.get("list_id")]

    return CLICKUP_LIST_IDS


def get_gemini_model_pricing(model_name: Optional[str] = None) -> Dict[str, float]:
    """
    Returns the input and output cost per 1M tokens (USD) for a given Gemini model name.
    """
    target_model = (model_name or GEMINI_MODEL).lower().strip()
    if target_model in GEMINI_MODEL_PRICING:
        return GEMINI_MODEL_PRICING[target_model]

    if "3.1-flash-lite" in target_model:
        return {"input": 0.25, "output": 1.50}
    if "3.5-flash-lite" in target_model or "flash-lite" in target_model:
        return {"input": 0.30, "output": 2.50}
    if "8b" in target_model:
        return {"input": 0.0375, "output": 0.15}
    if "flash" in target_model:
        return {"input": 0.30, "output": 2.50}
    if "pro" in target_model:
        return {"input": 1.25, "output": 5.00}

    return {"input": 0.30, "output": 2.50}


def get_clickup_headers(token: Optional[str] = None) -> Dict[str, str]:
    """Generates standard HTTP headers for ClickUp API requests."""
    api_key = token or CLICKUP_TOKEN
    return {
        "Authorization": api_key if api_key else "",
        "Content-Type": "application/json",
    }
