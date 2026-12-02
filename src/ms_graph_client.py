import os
import io
from typing import Optional, Dict, Any, List
import pandas as pd
import requests
import msal

from src.config import (
    MS_TENANT_ID,
    MS_CLIENT_ID,
    MS_CLIENT_SECRET,
    MS_USER_EMAIL,
    MS_DRIVE_ITEM_ID
)

class MSGraphClient:
    """Handles interactions with Microsoft Graph API for OneDrive and Excel Online."""

    def __init__(
        self,
        tenant_id: Optional[str] = None,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        user_email: Optional[str] = None,
        drive_item_id: Optional[str] = None
    ):
        self.tenant_id = tenant_id or MS_TENANT_ID
        self.client_id = client_id or MS_CLIENT_ID
        self.client_secret = client_secret or MS_CLIENT_SECRET
        self.user_email = user_email or MS_USER_EMAIL
        self.drive_item_id = drive_item_id or MS_DRIVE_ITEM_ID

    def get_access_token(self) -> str:
        """App-Only Authentication with Microsoft Entra ID (Azure AD)."""
        if not self.tenant_id or not self.client_id or not self.client_secret:
            raise ValueError(
                "Microsoft Graph credentials missing. Please configure TENANT_ID, CLIENT_ID, and CLIENT_SECRET."
            )
        authority = f"https://login.microsoftonline.com/{self.tenant_id}"
        app = msal.ConfidentialClientApplication(
            self.client_id, authority=authority, client_credential=self.client_secret
        )
        result = app.acquire_token_for_client(scopes=["https://graph.microsoft.com/.default"])
        if "access_token" in result:
            return result["access_token"]
        raise Exception(f"Azure authentication error: {result.get('error_description')}")

    def get_headers(self) -> Dict[str, str]:
        """Retrieves authorization headers containing a fresh access token."""
        token = self.get_access_token()
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    def search_excel_by_name(self, file_name: str, user_email: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Searches for a file in OneDrive by its name and filters to return matching .xlsx files with their DRIVE_ITEM_ID.
        """
        email = user_email or self.user_email
        if not email:
            raise ValueError("USER_EMAIL not provided for Microsoft Graph API search.")

        search_url = f"https://graph.microsoft.com/v1.0/users/{email}/drive/root/search(q='{file_name}')"
        headers = self.get_headers()
        response = requests.get(search_url, headers=headers)
        found_xlsx_files = []

        if response.status_code == 200:
            items = response.json().get("value", [])
            for item in items:
                name = item.get("name", "")
                if name.lower().endswith(".xlsx"):
                    found_xlsx_files.append({
                        "name": name,
                        "id": item.get("id"),
                        "webUrl": item.get("webUrl"),
                        "parent_path": item.get("parentReference", {}).get("path", "")
                    })
        else:
            print(f"❌ Error during OneDrive search [{response.status_code}]: {response.text}")

        return found_xlsx_files

    def download_excel_dataframe(self, sheet_name: str = "Tareas", drive_item_id: Optional[str] = None, user_email: Optional[str] = None) -> pd.DataFrame:
        """Downloads the Excel file from OneDrive and loads it into a Pandas DataFrame."""
        item_id = drive_item_id or self.drive_item_id
        email = user_email or self.user_email
        if not item_id or not email:
            raise ValueError("DRIVE_ITEM_ID or USER_EMAIL not provided for Microsoft Graph API.")

        headers = self.get_headers()
        download_url = f"https://graph.microsoft.com/v1.0/users/{email}/drive/items/{item_id}/content"
        response = requests.get(download_url, headers=headers)
        if response.status_code == 200:
            return pd.read_excel(io.BytesIO(response.content), sheet_name=sheet_name, header=1)
        raise Exception(f"Error downloading OneDrive file [{response.status_code}]: {response.text}")

    def update_excel_cell(
        self,
        row_index: int,
        col_letter: str,
        value: Any,
        sheet_name: str = "Tareas",
        drive_item_id: Optional[str] = None,
        user_email: Optional[str] = None
    ) -> bool:
        """
        Updates a specific cell in Excel Online using range address (e.g., 'O12', 'L12', 'M12').
        """
        item_id = drive_item_id or self.drive_item_id
        email = user_email or self.user_email
        if not item_id or not email:
            raise ValueError("DRIVE_ITEM_ID or USER_EMAIL not provided for Microsoft Graph API.")

        headers = self.get_headers()
        url = f"https://graph.microsoft.com/v1.0/users/{email}/drive/items/{item_id}/workbook/worksheets('{sheet_name}')/range(address='{col_letter}{row_index}')"
        payload = {"values": [[value]]}
        response = requests.patch(url, headers=headers, json=payload)
        return response.status_code == 200

    def update_excel_row_task_data(
        self,
        row_index: int,
        status: Optional[str] = None,
        start_date: Optional[str] = None,
        due_date: Optional[str] = None,
        responsable: Optional[str] = None,
        correo_responsable: Optional[str] = None,
        horas: Optional[float] = None,
        tags: Optional[str] = None,
        porcentaje_avance: Optional[float] = None,
        col_status: str = "O",
        col_start: str = "L",
        col_due: str = "M",
        col_responsable: Optional[str] = None,
        col_correo: Optional[str] = None,
        col_horas: Optional[str] = None,
        col_tags: Optional[str] = None,
        col_porcentaje: Optional[str] = None,
        sheet_name: str = "Tareas",
        drive_item_id: Optional[str] = None,
        user_email: Optional[str] = None
    ) -> bool:
        """
        Updates status, start date, due date, responsable, correo responsable, HORAS, TAGS, and % AVANCE for a specific Excel row.
        Row index corresponds to Excel 1-based row number (e.g. Pandas index + 3 when header=1).
        """
        success = True
        if status is not None:
            ok = self.update_excel_cell(row_index, col_status, status, sheet_name=sheet_name, drive_item_id=drive_item_id, user_email=user_email)
            success = success and ok
        if start_date is not None:
            ok = self.update_excel_cell(row_index, col_start, start_date, sheet_name=sheet_name, drive_item_id=drive_item_id, user_email=user_email)
            success = success and ok
        if due_date is not None:
            ok = self.update_excel_cell(row_index, col_due, due_date, sheet_name=sheet_name, drive_item_id=drive_item_id, user_email=user_email)
            success = success and ok
        if responsable is not None and col_responsable:
            ok = self.update_excel_cell(row_index, col_responsable, responsable, sheet_name=sheet_name, drive_item_id=drive_item_id, user_email=user_email)
            success = success and ok
        if correo_responsable is not None and col_correo:
            ok = self.update_excel_cell(row_index, col_correo, correo_responsable, sheet_name=sheet_name, drive_item_id=drive_item_id, user_email=user_email)
            success = success and ok
        if horas is not None and col_horas:
            ok = self.update_excel_cell(row_index, col_horas, horas, sheet_name=sheet_name, drive_item_id=drive_item_id, user_email=user_email)
            success = success and ok
        if tags is not None and col_tags:
            ok = self.update_excel_cell(row_index, col_tags, tags, sheet_name=sheet_name, drive_item_id=drive_item_id, user_email=user_email)
            success = success and ok
        if porcentaje_avance is not None and col_porcentaje:
            ok = self.update_excel_cell(row_index, col_porcentaje, porcentaje_avance, sheet_name=sheet_name, drive_item_id=drive_item_id, user_email=user_email)
            success = success and ok
        return success
