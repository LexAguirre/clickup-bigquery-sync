import time
from typing import Any, Dict, List, Optional

import requests

from src.config import CLICKUP_BASE_URL, CLICKUP_TOKEN, get_clickup_headers
from src.utils import (
    construct_table_name,
    format_timestamp,
    parse_task_comments,
    parse_task_dependencies,
)


class ClickUpAPI:
    """Handles interactions with the ClickUp API, including workspace browsing and list management."""

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or CLICKUP_TOKEN

    def get_clickup_headers(self) -> Dict[str, str]:
        """Generates headers for ClickUp API requests."""
        return get_clickup_headers(self.api_key)

    def _request_with_retry(self, method: str, url: str, max_retries: int = 5, backoff_factor: float = 2.0, **kwargs) -> Optional[requests.Response]:
        """
        Executes an HTTP request with exponential backoff retry when hit by 429 Rate Limit.
        """
        headers = kwargs.pop("headers", self.get_clickup_headers())
        delay = 1.0

        for attempt in range(1, max_retries + 1):
            try:
                response = requests.request(method, url, headers=headers, **kwargs)
                if response.status_code == 429:
                    retry_after = response.headers.get("Retry-After")
                    sleep_time = float(retry_after) if retry_after else delay
                    print(f"⚠️ Rate limit (429) reached. Waiting {sleep_time:.1f}s before retrying (Attempt {attempt}/{max_retries})...")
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

    def get_list_details(self, list_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves details of a specific list, including its name and folder info."""
        url = f"{CLICKUP_BASE_URL}/list/{list_id}"
        response = self._request_with_retry("GET", url)
        if response and response.status_code == 200:
            return response.json()
        return None

    def get_table_name_for_list(self, list_id: str) -> str:
        """
        Constructs a consistent BigQuery table name based on Folder Name, List Name, and List ID.
        """
        list_details = self.get_list_details(list_id)
        if not list_details:
            return construct_table_name(None, None, list_id)
        
        list_name = list_details.get("name")
        folder_info = list_details.get("folder", {})
        folder_name = folder_info.get("name") if isinstance(folder_info, dict) else None
        
        return construct_table_name(folder_name, list_name, list_id)

    def get_clickup_userid_by_email(self, user_email: str) -> Optional[int]:
        """Searches ClickUp workspace members to find a user's ID by their email address."""
        response = self._request_with_retry("GET", f"{CLICKUP_BASE_URL}/team")
        if not response or response.status_code != 200:
            return None

        teams_data = response.json()
        for team in teams_data.get("teams", []):
            for member in team.get("members", []):
                user = member.get("user", {})
                if user.get("email") == user_email:
                    return user.get("id")
        return None

    def create_task(self, list_id: str, payload: Dict[str, Any]) -> Optional[requests.Response]:
        """Creates a new task in ClickUp inside the specified list ID."""
        url = f"{CLICKUP_BASE_URL}/list/{list_id}/task"
        return self._request_with_retry("POST", url, json=payload)

    def update_task_dates(self, task_id: str, start_date_ms: Optional[int] = None, due_date_ms: Optional[int] = None) -> bool:
        """
        Updates start_date and/or due_date for a task in ClickUp.
        Payload expects {"start_date": ms, "due_date": ms} via PUT /task/{task_id}.
        """
        url = f"{CLICKUP_BASE_URL}/task/{task_id}"
        payload = {}
        if start_date_ms is not None:
            payload["start_date"] = int(start_date_ms)
            payload["start_date_time"] = False
        if due_date_ms is not None:
            payload["due_date"] = int(due_date_ms)
            payload["due_date_time"] = False

        if not payload:
            return True

        response = self._request_with_retry("PUT", url, json=payload)
        if response and response.status_code in [200, 201]:
            return True
        if response is not None:
            print(f"❌ ClickUp API Error ({response.status_code}): {response.text}")
        return False

    def create_dependency(self, blocked_task_id: str, blocking_task_id: str) -> bool:
        """Links two tasks in ClickUp where blocked_task_id becomes 'Blocked by' blocking_task_id."""
        url = f"{CLICKUP_BASE_URL}/task/{blocked_task_id}/dependency"
        payload = {
            "depends_on": str(blocking_task_id).strip()
        }
        response = self._request_with_retry("POST", url, json=payload)
        if response and response.status_code in [200, 201]:
            print(f"    🔗 Dependency created: {blocked_task_id} blocked by {blocking_task_id}")
            return True
        else:
            error_text = response.text if response else "No response"
            print(f"    ⚠️ Error linking dependency ({response.status_code if response else 'ERR'}): {error_text}")
            return False

    def update_task_description(self, task_id: str, markdown_description: str) -> bool:
        """
        Updates the markdown description for a task in ClickUp.
        Payload expects {"markdown_description": text} via PUT /task/{task_id}.
        """
        url = f"{CLICKUP_BASE_URL}/task/{task_id}"
        payload = {"markdown_description": markdown_description}
        response = self._request_with_retry("PUT", url, json=payload)
        if response and response.status_code in [200, 201]:
            return True
        if response is not None:
            print(f"❌ ClickUp API Error ({response.status_code}): {response.text}")
        return False

    def get_task_details(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves details of a specific task in ClickUp."""
        url = f"{CLICKUP_BASE_URL}/task/{task_id}"
        response = self._request_with_retry("GET", url)
        if response and response.status_code == 200:
            return response.json()
        return None

    def update_task_time_estimate(self, task_id: str, time_estimate_ms: int) -> bool:
        """
        Updates the time estimate (Duración estimada) for a task in ClickUp.
        Payload expects {"time_estimate": milliseconds} via PUT /task/{task_id}.
        """
        url = f"{CLICKUP_BASE_URL}/task/{task_id}"
        payload = {"time_estimate": int(time_estimate_ms)}
        response = self._request_with_retry("PUT", url, json=payload)
        if response and response.status_code in [200, 201]:
            return True
        if response is not None:
            print(f"❌ ClickUp API Error ({response.status_code}): {response.text}")
        return False

    def create_dependency(self, blocked_task_id: str, blocking_task_id: str) -> bool:
        """Links two tasks in ClickUp where blocked_task_id becomes 'Blocked by' blocking_task_id."""
        url = f"{CLICKUP_BASE_URL}/task/{blocked_task_id}/dependency"
        payload = {"depends_on": str(blocking_task_id).strip()}
        response = self._request_with_retry("POST", url, json=payload)
        if response and response.status_code in [200, 201]:
            print(f"    🔗 Dependency created: {blocked_task_id} blocked by {blocking_task_id}")
            return True
        return False

    def get_teams(self) -> List[Dict[str, Any]]:
        """Retrieves all Authorized Teams (Workspaces) for the account."""
        url = f"{CLICKUP_BASE_URL}/team"
        response = self._request_with_retry("GET", url)
        if response and response.status_code == 200:
            return response.json().get("teams", [])
        return []

    def get_spaces(self, team_id: str) -> List[Dict[str, Any]]:
        """Retrieves all Spaces within a specific Team (Workspace)."""
        url = f"{CLICKUP_BASE_URL}/team/{team_id}/space"
        response = self._request_with_retry("GET", url)
        if response and response.status_code == 200:
            return response.json().get("spaces", [])
        return []

    def get_folders(self, space_id: str) -> List[Dict[str, Any]]:
        """Retrieves all Folders within a specific Space."""
        url = f"{CLICKUP_BASE_URL}/space/{space_id}/folder"
        response = self._request_with_retry("GET", url)
        if response and response.status_code == 200:
            return response.json().get("folders", [])
        return []

    def get_lists_in_folder(self, folder_id: str) -> List[Dict[str, Any]]:
        """Retrieves all Lists nested inside a specific Folder."""
        url = f"{CLICKUP_BASE_URL}/folder/{folder_id}/list"
        response = self._request_with_retry("GET", url)
        if response and response.status_code == 200:
            return response.json().get("lists", [])
        return []

    def get_folderless_lists(self, space_id: str) -> List[Dict[str, Any]]:
        """Retrieves all folderless Lists directly hosted inside a Space."""
        url = f"{CLICKUP_BASE_URL}/space/{space_id}/list"
        response = self._request_with_retry("GET", url)
        if response and response.status_code == 200:
            return response.json().get("lists", [])
        return []

    def get_tasks_in_list(self, list_id: str, include_subtasks: bool = True, include_closed: bool = True, request_delay: float = 0.2) -> List[Dict[str, Any]]:
        """
        Retrieves all tasks (activities) from a list while handling pagination and inserting a brief preventive delay.
        Ensures subtasks query parameter is explicitly passed as 'true'.
        """
        url = f"{CLICKUP_BASE_URL}/list/{list_id}/task"
        all_tasks = []
        page = 0

        while True:
            params = {
                "page": page,
                "subtasks": "true" if include_subtasks else "false",
                "include_closed": "true" if include_closed else "false",
            }
            response = self._request_with_retry("GET", url, params=params)
            if not response or response.status_code != 200:
                break

            data = response.json()
            tasks = data.get("tasks", [])
            if not tasks:
                break

            all_tasks.extend(tasks)

            if data.get("last_page", False) or len(tasks) < 100:
                break
            page += 1
            
            if request_delay > 0:
                time.sleep(request_delay)

        return all_tasks

    def get_task_comments(self, task_id: str) -> List[Dict[str, Any]]:
        """
        Retrieves comments associated with a specific task.
        """
        url = f"{CLICKUP_BASE_URL}/task/{task_id}/comment"
        response = self._request_with_retry("GET", url)
        if response and response.status_code == 200:
            return response.json().get("comments", [])
        return []

    def get_teams(self) -> List[Dict[str, Any]]:
        """Gets all teams (workspaces) accessible by the user."""
        response = self._request_with_retry("GET", f"{CLICKUP_BASE_URL}/team")
        if response and response.status_code == 200:
            return response.json().get("teams", [])
        return []

    def get_spaces(self, team_id: str) -> List[Dict[str, Any]]:
        """Gets all spaces inside a workspace (team_id)."""
        response = self._request_with_retry("GET", f"{CLICKUP_BASE_URL}/team/{team_id}/space")
        if response and response.status_code == 200:
            return response.json().get("spaces", [])
        return []

    def get_folders(self, space_id: str) -> List[Dict[str, Any]]:
        """Gets all folders inside a space_id."""
        response = self._request_with_retry("GET", f"{CLICKUP_BASE_URL}/space/{space_id}/folder")
        if response and response.status_code == 200:
            return response.json().get("folders", [])
        return []

    def create_list(
        self,
        name: str,
        folder_id: Optional[str] = None,
        space_id: Optional[str] = None,
        content: Optional[str] = None,
        due_date_ms: Optional[int] = None,
        priority: Optional[int] = None,
        assignee_id: Optional[int] = None,
        status: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Creates a new List in ClickUp either inside a Folder (folder_id) or directly in a Space / Folderless (space_id).
        """
        if folder_id:
            url = f"{CLICKUP_BASE_URL}/folder/{folder_id}/list"
        elif space_id:
            url = f"{CLICKUP_BASE_URL}/space/{space_id}/list"
        else:
            raise ValueError("Either 'folder_id' or 'space_id' must be provided to create a ClickUp List.")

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

    def explore_and_diagnose_access(self) -> None:
        """
        Hierarchically explores the full access tree of your current Token.
        """
        print("🔍 Starting token scope diagnostic in ClickUp...")
        teams = self.get_teams()

        if not teams:
            print("❌ Token does not have access to any Workspace (Team) or is invalid.")
            return

        print(f"✅ Token Valid. Access granted to {len(teams)} Workspace(s):")
        for team in teams:
            team_id = team.get("id")
            team_name = team.get("name")
            print(f"\n🏢 Workspace: '{team_name}' (ID: {team_id})")

            spaces = self.get_spaces(team_id)
            if not spaces:
                print("   └── 📁 No accessible Spaces found in this Workspace.")
                continue

            for space in spaces:
                space_id = space.get("id")
                space_name = space.get("name")
                print(f"   └── 🌌 Space: '{space_name}' (ID: {space_id})")

                folderless_lists = self.get_folderless_lists(space_id)
                for fl in folderless_lists:
                    print(f"       ├── 📋 [Direct List] '{fl.get('name')}' (ID: {fl.get('id')})")

                folders = self.get_folders(space_id)
                for folder in folders:
                    folder_id = folder.get("id")
                    folder_name = folder.get("name")
                    print(f"       └── 📁 Folder: '{folder_name}' (ID: {folder_name})")

                    lists = self.get_lists_in_folder(folder_id)
                    for l in lists:
                        print(f"           └── 📋 [List] '{l.get('name')}' (ID: {l.get('id')})")

    def parse_and_show_activities(self, list_id: str, max_comments: int = 3, comment_delay: float = 0.1) -> List[Dict[str, Any]]:
        """
        Extracts tasks one by one, including Start Date, dependencies, and comments, printing a formatted report.
        """
        raw_tasks = self.get_tasks_in_list(list_id)
        if not raw_tasks:
            print(f"⚠️ No activities found in List ID: {list_id}")
            return []

        structured_activities = []

        print(f"\n======================================================================")
        print(f"📋 DETAILED ACTIVITY BREAKDOWN - LIST ID: {list_id}")
        print(f"======================================================================\n")

        for idx, task in enumerate(raw_tasks, start=1):
            task_id = task.get("id")
            name = task.get("name", "Untitled")
            status = task.get("status", {}).get("status", "N/A").upper()

            assignees = [user.get("username") or user.get("email") for user in task.get("assignees", [])]
            assignees_str = ", ".join(assignees) if assignees else "Unassigned"

            start_date_raw = task.get("start_date")
            start_date_str = format_timestamp(start_date_raw) if start_date_raw else "No start date"

            due_date_raw = task.get("due_date")
            due_date_str = format_timestamp(due_date_raw) if due_date_raw else "No due date"

            priority_data = task.get("priority")
            priority = priority_data.get("priority", "Medium").capitalize() if priority_data else "No priority"

            desc = (task.get("description") or "").strip()
            desc_preview = (desc[:120] + "...") if len(desc) > 120 else (desc or "No description")

            # Extract parent_id (Hierarchy: Subtasks vs Parent Tasks)
            parent_raw = task.get("parent")
            parent_id = None
            if isinstance(parent_raw, dict):
                parent_id = parent_raw.get("id")
            elif parent_raw and str(parent_raw).strip().lower() not in ["none", "null"]:
                parent_id = str(parent_raw).strip()

            # Extract dependencies (Blocked by / Blocking)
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
                print(f"   💬 Comments: No comments registered")

            print(f"{'-'*70}")

            structured_activities.append({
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
                "dependencies_raw": dep_info["raw_dependencies"]
            })

        return structured_activities
