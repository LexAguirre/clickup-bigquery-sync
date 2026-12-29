"""
Forgejo REST API v1 Repository for authentication, repository discovery, issues, and pulls.
"""

import time
from typing import Any, Dict, List, Optional, Tuple

import requests

from modules.config import (
    FORGEJO_BASE_URL,
    FORGEJO_PASSWORD,
    FORGEJO_TOKEN,
    FORGEJO_USERNAME,
)
from modules.error_messages import ERR_MISSING_FORGEJO_CREDS


class ForgejoRepository:
    """Handles HTTP communication with Forgejo / Gitea REST API v1."""

    def __init__(
        self,
        base_url: str = FORGEJO_BASE_URL,
        username: Optional[str] = None,
        password: Optional[str] = None,
        token: Optional[str] = None,
    ):
        self.base_url = (base_url or FORGEJO_BASE_URL).rstrip("/")
        self.username = username if username is not None else FORGEJO_USERNAME
        self.password = password if password is not None else FORGEJO_PASSWORD
        self.token = token if token is not None else FORGEJO_TOKEN

    def _get_auth_and_headers(self) -> Tuple[Optional[Tuple[str, str]], Dict[str, str]]:
        headers: Dict[str, str] = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"token {self.token}"
            return None, headers
        if self.username and self.password:
            return (self.username, self.password), headers
        raise ValueError(ERR_MISSING_FORGEJO_CREDS)

    def _request_with_retry(
        self,
        method: str,
        endpoint: str,
        max_retries: int = 3,
        backoff_factor: float = 2.0,
        **kwargs,
    ) -> requests.Response:
        auth, headers = self._get_auth_and_headers()
        extra_headers = kwargs.pop("headers", None)
        if extra_headers:
            headers.update(extra_headers)

        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        delay = 1.0
        last_resp: Optional[requests.Response] = None

        for attempt in range(1, max_retries + 1):
            last_resp = requests.request(
                method, url, auth=auth, headers=headers, timeout=20, **kwargs
            )
            if last_resp.status_code in {429, 502, 503, 504} and attempt < max_retries:
                time.sleep(delay)
                delay *= backoff_factor
                continue
            return last_resp

        assert last_resp is not None
        return last_resp

    @staticmethod
    def _raise_for_auth_error(resp: requests.Response) -> None:
        if resp.status_code in {401, 403}:
            msg = resp.text
            try:
                msg = resp.json().get("message", resp.text)
            except Exception:
                pass
            if "must change your password" in str(msg).lower():
                raise PermissionError(
                    f"Forgejo rejected API access (HTTP 403): {msg}. "
                    "Sign in via browser once to change the temporary password, then update .env."
                )
            raise PermissionError(
                f"Forgejo authentication/authorization error ({resp.status_code}): {msg}"
            )

    def get_authenticated_user(self) -> Dict[str, Any]:
        """Returns the profile of the currently authenticated Forgejo user."""
        resp = self._request_with_retry("GET", "/user")
        self._raise_for_auth_error(resp)
        resp.raise_for_status()
        return resp.json()

    def list_repositories(
        self, query: Optional[str] = None, org: Optional[str] = None, page_limit: int = 50
    ) -> List[Dict[str, Any]]:
        """Lists all accessible repositories (optionally filtered by search query or organization)."""
        repos_by_id: Dict[int, Dict[str, Any]] = {}
        page = 1

        while True:
            if org:
                resp = self._request_with_retry(
                    "GET", f"/orgs/{org}/repos", params={"limit": page_limit, "page": page}
                )
            else:
                params: Dict[str, Any] = {"limit": page_limit, "page": page}
                if query:
                    params["q"] = query
                resp = self._request_with_retry("GET", "/repos/search", params=params)

            self._raise_for_auth_error(resp)
            if resp.status_code != 200:
                raise RuntimeError(
                    f"Failed fetching Forgejo repositories [{resp.status_code}]: {resp.text}"
                )

            payload = resp.json()
            items = payload.get("data", []) if isinstance(payload, dict) else payload
            if not items:
                break

            for repo in items:
                rid = repo.get("id")
                if rid is not None:
                    repos_by_id[int(rid)] = repo

            if len(items) < page_limit:
                break
            page += 1

        return sorted(repos_by_id.values(), key=lambda r: str(r.get("full_name", "")).lower())

    def _paginate_repo_items(
        self, full_name: str, sub_path: str, extra_params: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        items_all: List[Dict[str, Any]] = []
        page = 1
        limit = 50
        while True:
            params: Dict[str, Any] = {"limit": limit, "page": page}
            if extra_params:
                params.update(extra_params)
            resp = self._request_with_retry("GET", f"/repos/{full_name}/{sub_path}", params=params)
            self._raise_for_auth_error(resp)
            if resp.status_code != 200:
                print(
                    f"⚠️ Forgejo GET /repos/{full_name}/{sub_path} returned {resp.status_code}: {resp.text[:160]}"
                )
                break
            batch = resp.json()
            if not isinstance(batch, list) or not batch:
                break
            items_all.extend(batch)
            if len(batch) < limit:
                break
            page += 1
        return items_all

    def list_repo_issues(self, full_name: str, state: str = "all") -> List[Dict[str, Any]]:
        """Lists pure Issues (excluding Pull Requests) in a repository."""
        raw = self._paginate_repo_items(full_name, "issues", {"state": state, "type": "issues"})
        return [item for item in raw if not item.get("pull_request")]

    def list_repo_branches(self, full_name: str) -> List[Dict[str, Any]]:
        """Lists all branches in a repository."""
        return self._paginate_repo_items(full_name, "branches")

    def list_repo_pulls(self, full_name: str, state: str = "all") -> List[Dict[str, Any]]:
        """Lists Pull Requests in a repository."""
        return self._paginate_repo_items(full_name, "pulls", {"state": state})

    def list_repo_collaborators(self, full_name: str) -> List[Dict[str, Any]]:
        """
        Lists all users who can be assigned Issues in a repository via `/assignees`
        (includes both Organization Team members and direct collaborators).
        """
        resp = self._request_with_retry("GET", f"/repos/{full_name}/assignees")
        self._raise_for_auth_error(resp)
        if resp.status_code == 200 and isinstance(resp.json(), list):
            return resp.json()
        return self._paginate_repo_items(full_name, "collaborators")

    def list_all_users_email_map(self) -> Dict[str, str]:
        """Builds an email -> Forgejo login map via /users/search (resolves aliases like Hiram)."""
        resp = self._request_with_retry("GET", "/users/search", params={"limit": 100})
        if resp.status_code != 200:
            return {}
        data = resp.json()
        users = data.get("data", []) if isinstance(data, dict) else []
        email_map: Dict[str, str] = {}
        for u in users:
            login = str(u.get("login") or "").strip()
            email = str(u.get("email") or "").strip().lower()
            if login and email and "noreply" not in email:
                email_map[email] = login
        return email_map

    def create_issue(
        self,
        full_name: str,
        title: str,
        body: str,
        assignees: Optional[List[str]] = None,
        due_date_iso: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Creates a new Issue in the specified Forgejo repository ('owner/repo')."""
        payload: Dict[str, Any] = {"title": title, "body": body}
        if assignees:
            payload["assignees"] = assignees
        if due_date_iso:
            payload["due_date"] = due_date_iso

        resp = self._request_with_retry("POST", f"/repos/{full_name}/issues", json=payload)
        self._raise_for_auth_error(resp)
        if resp.status_code in {200, 201}:
            return resp.json()
        print(
            f"❌ Failed creating Forgejo issue in '{full_name}' [{resp.status_code}]: {resp.text[:200]}"
        )
        return None

    def update_issue(
        self,
        full_name: str,
        issue_number: int,
        body: Optional[str] = None,
        title: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Updates an existing Forgejo Issue's title and/or Markdown body via PATCH."""
        payload: Dict[str, Any] = {}
        if title is not None:
            payload["title"] = title
        if body is not None:
            payload["body"] = body
        if not payload:
            return None

        resp = self._request_with_retry(
            "PATCH", f"/repos/{full_name}/issues/{int(issue_number)}", json=payload
        )
        self._raise_for_auth_error(resp)
        if resp.status_code in {200, 201}:
            return resp.json()
        print(
            f"❌ Failed updating Forgejo issue #{issue_number} in '{full_name}' "
            f"[{resp.status_code}]: {resp.text[:200]}"
        )
        return None

    def is_commit_in_ref(self, full_name: str, target_ref: str, commit_sha: str) -> bool:
        """
        Returns True if `commit_sha` is an ancestor of (contained in) `target_ref`
        by checking Forgejo's `/compare/{target_ref}...{commit_sha}` (`total_commits == 0`).
        """
        if not target_ref or not commit_sha:
            return False
        resp = self._request_with_retry(
            "GET", f"/repos/{full_name}/compare/{target_ref}...{commit_sha}"
        )
        if resp.status_code != 200:
            return False
        try:
            data = resp.json()
            return int(data.get("total_commits", 1)) == 0
        except Exception:
            return False
