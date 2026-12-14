"""
Microsoft Graph API Repository for OneDrive search and Excel Online workbook manipulation.
"""

import io
from typing import Any, Dict, List, Optional, Union

import msal
import pandas as pd
import requests

from modules.config import (
    MS_CLIENT_ID,
    MS_CLIENT_SECRET,
    MS_DRIVE_ITEM_ID,
    MS_TENANT_ID,
    MS_USER_EMAIL,
)
from modules.constants import DEFAULT_EXCEL_SHEET
from modules.error_messages import ERR_MISSING_MS_DRIVE_OR_EMAIL, ERR_MISSING_MS_GRAPH_CREDS
from modules.xlsx_management.utils import col_index_to_letter


class MSGraphRepository:
    """Handles interactions with Microsoft Graph API for OneDrive and Excel Online."""

    def __init__(
        self,
        tenant_id: Optional[str] = None,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        user_email: Optional[str] = None,
        drive_item_id: Optional[str] = None,
    ):
        self.tenant_id = tenant_id or MS_TENANT_ID
        self.client_id = client_id or MS_CLIENT_ID
        self.client_secret = client_secret or MS_CLIENT_SECRET
        self.user_email = user_email or MS_USER_EMAIL
        self.drive_item_id = drive_item_id or MS_DRIVE_ITEM_ID

    def get_access_token(self) -> str:
        """Obtains an App-Only OAuth2 access token from Microsoft Entra ID."""
        if not self.tenant_id or not self.client_id or not self.client_secret:
            raise ValueError(ERR_MISSING_MS_GRAPH_CREDS)

        authority = f"https://login.microsoftonline.com/{self.tenant_id}"
        app = msal.ConfidentialClientApplication(
            self.client_id,
            authority=authority,
            client_credential=self.client_secret,
        )
        result = app.acquire_token_for_client(scopes=["https://graph.microsoft.com/.default"])
        if "access_token" in result:
            return result["access_token"]
        raise RuntimeError(f"Azure authentication error: {result.get('error_description')}")

    def get_headers(self) -> Dict[str, str]:
        token = self.get_access_token()
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    def search_excel_by_name(
        self, file_name: str, user_email: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Searches OneDrive for matching .xlsx files and returns their ID and webUrl."""
        email = user_email or self.user_email
        if not email:
            raise ValueError("USER_EMAIL not provided for Microsoft Graph API search.")

        search_url = (
            f"https://graph.microsoft.com/v1.0/users/{email}/drive/root/search(q='{file_name}')"
        )
        response = requests.get(search_url, headers=self.get_headers())
        found_xlsx_files: List[Dict[str, Any]] = []

        if response.status_code == 200:
            for item in response.json().get("value", []):
                name = item.get("name", "")
                if name.lower().endswith(".xlsx"):
                    found_xlsx_files.append(
                        {
                            "name": name,
                            "id": item.get("id"),
                            "webUrl": item.get("webUrl"),
                            "parent_path": item.get("parentReference", {}).get("path", ""),
                        }
                    )
        else:
            print(f"❌ Error during OneDrive search [{response.status_code}]: {response.text}")

        return found_xlsx_files

    def download_excel_dataframe(
        self,
        sheet_name: str = DEFAULT_EXCEL_SHEET,
        drive_item_id: Optional[str] = None,
        user_email: Optional[str] = None,
    ) -> pd.DataFrame:
        """Downloads an Excel worksheet from OneDrive into a Pandas DataFrame (header at Row 2)."""
        item_id = drive_item_id or self.drive_item_id
        email = user_email or self.user_email
        if not item_id or not email:
            raise ValueError(ERR_MISSING_MS_DRIVE_OR_EMAIL)

        download_url = (
            f"https://graph.microsoft.com/v1.0/users/{email}/drive/items/{item_id}/content"
        )
        response = requests.get(download_url, headers=self.get_headers())
        if response.status_code == 200:
            return pd.read_excel(io.BytesIO(response.content), sheet_name=sheet_name, header=1)
        raise RuntimeError(
            f"Error downloading OneDrive file [{response.status_code}]: {response.text}"
        )

    def update_excel_cell(
        self,
        row_index: int,
        col_letter: Union[str, int],
        value: Any,
        sheet_name: str = DEFAULT_EXCEL_SHEET,
        drive_item_id: Optional[str] = None,
        user_email: Optional[str] = None,
    ) -> bool:
        """Updates a single Excel Online cell using its range address (e.g., 'AF3')."""
        item_id = drive_item_id or self.drive_item_id
        email = user_email or self.user_email
        if not item_id or not email:
            raise ValueError(ERR_MISSING_MS_DRIVE_OR_EMAIL)

        col_ref = (
            col_index_to_letter(col_letter) if isinstance(col_letter, int) else str(col_letter)
        )
        url = (
            f"https://graph.microsoft.com/v1.0/users/{email}/drive/items/{item_id}"
            f"/workbook/worksheets('{sheet_name}')/range(address='{col_ref}{row_index}')"
        )
        payload = {"values": [[value]]}
        response = requests.patch(url, headers=self.get_headers(), json=payload)
        return response.status_code == 200
