"""
Business logic for discovering Forgejo repositories, creating Forgejo Issues from ClickUp tasks
routed by Area/Tags, and syncing Forgejo Branch/PR activity back to ClickUp task statuses.
"""

import json
import os
from typing import Any, Dict, Iterable, List, Optional

from modules.clickup.repository import ClickUpRepository
from modules.config import get_config_mappings, resolve_config_path
from modules.forgejo.repository import ForgejoRepository
from modules.forgejo.utils import (
    build_forgejo_issue_body,
    extract_clickup_id_from_body,
    extract_title_code,
    match_repo_git_activity,
    normalize_text_key,
    resolve_target_forgejo_repo,
    should_advance_clickup_status,
)
from modules.utils import format_timestamp_date_only


def assign_repos_to_list_config(
    list_id: str,
    repo_full_names: List[str],
    config_file: Optional[str] = None,
) -> bool:
    """
    Updates the matching list_id entry in list_config.json with 'forgejo_repos',
    preserving all existing fields.
    """
    target_path = resolve_config_path(config_file)
    if not os.path.exists(target_path):
        print(f"❌ Configuration file '{target_path}' does not exist.")
        return False

    with open(target_path, "r", encoding="utf-8") as f:
        entries: List[Dict[str, Any]] = json.load(f)

    clean_repos = [r.strip() for r in repo_full_names if r.strip()]
    matched = False
    for entry in entries:
        if str(entry.get("list_id", "")).strip() == str(list_id).strip():
            entry["forgejo_repos"] = clean_repos
            if len(clean_repos) == 1:
                entry["forgejo_repo"] = clean_repos[0]
            elif "forgejo_repo" in entry and clean_repos:
                entry["forgejo_repo"] = clean_repos[0]
            matched = True
            break

    if not matched:
        print(f"❌ List ID '{list_id}' was not found in '{target_path}'.")
        return False

    with open(target_path, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=2, ensure_ascii=False)
        f.write("\n")

    return True


def list_forgejo_repos_service(
    query: Optional[str] = None,
    org: Optional[str] = None,
    assign_list_id: Optional[str] = None,
    repos_arg: Optional[str] = None,
    config_file: Optional[str] = None,
) -> None:
    """Lists accessible Forgejo repositories and optionally assigns selected repos to list_config.json."""
    repo_client = ForgejoRepository()

    try:
        user_info = repo_client.get_authenticated_user()
        print(
            f"🔐 Connected to Forgejo ({repo_client.base_url}) as user '{user_info.get('login')}'."
        )
        repos = repo_client.list_repositories(query=query, org=org)
    except (ValueError, PermissionError, RuntimeError) as err:
        print(f"❌ {err}")
        return

    if not repos:
        print("⚠️ No accessible Forgejo repositories found.")
        return

    print(f"\n📦 Found {len(repos)} accessible Forgejo repository(ies):\n")
    print(f"{'ID':<6} | {'Full Name (owner/repo)':<38} | {'Branch':<12} | {'Visibility':<10} | URL")
    print("-" * 108)
    for item in repos:
        rid = item.get("id", "")
        full_name = item.get("full_name", "")
        branch = item.get("default_branch") or "main"
        vis = "private" if item.get("private") else "public"
        url = item.get("html_url", "")
        print(f"{str(rid):<6} | {full_name:<38} | {branch:<12} | {vis:<10} | {url}")

    if assign_list_id and repos_arg:
        available_names = {str(r.get("full_name", "")).lower(): r.get("full_name") for r in repos}
        requested = [r.strip() for r in repos_arg.split(",") if r.strip()]
        resolved_names: List[str] = []
        missing: List[str] = []

        for req in requested:
            canonical = available_names.get(req.lower())
            if canonical:
                resolved_names.append(canonical)
            else:
                missing.append(req)

        if missing:
            print(f"\n❌ Repository(ies) not found in Forgejo: {', '.join(missing)}")
            return

        if assign_repos_to_list_config(
            list_id=assign_list_id, repo_full_names=resolved_names, config_file=config_file
        ):
            print(
                f"\n✅ Linked Forgejo repo(s) {resolved_names} to List ID '{assign_list_id}' in list_config.json."
            )


def _resolve_forgejo_assignees(
    clickup_assignees: List[Dict[str, Any]], collaborators: List[Dict[str, Any]]
) -> List[str]:
    """Maps ClickUp assignee emails/names to valid Forgejo collaborator logins."""
    by_login: Dict[str, str] = {}
    by_name: Dict[str, str] = {}
    for col in collaborators:
        login = str(col.get("login") or "").strip()
        if not login:
            continue
        by_login[login.lower()] = login
        full_name = normalize_text_key(str(col.get("full_name") or ""))
        if full_name:
            by_name[full_name] = login

    matched: List[str] = []
    for cu_user in clickup_assignees or []:
        email = str(cu_user.get("email") or "").strip().lower()
        local_part = email.split("@")[0] if "@" in email else ""
        uname = normalize_text_key(str(cu_user.get("username") or ""))

        login_found = None
        if local_part and local_part in by_login:
            login_found = by_login[local_part]
        elif uname and uname in by_name:
            login_found = by_name[uname]

        if login_found and login_found not in matched:
            matched.append(login_found)
    return matched


def _find_existing_issue_for_task(
    task_id: str, task_name: str, existing_issues: List[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    """Finds an already-created Forgejo Issue by ClickUp ID marker, Title Code, or exact title."""
    title_code = extract_title_code(task_name)
    norm_task_name = task_name.strip().lower()

    for issue in existing_issues:
        if extract_clickup_id_from_body(issue.get("body")) == task_id:
            return issue

    for issue in existing_issues:
        ititle = str(issue.get("title") or "").strip()
        if title_code and extract_title_code(ititle) == title_code:
            return issue
        if ititle.lower() == norm_task_name:
            return issue

    return None


def create_single_forgejo_issue_for_task(
    fg_repo: ForgejoRepository,
    cu_repo: ClickUpRepository,
    list_cfg: Dict[str, Any],
    task_id: str,
    task_name: str,
    markdown_description: str,
    tags_or_areas: Iterable[str],
    clickup_assignees: Optional[List[Dict[str, Any]]] = None,
    due_date_ms: Optional[Any] = None,
    issues_cache: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    collab_cache: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    comment_clickup: bool = True,
    dry_run: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Routes a single ClickUp task to its Forgejo repo (skipping Management/Design tasks),
    avoids duplicates, creates the Forgejo Issue, and comments back on ClickUp.
    """
    target_repo = resolve_target_forgejo_repo(tags_or_areas, task_name, list_cfg)
    if not target_repo:
        return None

    if issues_cache is not None and target_repo in issues_cache:
        repo_issues = issues_cache[target_repo]
    else:
        repo_issues = fg_repo.list_repo_issues(target_repo, state="all")
        if issues_cache is not None:
            issues_cache[target_repo] = repo_issues

    existing = _find_existing_issue_for_task(task_id, task_name, repo_issues)
    if existing:
        return None

    if collab_cache is not None and target_repo in collab_cache:
        collabs = collab_cache[target_repo]
    else:
        collabs = fg_repo.list_repo_collaborators(target_repo)
        if collab_cache is not None:
            collab_cache[target_repo] = collabs

    fg_assignees = _resolve_forgejo_assignees(clickup_assignees or [], collabs)
    due_str = format_timestamp_date_only(due_date_ms)
    due_iso = f"{due_str}T18:00:00Z" if due_str else None
    body = build_forgejo_issue_body(markdown_description, task_id)

    if dry_run:
        print(
            f"   🧪 [DRY RUN] Would create Issue in '{target_repo}': '{task_name[:65]}' "
            f"(Assignees: {fg_assignees or 'None'})"
        )
        return {"number": 0, "repo": target_repo, "dry_run": True}

    created = fg_repo.create_issue(
        full_name=target_repo,
        title=task_name,
        body=body,
        assignees=fg_assignees or None,
        due_date_iso=due_iso,
    )
    if created:
        repo_issues.append(created)
        issue_num = created.get("number")
        issue_url = created.get("html_url")
        print(f"   ✅ Created Forgejo Issue #{issue_num} in '{target_repo}': {issue_url}")
        if comment_clickup and issue_url:
            cu_repo.add_task_comment(
                task_id,
                f"🔧 [Forgejo] Issue #{issue_num} creado en {target_repo}: {issue_url}",
            )
    return created


def sync_clickup_to_forgejo_service(
    list_ids: List[str],
    limit: int = 30,
    include_closed: bool = False,
    comment_clickup: bool = True,
    config_file: Optional[str] = None,
    dry_run: bool = False,
) -> None:
    """
    Scans ClickUp tasks per configured list, routes engineering tasks (Frontend/Backend/DB/Infra)
    to their Forgejo repository, and creates missing Forgejo Issues idempotently.
    """
    print(f"\n--- Mode: Syncing ClickUp Tasks ➡️ Forgejo Issues ({len(list_ids)} List(s)) ---")
    fg_repo = ForgejoRepository()
    cu_repo = ClickUpRepository()
    cfg_map = get_config_mappings(config_file)

    try:
        user = fg_repo.get_authenticated_user()
        print(f"🔐 Connected to Forgejo as '{user.get('login')}'.")
    except (ValueError, PermissionError, RuntimeError) as err:
        print(f"❌ {err}")
        return

    issues_cache: Dict[str, List[Dict[str, Any]]] = {}
    collab_cache: Dict[str, List[Dict[str, Any]]] = {}

    for list_id in list_ids:
        list_cfg = cfg_map.get(list_id, {})
        repos = list_cfg.get("forgejo_repos") or []
        if not repos:
            print(
                f"⚠️ List '{list_id}' has no 'forgejo_repos' configured in list_config.json. Skipping."
            )
            continue

        print(
            f"\n📌 Processing List '{list_cfg.get('list_name') or list_id}' ({list_id}) -> Repos: {repos}"
        )
        tasks = cu_repo.get_tasks_in_list(
            list_id,
            include_subtasks=True,
            include_closed=include_closed,
            include_timl=True,
            include_markdown_description=True,
        )

        created_count = 0
        skipped_non_code = 0
        already_linked = 0

        for task in tasks:
            tid = str(task.get("id") or "").strip()
            tname = str(task.get("name") or "").strip()
            if not tid or not tname:
                continue

            status_type = str((task.get("status") or {}).get("type") or "").lower()
            status_name = str((task.get("status") or {}).get("status") or "").lower()
            if not include_closed and (
                status_type == "closed" or status_name in {"finalizado", "completado"}
            ):
                continue

            tag_names = [str(tg.get("name") or "") for tg in (task.get("tags") or [])]
            target_repo = resolve_target_forgejo_repo(tag_names, tname, list_cfg)
            if not target_repo:
                skipped_non_code += 1
                continue

            if target_repo not in issues_cache:
                issues_cache[target_repo] = fg_repo.list_repo_issues(target_repo, state="all")
            if _find_existing_issue_for_task(tid, tname, issues_cache[target_repo]):
                already_linked += 1
                continue

            md_desc = task.get("markdown_description") or task.get("description") or ""
            res = create_single_forgejo_issue_for_task(
                fg_repo=fg_repo,
                cu_repo=cu_repo,
                list_cfg=list_cfg,
                task_id=tid,
                task_name=tname,
                markdown_description=md_desc,
                tags_or_areas=tag_names,
                clickup_assignees=task.get("assignees") or [],
                due_date_ms=task.get("due_date"),
                issues_cache=issues_cache,
                collab_cache=collab_cache,
                comment_clickup=comment_clickup,
                dry_run=dry_run,
            )
            if res:
                created_count += 1
                if created_count >= limit:
                    print(
                        f"🛑 Reached limit of {limit} created Forgejo issue(s) for list {list_id}."
                    )
                    break

        print(
            f"📊 Summary for List {list_id}: "
            f"Created={created_count} | Already Linked={already_linked} | Omitted (Design/PM/Unmapped)={skipped_non_code}"
        )


def sync_forgejo_to_clickup_service(
    list_ids: List[str],
    branch_status: str = "dev",
    pr_open_status: str = "en revisión (qa)",
    pr_merged_status: str = "ready to publish",
    comment_clickup: bool = True,
    config_file: Optional[str] = None,
    dry_run: bool = False,
) -> None:
    """
    Inspects Forgejo Issues, Branches, and Pull Requests across configured repositories and
    advances matching ClickUp tasks when branches or PRs are created/merged.
    """
    print(f"\n--- Mode: Syncing Forgejo Branches & PRs ➡️ ClickUp ({len(list_ids)} List(s)) ---")
    fg_repo = ForgejoRepository()
    cu_repo = ClickUpRepository()
    cfg_map = get_config_mappings(config_file)

    try:
        user = fg_repo.get_authenticated_user()
        print(f"🔐 Connected to Forgejo as '{user.get('login')}'.")
    except (ValueError, PermissionError, RuntimeError) as err:
        print(f"❌ {err}")
        return

    repo_git_cache: Dict[str, Dict[str, Any]] = {}

    for list_id in list_ids:
        list_cfg = cfg_map.get(list_id, {})
        repos: List[str] = list_cfg.get("forgejo_repos") or []
        if not repos:
            print(f"⚠️ List '{list_id}' has no 'forgejo_repos' configured. Skipping.")
            continue

        print(
            f"\n📌 Checking Forgejo activity for List '{list_cfg.get('list_name') or list_id}' ({list_id})..."
        )

        for rname in repos:
            if rname not in repo_git_cache:
                repo_git_cache[rname] = {
                    "issues": fg_repo.list_repo_issues(rname, state="all"),
                    "branches": fg_repo.list_repo_branches(rname),
                    "pulls": fg_repo.list_repo_pulls(rname, state="all"),
                    "html_url": f"https://forgejo.mxmart.mx/{rname}",
                }

        tasks = cu_repo.get_tasks_in_list(
            list_id, include_subtasks=True, include_closed=True, include_timl=True
        )

        updated_count = 0
        matched_activity_count = 0

        for task in tasks:
            tid = str(task.get("id") or "").strip()
            tname = str(task.get("name") or "").strip()
            if not tid or not tname:
                continue

            curr_status = str((task.get("status") or {}).get("status") or "").strip()
            tag_names = [str(tg.get("name") or "") for tg in (task.get("tags") or [])]
            preferred_repo = resolve_target_forgejo_repo(tag_names, tname, list_cfg)

            candidate_repos = [preferred_repo] if preferred_repo in repos else list(repos)
            for r in repos:
                if r not in candidate_repos:
                    candidate_repos.append(r)

            best_match = None
            stage_rank = {"branch": 1, "pr_open": 2, "pr_merged": 3}

            for rname in candidate_repos:
                if not rname or rname not in repo_git_cache:
                    continue
                cache = repo_git_cache[rname]
                matched_issue = _find_existing_issue_for_task(tid, tname, cache["issues"])
                activity = match_repo_git_activity(
                    repo_full_name=rname,
                    repo_html_url=cache["html_url"],
                    clickup_task_id=tid,
                    task_name=tname,
                    matched_issue=matched_issue,
                    branches=cache["branches"],
                    pulls=cache["pulls"],
                    branch_status=branch_status,
                    pr_open_status=pr_open_status,
                    pr_merged_status=pr_merged_status,
                )
                if activity and (
                    best_match is None or stage_rank[activity.stage] > stage_rank[best_match.stage]
                ):
                    best_match = activity

            if not best_match:
                continue

            matched_activity_count += 1
            needs_status_advance = should_advance_clickup_status(
                curr_status, best_match.target_status
            )

            if not needs_status_advance:
                continue

            detail_label = (
                f"PR #{best_match.pr_number} ({best_match.stage})"
                if best_match.pr_number
                else f"Branch '{best_match.branch_name}'"
            )

            if dry_run:
                print(
                    f"   🧪 [DRY RUN] Task '{tname[:50]}' ({tid}): "
                    f"'{curr_status}' ➡️ '{best_match.target_status}' via {best_match.repo_full_name} [{detail_label}]"
                )
                updated_count += 1
                continue

            if cu_repo.update_task_status(tid, best_match.target_status):
                updated_count += 1
                print(
                    f"   ✅ Updated ClickUp '{tname[:50]}' ({tid}): "
                    f"'{curr_status}' ➡️ '{best_match.target_status}' [{detail_label}]"
                )
                if comment_clickup:
                    existing_comments = cu_repo.get_task_comments(tid)
                    existing_texts = "\n".join(
                        str(c.get("comment_text") or "") for c in existing_comments
                    )
                    target_url = best_match.pr_url or best_match.branch_url or ""
                    if target_url and target_url not in existing_texts:
                        if best_match.stage == "pr_merged":
                            msg = (
                                f"🚀 [Forgejo] PR #{best_match.pr_number} fusionado en "
                                f"{best_match.repo_full_name}: {target_url}"
                            )
                        elif best_match.stage == "pr_open":
                            msg = (
                                f"🔀 [Forgejo] PR #{best_match.pr_number} abierto en "
                                f"{best_match.repo_full_name}: {target_url}"
                            )
                        else:
                            msg = (
                                f"🌿 [Forgejo] Rama '{best_match.branch_name}' detectada en "
                                f"{best_match.repo_full_name}: {target_url}"
                            )
                        cu_repo.add_task_comment(tid, msg)

        print(
            f"📊 Summary for List {list_id}: "
            f"Matched Git Activity={matched_activity_count} | Statuses Advanced={updated_count}"
        )
