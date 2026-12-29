"""
Business logic for discovering Forgejo repositories, creating/updating Forgejo Issues from ClickUp
and Excel tasks routed by Area/Tags, and syncing the 7-stage Forgejo Gitflow lifecycle into ClickUp.
"""

import json
import os
from typing import Any, Dict, Iterable, List, Optional, Tuple

from modules.clickup.repository import ClickUpRepository
from modules.config import get_config_mappings, resolve_config_path
from modules.forgejo.repository import ForgejoRepository
from modules.forgejo.utils import (
    STAGE_RANK,
    ForgejoGitActivityMatch,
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
    clickup_assignees: List[Dict[str, Any]],
    collaborators: List[Dict[str, Any]],
    global_email_map: Optional[Dict[str, str]] = None,
) -> List[str]:
    """
    Maps ClickUp assignee emails/names to valid Forgejo assignable logins for the target repo.
    Supports exact email (e.g. hiram.brizuela@mxmart.mx -> 'Hiram'), email prefix ('cesar.garcia'),
    and full-name fallback.
    """
    by_login: Dict[str, str] = {}
    by_email: Dict[str, str] = {}
    by_name: Dict[str, str] = {}
    for col in collaborators:
        login = str(col.get("login") or "").strip()
        if not login:
            continue
        by_login[login.lower()] = login
        col_email = str(col.get("email") or "").strip().lower()
        if col_email and "noreply" not in col_email:
            by_email[col_email] = login
        full_name = normalize_text_key(str(col.get("full_name") or ""))
        if full_name:
            by_name[full_name] = login

    matched: List[str] = []
    for cu_user in clickup_assignees or []:
        email = str(cu_user.get("email") or "").strip().lower()
        local_part = email.split("@")[0] if "@" in email else ""
        uname = normalize_text_key(str(cu_user.get("username") or ""))

        login_found = None
        if email and email in by_email:
            login_found = by_email[email]
        elif email and global_email_map and email in global_email_map:
            candidate_login = global_email_map[email]
            if candidate_login.lower() in by_login:
                login_found = by_login[candidate_login.lower()]
        elif local_part and local_part in by_login:
            login_found = by_login[local_part]
        elif uname and uname in by_name:
            login_found = by_name[uname]

        if login_found and login_found not in matched:
            matched.append(login_found)
    return matched


def find_existing_issue_for_task(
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
        if norm_task_name and ititle.lower() == norm_task_name:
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

    existing = find_existing_issue_for_task(task_id, task_name, repo_issues)
    if existing:
        return None

    if collab_cache is not None and target_repo in collab_cache:
        collabs = collab_cache[target_repo]
    else:
        collabs = fg_repo.list_repo_collaborators(target_repo)
        if collab_cache is not None:
            collab_cache[target_repo] = collabs

    if collab_cache is not None and "__email_map__" in collab_cache:
        email_map = collab_cache["__email_map__"]  # type: ignore[assignment]
    else:
        email_map = fg_repo.list_all_users_email_map()
        if collab_cache is not None:
            collab_cache["__email_map__"] = email_map  # type: ignore[assignment]

    fg_assignees = _resolve_forgejo_assignees(
        clickup_assignees or [],
        collabs,
        global_email_map=email_map,  # type: ignore[arg-type]
    )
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


def sync_updated_task_to_forgejo_issue(
    fg_repo: ForgejoRepository,
    cu_repo: ClickUpRepository,
    list_cfg: Dict[str, Any],
    task_id: str,
    task_name: str,
    new_markdown_description: str,
    tags_or_areas: Iterable[str],
    clickup_assignees: Optional[List[Dict[str, Any]]] = None,
    due_date_ms: Optional[Any] = None,
    issues_cache: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    collab_cache: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Updates the corresponding Forgejo Issue body/title when a ClickUp story is updated
    (or creates the Issue if the task is a code area and did not have one yet).
    """
    repos: List[str] = [r for r in (list_cfg.get("forgejo_repos") or []) if r]
    if not repos and list_cfg.get("forgejo_repo"):
        repos = [list_cfg["forgejo_repo"]]
    if not repos:
        return None

    preferred_repo = resolve_target_forgejo_repo(tags_or_areas, task_name, list_cfg)
    if not preferred_repo:
        return None

    search_order: List[str] = []
    if preferred_repo in repos:
        search_order.append(preferred_repo)
    for r in repos:
        if r not in search_order:
            search_order.append(r)

    for repo_name in search_order:
        if issues_cache is not None and repo_name in issues_cache:
            repo_issues = issues_cache[repo_name]
        else:
            repo_issues = fg_repo.list_repo_issues(repo_name, state="all")
            if issues_cache is not None:
                issues_cache[repo_name] = repo_issues

        existing = find_existing_issue_for_task(task_id, task_name, repo_issues)
        if existing and existing.get("number"):
            issue_num = int(existing["number"])
            new_body = build_forgejo_issue_body(new_markdown_description, task_id)
            updated = fg_repo.update_issue(
                full_name=repo_name,
                issue_number=issue_num,
                body=new_body,
                title=task_name or None,
            )
            if updated:
                existing["body"] = new_body
                if task_name:
                    existing["title"] = task_name
                print(f"  └ 🔧 Forgejo Issue #{issue_num} in '{repo_name}' updated successfully.")
            return updated

    # If not found yet and it maps to an engineering repository, create it so it stays in sync
    if preferred_repo:
        return create_single_forgejo_issue_for_task(
            fg_repo=fg_repo,
            cu_repo=cu_repo,
            list_cfg=list_cfg,
            task_id=task_id,
            task_name=task_name,
            markdown_description=new_markdown_description,
            tags_or_areas=tags_or_areas,
            clickup_assignees=clickup_assignees,
            due_date_ms=due_date_ms,
            issues_cache=issues_cache,
            collab_cache=collab_cache,
            comment_clickup=True,
        )
    return None


def _resolve_list_closed_status_name(cu_repo: ClickUpRepository, list_id: str) -> str:
    """Inspects ClickUp list metadata to choose 'finalizado' or 'completado' accurately."""
    details = cu_repo.get_list_details(list_id)
    if details and isinstance(details.get("statuses"), list):
        closed_statuses = [
            str(s.get("status") or "").strip()
            for s in details["statuses"]
            if str(s.get("type") or "").lower() == "closed" and s.get("status")
        ]
        if closed_statuses:
            return closed_statuses[0]
    return "finalizado"


def _build_stage_comment(match: ForgejoGitActivityMatch) -> Tuple[str, str]:
    """Returns (dedup_marker, formatted_comment_text) for a 7-stage Gitflow match."""
    pct = int(round(match.progress_ratio * 100))
    if match.stage == "in_prod":
        url = (
            match.pr_url or match.branch_url or f"https://forgejo.mxmart.mx/{match.repo_full_name}"
        )
        marker = f"[Forgejo:in_prod:{match.repo_full_name}]"
        return (
            marker,
            f"🏁 [Forgejo | {pct}%] Cambios fusionados en producción/main en {match.repo_full_name}: {url} {marker}",
        )
    if match.stage == "pr_open_prod":
        url = match.release_pr_url or match.pr_url or ""
        rel_num = match.release_pr_number or match.pr_number
        marker = f"[Forgejo:pr_open_prod:{match.repo_full_name}:#{rel_num}]"
        return (
            marker,
            f"📦 [Forgejo | {pct}%] Incluido en PR #{rel_num} hacia prod/main en {match.repo_full_name}: {url} {marker}",
        )
    if match.stage == "in_qa":
        url = match.pr_url or f"https://forgejo.mxmart.mx/{match.repo_full_name}"
        marker = f"[Forgejo:in_qa:{match.repo_full_name}]"
        return (
            marker,
            f"🧪 [Forgejo | {pct}%] Commits promovidos de dev a QA en {match.repo_full_name}: {url} {marker}",
        )
    if match.stage == "merged_dev":
        url = match.pr_url or ""
        marker = f"[Forgejo:merged_dev:{match.repo_full_name}:#{match.pr_number}]"
        return (
            marker,
            f"🚀 [Forgejo | {pct}%] PR #{match.pr_number} fusionado en dev en {match.repo_full_name}: {url} {marker}",
        )
    if match.stage == "pr_open_dev":
        url = match.pr_url or ""
        marker = f"[Forgejo:pr_open_dev:{match.repo_full_name}:#{match.pr_number}]"
        return (
            marker,
            f"🔀 [Forgejo | {pct}% TESTING] PR #{match.pr_number} abierto hacia dev en {match.repo_full_name}: {url} {marker}",
        )

    url = match.branch_url or ""
    marker = f"[Forgejo:branch:{match.repo_full_name}:{match.branch_name}]"
    return (
        marker,
        f"🌿 [Forgejo | {pct}%] Rama '{match.branch_name}' creada en {match.repo_full_name}: {url} {marker}",
    )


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
            if find_existing_issue_for_task(tid, tname, issues_cache[target_repo]):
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
    comment_clickup: bool = True,
    config_file: Optional[str] = None,
    dry_run: bool = False,
) -> None:
    """
    Evaluates the 7-stage Gitflow lifecycle across Forgejo Issues, Branches, PRs, and environment
    promotion branches (dev -> QA -> prod/main) and updates ClickUp statuses & comments.
    """
    print(f"\n--- Mode: Syncing Forgejo 7-Stage Gitflow ➡️ ClickUp ({len(list_ids)} List(s)) ---")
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
    ancestry_memo: Dict[Tuple[str, str, str], bool] = {}

    def make_ancestry_checker(repo_full_name: str):
        def _checker(target_ref: str, commit_sha: str) -> bool:
            key = (repo_full_name, target_ref, commit_sha)
            if key not in ancestry_memo:
                ancestry_memo[key] = fg_repo.is_commit_in_ref(
                    repo_full_name, target_ref, commit_sha
                )
            return ancestry_memo[key]

        return _checker

    for list_id in list_ids:
        list_cfg = cfg_map.get(list_id, {})
        repos: List[str] = list_cfg.get("forgejo_repos") or []
        if not repos:
            print(f"⚠️ List '{list_id}' has no 'forgejo_repos' configured. Skipping.")
            continue

        closed_status_name = _resolve_list_closed_status_name(cu_repo, list_id)
        print(
            f"\n📌 Checking 7-stage Forgejo pipeline for List '{list_cfg.get('list_name') or list_id}' "
            f"({list_id}) [100% status: '{closed_status_name}']..."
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

            best_match: Optional[ForgejoGitActivityMatch] = None

            for rname in candidate_repos:
                if not rname or rname not in repo_git_cache:
                    continue
                cache = repo_git_cache[rname]
                matched_issue = find_existing_issue_for_task(tid, tname, cache["issues"])
                activity = match_repo_git_activity(
                    repo_full_name=rname,
                    repo_html_url=cache["html_url"],
                    clickup_task_id=tid,
                    task_name=tname,
                    matched_issue=matched_issue,
                    branches=cache["branches"],
                    pulls=cache["pulls"],
                    is_commit_in_ref_fn=make_ancestry_checker(rname),
                    closed_status_name=closed_status_name,
                )
                if activity and (
                    best_match is None or STAGE_RANK[activity.stage] > STAGE_RANK[best_match.stage]
                ):
                    best_match = activity

            if not best_match:
                continue

            matched_activity_count += 1
            needs_status_advance = should_advance_clickup_status(
                curr_status, best_match.target_status
            )
            pct = int(round(best_match.progress_ratio * 100))
            detail_label = (
                f"{best_match.stage} ({pct}%) | PR #{best_match.pr_number}"
                if best_match.pr_number
                else f"{best_match.stage} ({pct}%) | Branch '{best_match.branch_name}'"
            )

            if not needs_status_advance:
                continue

            if dry_run:
                print(
                    f"   🧪 [DRY RUN] Task '{tname[:48]}' ({tid}): "
                    f"'{curr_status}' ➡️ '{best_match.target_status}' [{detail_label}] via {best_match.repo_full_name}"
                )
                updated_count += 1
                continue

            status_ok = cu_repo.update_task_status(tid, best_match.target_status)
            if status_ok:
                updated_count += 1
                print(
                    f"   ✅ Updated ClickUp '{tname[:48]}' ({tid}): "
                    f"'{curr_status}' ➡️ '{best_match.target_status}' [{detail_label}]"
                )

            if status_ok and comment_clickup:
                marker, msg = _build_stage_comment(best_match)
                existing_comments = cu_repo.get_task_comments(tid)
                existing_texts = "\n".join(
                    str(c.get("comment_text") or "") for c in existing_comments
                )
                target_url = (
                    best_match.release_pr_url or best_match.pr_url or best_match.branch_url or ""
                )
                if marker not in existing_texts and (
                    not target_url or target_url not in existing_texts
                ):
                    cu_repo.add_task_comment(tid, msg)

        print(
            f"📊 Summary for List {list_id}: "
            f"Matched Git Activity={matched_activity_count} | Statuses Advanced={updated_count}"
        )
