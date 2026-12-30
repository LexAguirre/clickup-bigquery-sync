"""
Microsoft Graph API Repository for OneDrive search and Excel Online workbook manipulation.
"""

import io
import time
import warnings
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union
from urllib.parse import quote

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
from modules.xlsx_management.utils import (
    col_index_to_letter,
    extract_sheet_dataframe_and_row_offset,
)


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
        self._cached_token: Optional[str] = None
        self._session_id: Optional[str] = None

    def get_access_token(self, force_refresh: bool = False) -> str:
        """Obtains an App-Only OAuth2 access token from Microsoft Entra ID."""
        if self._cached_token and not force_refresh:
            return self._cached_token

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
            self._cached_token = result["access_token"]
            return self._cached_token
        raise RuntimeError(f"Azure authentication error: {result.get('error_description')}")

    def get_headers(self, include_session: bool = True) -> Dict[str, str]:
        token = self.get_access_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        if include_session and self._session_id:
            headers["workbook-session-id"] = self._session_id
        return headers

    def _request_with_retry(
        self,
        method: str,
        url: str,
        include_session: bool = True,
        max_retries: int = 4,
        backoff_factor: float = 2.0,
        **kwargs,
    ) -> requests.Response:
        """Executes an MS Graph HTTP request with retry on 401 token expiry and 423/429/5xx."""
        delay = 1.5
        last_resp: Optional[requests.Response] = None

        for attempt in range(1, max_retries + 1):
            headers = self.get_headers(include_session=include_session)
            last_resp = requests.request(method, url, headers=headers, **kwargs)

            if last_resp.status_code == 401 and attempt == 1:
                self.get_access_token(force_refresh=True)
                continue

            if last_resp.status_code in {423, 429, 502, 503, 504} and attempt < max_retries:
                retry_after = last_resp.headers.get("Retry-After")
                sleep_s = float(retry_after) if retry_after else delay
                print(
                    f"⚠️ MS Graph status {last_resp.status_code}. Waiting {sleep_s:.1f}s "
                    f"before retry ({attempt}/{max_retries})..."
                )
                time.sleep(sleep_s)
                delay *= backoff_factor
                continue

            return last_resp

        assert last_resp is not None
        return last_resp

    @staticmethod
    def _escape_sheet_name(sheet_name: str) -> str:
        return quote(sheet_name.replace("'", "''"), safe="")

    def open_workbook_session(
        self,
        persist_changes: bool = True,
        drive_item_id: Optional[str] = None,
        user_email: Optional[str] = None,
    ) -> Optional[str]:
        """Opens a persistent Excel Online workbook session for faster, atomic multi-step edits."""
        item_id = drive_item_id or self.drive_item_id
        email = user_email or self.user_email
        if not item_id or not email:
            raise ValueError(ERR_MISSING_MS_DRIVE_OR_EMAIL)

        url = f"https://graph.microsoft.com/v1.0/users/{email}/drive/items/{item_id}/workbook/createSession"
        resp = self._request_with_retry(
            "POST", url, include_session=False, json={"persistChanges": persist_changes}
        )
        if resp.status_code in {200, 201}:
            self._session_id = resp.json().get("id")
            return self._session_id
        self._session_id = None
        return None

    def close_workbook_session(
        self,
        drive_item_id: Optional[str] = None,
        user_email: Optional[str] = None,
    ) -> None:
        """Closes an active Excel Online workbook session if open."""
        if not self._session_id:
            return
        item_id = drive_item_id or self.drive_item_id
        email = user_email or self.user_email
        try:
            if item_id and email:
                url = f"https://graph.microsoft.com/v1.0/users/{email}/drive/items/{item_id}/workbook/closeSession"
                self._request_with_retry("POST", url, include_session=True, json={})
        finally:
            self._session_id = None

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
        response = self._request_with_retry("GET", search_url, include_session=False)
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
        response = self._request_with_retry("GET", download_url, include_session=False)
        if response.status_code == 200:
            with warnings.catch_warnings():
                warnings.filterwarnings(
                    "ignore",
                    message="Data Validation extension is not supported",
                    category=UserWarning,
                )
                return pd.read_excel(io.BytesIO(response.content), sheet_name=sheet_name, header=1)
        raise RuntimeError(
            f"Error downloading OneDrive file [{response.status_code}]: {response.text}"
        )

    def download_workbook_sheets_with_offsets(
        self,
        sheet_names: Iterable[str],
        drive_item_id: Optional[str] = None,
        user_email: Optional[str] = None,
    ) -> Dict[str, Tuple[pd.DataFrame, int, str]]:
        """
        Downloads the workbook once and parses multiple worksheets, returning a map:
        `requested_name -> (dataframe, excel_row_offset, actual_sheet_name)`.
        """
        item_id = drive_item_id or self.drive_item_id
        email = user_email or self.user_email
        if not item_id or not email:
            raise ValueError(ERR_MISSING_MS_DRIVE_OR_EMAIL)

        download_url = (
            f"https://graph.microsoft.com/v1.0/users/{email}/drive/items/{item_id}/content"
        )
        response = self._request_with_retry("GET", download_url, include_session=False)
        if response.status_code != 200:
            raise RuntimeError(
                f"Error downloading OneDrive file [{response.status_code}]: {response.text}"
            )

        results: Dict[str, Tuple[pd.DataFrame, int, str]] = {}
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                message="Data Validation extension is not supported",
                category=UserWarning,
            )
            xl = pd.ExcelFile(io.BytesIO(response.content))
            available_by_lower = {str(s).strip().lower(): str(s) for s in xl.sheet_names}

            for req_name in sheet_names:
                key_lower = str(req_name).strip().lower()
                actual_name = available_by_lower.get(key_lower)
                if not actual_name:
                    continue
                raw_df = pd.read_excel(xl, sheet_name=actual_name, header=None)
                clean_df, row_offset = extract_sheet_dataframe_and_row_offset(raw_df)
                results[req_name] = (clean_df, row_offset, actual_name)

        return results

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
        sheet_ref = self._escape_sheet_name(sheet_name)
        url = (
            f"https://graph.microsoft.com/v1.0/users/{email}/drive/items/{item_id}"
            f"/workbook/worksheets('{sheet_ref}')/range(address='{col_ref}{row_index}')"
        )
        payload = {"values": [[value]]}
        response = self._request_with_retry("PATCH", url, json=payload)
        return response.status_code == 200

    def update_excel_range(
        self,
        start_cell: str,
        end_cell: str,
        values: List[List[Any]],
        sheet_name: str = DEFAULT_EXCEL_SHEET,
        drive_item_id: Optional[str] = None,
        user_email: Optional[str] = None,
    ) -> bool:
        """Updates a rectangular cell range in a single PATCH call (e.g., 'D3:D220')."""
        item_id = drive_item_id or self.drive_item_id
        email = user_email or self.user_email
        if not item_id or not email:
            raise ValueError(ERR_MISSING_MS_DRIVE_OR_EMAIL)

        sheet_ref = self._escape_sheet_name(sheet_name)
        address = f"{start_cell}:{end_cell}" if start_cell != end_cell else start_cell
        url = (
            f"https://graph.microsoft.com/v1.0/users/{email}/drive/items/{item_id}"
            f"/workbook/worksheets('{sheet_ref}')/range(address='{address}')"
        )
        response = self._request_with_retry("PATCH", url, json={"values": values})
        if response.status_code == 200:
            return True
        print(f"❌ Error updating range '{address}' [{response.status_code}]: {response.text}")
        return False

    def delete_excel_row_range(
        self,
        start_row: int,
        end_row: int,
        sheet_name: str = DEFAULT_EXCEL_SHEET,
        drive_item_id: Optional[str] = None,
        user_email: Optional[str] = None,
    ) -> bool:
        """
        Deletes full worksheet row(s) (e.g., '36:36' or '57:58') shifting remaining rows Up,
        preserving all Excel formulas, styling, and structure.
        """
        item_id = drive_item_id or self.drive_item_id
        email = user_email or self.user_email
        if not item_id or not email:
            raise ValueError(ERR_MISSING_MS_DRIVE_OR_EMAIL)

        sheet_ref = self._escape_sheet_name(sheet_name)
        row_address = f"{start_row}:{end_row}"
        url = (
            f"https://graph.microsoft.com/v1.0/users/{email}/drive/items/{item_id}"
            f"/workbook/worksheets('{sheet_ref}')/range(address='{row_address}')/delete"
        )
        response = self._request_with_retry("POST", url, json={"shift": "Up"})
        if response.status_code in {200, 204}:
            return True
        print(
            f"❌ Error deleting row range '{row_address}' [{response.status_code}]: {response.text}"
        )
        return False
