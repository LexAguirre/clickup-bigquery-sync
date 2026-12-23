"""
ClickUp HTTP API Repository with exponential backoff rate-limit handling.
"""

import time
from typing import Any, Dict, Iterable, List, Optional

import requests

from modules.clickup.utils import parse_task_comments, parse_task_dependencies
from modules.config import CLICKUP_BASE_URL, CLICKUP_TOKEN, get_clickup_headers
from modules.utils import construct_table_name, format_timestamp


class ClickUpRepository:
    """Handles HTTP communication with the ClickUp API v2."""

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or CLICKUP_TOKEN

    def get_headers(self) -> Dict[str, str]:
        return get_clickup_headers(self.api_key)

    def _request_with_retry(
        self,
        method: str,
        url: str,
        max_retries: int = 5,
        backoff_factor: float = 2.0,
        **kwargs,
    ) -> Optional[requests.Response]:
        """Executes an HTTP request with exponential backoff retry on HTTP 429."""
        headers = kwargs.pop("headers", self.get_headers())
        delay = 1.0

        for attempt in range(1, max_retries + 1):
            try:
                response = requests.request(method, url, headers=headers, **kwargs)
                if response.status_code == 429:
                    retry_after = response.headers.get("Retry-After")
                    sleep_time = float(retry_after) if retry_after else delay
                    print(
                        f"⚠️ Rate limit (429) reached. Waiting {sleep_time:.1f}s "
                        f"before retrying (Attempt {attempt}/{max_retries})..."
                    )
                    time.sleep(sleep_time)
                    delay *= backoff_factor
                    continue
                return response
            except requests.RequestException as e:
                print(f"❌ Connection error ({e}). Waiting {delay:.1f}s before retrying...")
                time.sleep(delay)
                delay *= backoff_factor

        print(f"❌ Exceeded maximum retries ({max_retries}) for URL: {url}")
        return None

    # --- Workspace Hierarchy ---

    def get_teams(self) -> List[Dict[str, Any]]:
        response = self._request_with_retry("GET", f"{CLICKUP_BASE_URL}/team")
        if response and response.status_code == 200:
            return response.json().get("teams", [])
        return []

    def get_spaces(self, team_id: str) -> List[Dict[str, Any]]:
        response = self._request_with_retry("GET", f"{CLICKUP_BASE_URL}/team/{team_id}/space")
        if response and response.status_code == 200:
            return response.json().get("spaces", [])
        return []

    def get_folders(self, space_id: str) -> List[Dict[str, Any]]:
        response = self._request_with_retry("GET", f"{CLICKUP_BASE_URL}/space/{space_id}/folder")
        if response and response.status_code == 200:
            return response.json().get("folders", [])
        return []

    def get_lists_in_folder(self, folder_id: str) -> List[Dict[str, Any]]:
        response = self._request_with_retry("GET", f"{CLICKUP_BASE_URL}/folder/{folder_id}/list")
        if response and response.status_code == 200:
            return response.json().get("lists", [])
        return []

    def get_folderless_lists(self, space_id: str) -> List[Dict[str, Any]]:
        response = self._request_with_retry("GET", f"{CLICKUP_BASE_URL}/space/{space_id}/list")
        if response and response.status_code == 200:
            return response.json().get("lists", [])
        return []

    def get_list_details(self, list_id: str) -> Optional[Dict[str, Any]]:
        response = self._request_with_retry("GET", f"{CLICKUP_BASE_URL}/list/{list_id}")
        if response and response.status_code == 200:
            return response.json()
        return None

    def get_table_name_for_list(self, list_id: str) -> str:
        """Constructs a deterministic BigQuery table name from Folder, List, and List ID."""
        list_details = self.get_list_details(list_id)
        if not list_details:
            return construct_table_name(None, None, list_id)

        list_name = list_details.get("name")
        folder_info = list_details.get("folder", {})
        folder_name = folder_info.get("name") if isinstance(folder_info, dict) else None
        return construct_table_name(folder_name, list_name, list_id)

    def get_clickup_userid_by_email(self, user_email: str) -> Optional[int]:
        """Finds a ClickUp user ID by email across accessible workspaces."""
        for team in self.get_teams():
            for member in team.get("members", []):
                user = member.get("user", {})
                if user.get("email") == user_email:
                    return user.get("id")
        return None

    # --- Lists & Tasks CRUD ---

    def create_list(
        self,
        name: str,
        folder_id: Optional[str] = None,
        space_id: Optional[str] = None,
        content: Optional[str] = None,
        due_date_ms: Optional[int] = None,
        priority: Optional[int] = None,
        assignee_id: Optional[int] = None,
        status: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        if folder_id:
            url = f"{CLICKUP_BASE_URL}/folder/{folder_id}/list"
        elif space_id:
            url = f"{CLICKUP_BASE_URL}/space/{space_id}/list"
        else:
            raise ValueError("Either 'folder_id' or 'space_id' must be provided.")

        payload: Dict[str, Any] = {"name": name}
        if content:
            payload["content"] = content
        if due_date_ms is not None:
            payload["due_date"] = int(due_date_ms)
        if priority is not None:
            payload["priority"] = int(priority)
        if assignee_id is not None:
            payload["assignee"] = int(assignee_id)
        if status:
            payload["status"] = status

        response = self._request_with_retry("POST", url, json=payload)
        if response and response.status_code in [200, 201]:
            return response.json()

        err_msg = response.text if response else "No response returned"
        print(f"❌ Failed to create ClickUp list '{name}': {err_msg}")
        return None

    def get_tasks_in_list(
        self,
        list_id: str,
        include_subtasks: bool = True,
        include_closed: bool = True,
        include_timl: bool = True,
        include_markdown_description: bool = False,
        request_delay: float = 0.2,
    ) -> List[Dict[str, Any]]:
        """
        Retrieves all tasks in a list with pagination, including subtasks, closed/finalizado tasks,
        and Tasks in Multiple Lists (TIML, e.g. tasks added to Sprints).
        """
        url = f"{CLICKUP_BASE_URL}/list/{list_id}/task"
        all_tasks: List[Dict[str, Any]] = []
        seen_ids: set[str] = set()
        page = 0

        while True:
            params = {
                "page": page,
                "subtasks": "true" if include_subtasks else "false",
                "include_closed": "true" if include_closed else "false",
                "include_timl": "true" if include_timl else "false",
            }
            if include_markdown_description:
                params["include_markdown_description"] = "true"
            response = self._request_with_retry("GET", url, params=params)
            if not response or response.status_code != 200:
                break

            data = response.json()
            tasks = data.get("tasks", [])
            if not tasks:
                break

            for task in tasks:
                tid = str(task.get("id", "")).strip()
                if tid and tid not in seen_ids:
                    seen_ids.add(tid)
                    all_tasks.append(task)

            if data.get("last_page", True):
                break
            page += 1

            if request_delay > 0:
                time.sleep(request_delay)

        return all_tasks

    def fetch_list_and_missing_tasks(
        self, list_id: str, expected_task_ids: Iterable[str]
    ) -> Dict[str, Dict[str, Any]]:
        """
        Fetches all tasks in a list (including closed & Sprint TIML tasks) and falls back to
        GET /task/{id} for any expected IDs moved to another Sprint/List or archived.
        """
        raw_tasks = self.get_tasks_in_list(
            list_id, include_subtasks=True, include_closed=True, include_timl=True
        )
        task_map: Dict[str, Dict[str, Any]] = {
            str(t.get("id")).strip(): t for t in raw_tasks if t.get("id")
        }

        for raw_cid in expected_task_ids:
            cid = str(raw_cid or "").strip()
            if not cid or cid.lower() == "nan" or cid in task_map:
                continue
            detail = self.get_task_details(cid)
            if detail and detail.get("id"):
                task_map[str(detail["id"]).strip()] = detail

        return task_map

    def get_task_details(self, task_id: str) -> Optional[Dict[str, Any]]:
        response = self._request_with_retry("GET", f"{CLICKUP_BASE_URL}/task/{task_id}")
        if response and response.status_code == 200:
            return response.json()
        return None

    def get_task_comments(self, task_id: str) -> List[Dict[str, Any]]:
        response = self._request_with_retry("GET", f"{CLICKUP_BASE_URL}/task/{task_id}/comment")
        if response and response.status_code == 200:
            return response.json().get("comments", [])
        return []

    def create_task(self, list_id: str, payload: Dict[str, Any]) -> Optional[requests.Response]:
        return self._request_with_retry(
            "POST", f"{CLICKUP_BASE_URL}/list/{list_id}/task", json=payload
        )

    def update_task_dates(
        self,
        task_id: str,
        start_date_ms: Optional[int] = None,
        due_date_ms: Optional[int] = None,
    ) -> bool:
        payload: Dict[str, Any] = {}
        if start_date_ms is not None:
            payload["start_date"] = int(start_date_ms)
            payload["start_date_time"] = False
        if due_date_ms is not None:
            payload["due_date"] = int(due_date_ms)
            payload["due_date_time"] = False

        if not payload:
            return True

        response = self._request_with_retry(
            "PUT", f"{CLICKUP_BASE_URL}/task/{task_id}", json=payload
        )
        if response and response.status_code in [200, 201]:
            return True
        if response is not None:
            print(f"❌ ClickUp API Error ({response.status_code}): {response.text}")
        return False

    def update_task_time_estimate(self, task_id: str, time_estimate_ms: int) -> bool:
        payload = {"time_estimate": int(time_estimate_ms)}
        response = self._request_with_retry(
            "PUT", f"{CLICKUP_BASE_URL}/task/{task_id}", json=payload
        )
        if response and response.status_code in [200, 201]:
            return True
        if response is not None:
            print(f"❌ ClickUp API Error ({response.status_code}): {response.text}")
        return False

    def update_task_description(self, task_id: str, markdown_description: str) -> bool:
        payload = {"markdown_description": markdown_description}
        response = self._request_with_retry(
            "PUT", f"{CLICKUP_BASE_URL}/task/{task_id}", json=payload
        )
        if response and response.status_code in [200, 201]:
            return True
        if response is not None:
            print(f"❌ ClickUp API Error ({response.status_code}): {response.text}")
        return False

    def update_task_status(self, task_id: str, status: str) -> bool:
        payload = {"status": status}
        response = self._request_with_retry(
            "PUT", f"{CLICKUP_BASE_URL}/task/{task_id}", json=payload
        )
        if response and response.status_code in [200, 201]:
            return True
        if response is not None:
            print(f"❌ ClickUp API Error updating status ({response.status_code}): {response.text}")
        return False

    def add_task_comment(self, task_id: str, comment_text: str, notify_all: bool = False) -> bool:
        payload = {"comment_text": comment_text, "notify_all": notify_all}
        response = self._request_with_retry(
            "POST", f"{CLICKUP_BASE_URL}/task/{task_id}/comment", json=payload
        )
        return bool(response and response.status_code in [200, 201])

    def create_dependency(self, blocked_task_id: str, blocking_task_id: str) -> bool:
        url = f"{CLICKUP_BASE_URL}/task/{blocked_task_id}/dependency"
        payload = {"depends_on": str(blocking_task_id).strip()}
        response = self._request_with_retry("POST", url, json=payload)
        if response and response.status_code in [200, 201]:
            print(f"    🔗 Dependency created: {blocked_task_id} blocked by {blocking_task_id}")
            return True
        err_text = response.text if response else "No response"
        print(
            f"    ⚠️ Error linking dependency ({response.status_code if response else 'ERR'}): {err_text}"
        )
        return False

    # --- Parsing & Display ---

    def display_and_parse_activities(
        self,
        raw_tasks: List[Dict[str, Any]],
        max_comments: int = 3,
        comment_delay: float = 0.1,
    ) -> List[Dict[str, Any]]:
        """Formats, prints, and structures raw ClickUp tasks into standardized activity dictionaries."""
        structured_activities: List[Dict[str, Any]] = []

        for idx, task in enumerate(raw_tasks, start=1):
            task_id = task.get("id")
            name = task.get("name", "Untitled")
            status = task.get("status", {}).get("status", "N/A").upper()

            assignees = [
                user.get("username") or user.get("email") for user in task.get("assignees", [])
            ]
            assignees_str = ", ".join([a for a in assignees if a]) if assignees else "Unassigned"

            start_date_raw = task.get("start_date")
            start_date_str = format_timestamp(start_date_raw) if start_date_raw else "No start date"

            due_date_raw = task.get("due_date")
            due_date_str = format_timestamp(due_date_raw) if due_date_raw else "No due date"

            priority_data = task.get("priority")
            priority = (
                priority_data.get("priority", "Medium").capitalize()
                if priority_data
                else "No priority"
            )

            desc = (task.get("description") or "").strip()
            desc_preview = (desc[:120] + "...") if len(desc) > 120 else (desc or "No description")

            parent_raw = task.get("parent")
            parent_id = None
            if isinstance(parent_raw, dict):
                parent_id = parent_raw.get("id")
            elif parent_raw and str(parent_raw).strip().lower() not in ["none", "null"]:
                parent_id = str(parent_raw).strip()

            dependencies_raw = task.get("dependencies", [])
            dep_info = parse_task_dependencies(dependencies_raw)
            type_str = f"↳ Subtask of [{parent_id}]" if parent_id else "📌 Parent Task"

            comments_data = self.get_task_comments(task_id)
            comments_list = parse_task_comments(comments_data, max_comments=max_comments)

            if comment_delay > 0:
                time.sleep(comment_delay)

            print(f"🔹 [{idx}] {type_str} | ID: {task_id}")
            print(f"   📂 Activity:    {name}")
            print(f"   🟢 Status:      {status}")
            print(f"   👤 Assignees:   {assignees_str}")
            print(f"   📅 Start:       {start_date_str} 🟢")
            print(f"   📅 Due:         {due_date_str} 🔴")
            print(f"   ⚡ Priority:    {priority}")
            print(f"   🔗 Depends On:  {dep_info['depends_on_ids'] or 'None'}")
            print(f"   📝 Description: {desc_preview}")

            if comments_list:
                print(f"   💬 Latest Comments ({len(comments_list)}):")
                for c in comments_list:
                    print(f"      • {c}")
            else:
                print("   💬 Comments: No comments registered")

            print("-" * 70)

            structured_activities.append(
                {
                    "id": task_id,
                    "task_type": "Subtask" if parent_id else "Parent",
                    "parent_id": parent_id,
                    "depends_on": dep_info["depends_on_ids"],
                    "blocking": dep_info["blocking_ids"],
                    "name": name,
                    "status": status,
                    "assignees": assignees_str,
                    "start_date": start_date_str,
                    "due_date": due_date_str,
                    "priority": priority,
                    "description": desc,
                    "comments": comments_list,
                    "dependencies_raw": dep_info["raw_dependencies"],
                }
            )

        return structured_activities
