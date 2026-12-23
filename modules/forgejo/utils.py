"""
Pure stateless helpers for routing ClickUp tasks to Forgejo repositories by Area/Tags,
extracting ClickUp/Issue identifiers, and matching Branches & Pull Requests to ClickUp lifecycle stages.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional

from modules.constants import STATUS_MAP_CLICKUP_TO_EXCEL, STATUS_PROGRESS_MAP

TITLE_CODE_PATTERN = re.compile(r"^([A-Za-z0-9]+-[A-Za-z0-9]+-\d+(?:\.\d+)?)\b")
CLICKUP_MARKER_PATTERN = re.compile(
    r"(?:clickup-task-id:\s*|app\.clickup\.com/t/)([a-zA-Z0-9]+)", re.IGNORECASE
)

SKIPPED_NON_CODE_AREAS = {
    "analisis y diseno",
    "diseno",
    "ux/ui",
    "gestion del proyecto",
    "gestion",
    "pm",
    "qa",
}

AREA_CANONICAL_ALIASES: Dict[str, str] = {
    "frontend": "frontend",
    "front": "frontend",
    "front-end": "frontend",
    "web": "frontend",
    "maquetado": "frontend",
    "backend": "backend",
    "back": "backend",
    "back-end": "backend",
    "api": "backend",
    "ia": "backend",
    "inteligencia artificial": "backend",
    "base de datos": "base de datos",
    "bases de datos": "base de datos",
    "bd": "base de datos",
    "db": "base de datos",
    "database": "base de datos",
    "sql": "base de datos",
    "modelo de datos": "base de datos",
    "infraestructura": "infraestructura",
    "infra": "infraestructura",
    "devops": "infraestructura",
    "iac": "infraestructura",
    "cloud": "infraestructura",
    "ciberseguridad": "infraestructura",
    "seguridad": "infraestructura",
}

SHARED_BASE_BRANCHES = {
    "main",
    "master",
    "dev",
    "development",
    "qa",
    "staging",
    "prod",
    "production",
}


@dataclass(frozen=True)
class ForgejoGitActivityMatch:
    repo_full_name: str
    stage: str  # "branch" | "pr_open" | "pr_merged"
    target_status: str
    branch_name: Optional[str]
    branch_url: Optional[str]
    pr_number: Optional[int]
    pr_title: Optional[str]
    pr_url: Optional[str]
    issue_number: Optional[int]


def normalize_text_key(raw: str) -> str:
    """Lowercases and strips accents for resilient Spanish area/tag matching."""
    if not raw:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(raw).strip().lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def extract_title_code(task_name: str) -> Optional[str]:
    """Extracts prefixes like 'MXC-REO-004', 'MXC-ADU-017.2', or 'SDG006-IMP-003'."""
    if not task_name:
        return None
    match = TITLE_CODE_PATTERN.match(task_name.strip())
    return match.group(1).upper() if match else None


def contains_exact_code(text: str, code: str) -> bool:
    """Checks for code match without partial decimal collisions (MXC-ADU-017 != MXC-ADU-017.2)."""
    if not text or not code:
        return False
    pattern = rf"(?<![A-Za-z0-9]){re.escape(code)}(?![A-Za-z0-9\.])"
    return bool(re.search(pattern, text, flags=re.IGNORECASE))


def extract_clickup_id_from_body(body: Optional[str]) -> Optional[str]:
    """Extracts the linked ClickUp Task ID from a Forgejo Issue or PR body."""
    if not body:
        return None
    match = CLICKUP_MARKER_PATTERN.search(body)
    return match.group(1).strip() if match else None


def build_forgejo_issue_body(markdown_desc: str, clickup_task_id: str) -> str:
    """Formats the Forgejo Issue body with a deterministic ClickUp traceability marker."""
    base = (markdown_desc or "").strip()
    footer = (
        f"\n\n---\n🔗 **ClickUp Task:** [{clickup_task_id}](https://app.clickup.com/t/{clickup_task_id})\n"
        f"<!-- clickup-task-id: {clickup_task_id} -->"
    )
    return f"{base}{footer}" if base else footer.lstrip()


def resolve_target_forgejo_repo(
    tags_or_areas: Iterable[str],
    task_name: str,
    list_cfg: Dict[str, Any],
) -> Optional[str]:
    """
    Routes a task to its target Forgejo 'owner/repo' using 'forgejo_area_map' / 'forgejo_repos',
    returning None for Management/Design/Milestone tasks.
    """
    clean_title = normalize_text_key(task_name)
    if (
        clean_title.startswith("hito ")
        or clean_title.startswith("hito ·")
        or "hito ·" in clean_title
    ):
        return None

    raw_area_map: Dict[str, str] = list_cfg.get("forgejo_area_map") or {}
    norm_area_map: Dict[str, str] = {normalize_text_key(k): v for k, v in raw_area_map.items() if v}
    repos: List[str] = [r for r in (list_cfg.get("forgejo_repos") or []) if r]
    if not repos and list_cfg.get("forgejo_repo"):
        repos = [list_cfg["forgejo_repo"]]
    if not repos:
        return None

    normalized_candidates = [normalize_text_key(x) for x in tags_or_areas if str(x).strip()]

    # First check if any tag/area maps to a canonical engineering area
    for candidate in normalized_candidates:
        if candidate in norm_area_map:
            return norm_area_map[candidate]

        canonical = AREA_CANONICAL_ALIASES.get(candidate)
        if canonical and canonical in norm_area_map:
            return norm_area_map[canonical]

        if canonical and len(repos) == 1:
            return repos[0]

        # Heuristic fallback across multiple repos if area_map wasn't explicitly set
        if canonical:
            for r in repos:
                rl = r.lower()
                if canonical == "frontend" and ("front" in rl or "web" in rl):
                    return r
                if canonical in {"backend", "base de datos"} and ("back" in rl or "api" in rl):
                    return r
                if canonical == "infraestructura" and ("infra" in rl or "iac" in rl):
                    return r

    # If the task explicitly has non-code areas (Design / PM / QA) and no code area matched -> skip
    if normalized_candidates and all(c in SKIPPED_NON_CODE_AREAS for c in normalized_candidates):
        return None

    # Single-repo project fallback only when not tagged as non-code
    if len(repos) == 1 and normalized_candidates:
        return repos[0]

    return None


def should_advance_clickup_status(current_status_raw: str, target_status_raw: str) -> bool:
    """
    Ensures Forgejo sync only advances task progress forward and never downgrades completed
    or blocked tasks (unless merging a PR).
    """
    curr_norm = (current_status_raw or "").strip().lower()
    targ_norm = (target_status_raw or "").strip().lower()
    if not targ_norm or curr_norm == targ_norm:
        return False

    curr_excel = STATUS_MAP_CLICKUP_TO_EXCEL.get(curr_norm, curr_norm.upper())
    targ_excel = STATUS_MAP_CLICKUP_TO_EXCEL.get(targ_norm, targ_norm.upper())

    if curr_excel in {"FINALIZADO", "COMPLETADO"}:
        return False
    if curr_excel in {"BLOQUEADO", "STOPPER D&A"} and targ_excel not in {
        "READY TO PUBLISH",
        "FINALIZADO",
        "COMPLETADO",
    }:
        return False

    curr_prog = STATUS_PROGRESS_MAP.get(curr_excel, 0.0)
    targ_prog = STATUS_PROGRESS_MAP.get(targ_excel, 0.0)
    return targ_prog > curr_prog


def match_repo_git_activity(
    repo_full_name: str,
    repo_html_url: str,
    clickup_task_id: str,
    task_name: str,
    matched_issue: Optional[Dict[str, Any]],
    branches: List[Dict[str, Any]],
    pulls: List[Dict[str, Any]],
    branch_status: str = "dev",
    pr_open_status: str = "en revisión (qa)",
    pr_merged_status: str = "ready to publish",
) -> Optional[ForgejoGitActivityMatch]:
    """
    Determines whether a ClickUp task has an associated feature branch, open PR, or merged PR
    in a given Forgejo repository via Issue ref, CLICKUP TITLE ID, Issue #number, or ClickUp ID.
    """
    title_code = extract_title_code(task_name)
    issue_num: Optional[int] = matched_issue.get("number") if matched_issue else None

    # 1. Identify linked feature branch(es)
    linked_branches: List[str] = []
    if matched_issue and matched_issue.get("ref"):
        ref_str = str(matched_issue["ref"]).strip()
        branch_from_ref = ref_str.removeprefix("refs/heads/")
        if branch_from_ref.lower() not in SHARED_BASE_BRANCHES:
            linked_branches.append(branch_from_ref)

    for br in branches:
        bname = str(br.get("name") or "").strip()
        if not bname or bname.lower() in SHARED_BASE_BRANCHES:
            continue
        if title_code and contains_exact_code(bname, title_code):
            if bname not in linked_branches:
                linked_branches.append(bname)
        elif clickup_task_id and clickup_task_id.lower() in bname.lower():
            if bname not in linked_branches:
                linked_branches.append(bname)
        elif issue_num is not None and re.search(
            rf"(?:^|/|issue[-_]?|#){issue_num}(?:[-_/]|$)", bname, flags=re.IGNORECASE
        ):
            if bname not in linked_branches:
                linked_branches.append(bname)

    # 2. Identify linked Pull Requests
    matched_prs: List[Dict[str, Any]] = []
    linked_branch_set = {b.lower() for b in linked_branches}

    for pr in pulls:
        head_ref = str((pr.get("head") or {}).get("ref") or "").strip()
        pr_title = str(pr.get("title") or "")
        pr_body = str(pr.get("body") or "")

        is_match = False
        if head_ref and head_ref.lower() in linked_branch_set:
            is_match = True
        elif title_code and (
            contains_exact_code(head_ref, title_code)
            or contains_exact_code(pr_title, title_code)
            or contains_exact_code(pr_body, title_code)
        ):
            is_match = True
        elif extract_clickup_id_from_body(pr_body) == clickup_task_id:
            is_match = True
        elif issue_num is not None and re.search(
            rf"(?:closes|fixes|resolves|refs?)?\s*#{issue_num}\b",
            f"{pr_title}\n{pr_body}",
            flags=re.IGNORECASE,
        ):
            is_match = True

        if is_match:
            matched_prs.append(pr)

    base_web = (
        repo_html_url.rstrip("/")
        if repo_html_url
        else f"https://forgejo.mxmart.mx/{repo_full_name}"
    )
    primary_branch = linked_branches[0] if linked_branches else None
    branch_url = f"{base_web}/src/branch/{primary_branch}" if primary_branch else None

    merged_prs = [p for p in matched_prs if p.get("merged")]
    if merged_prs:
        chosen = merged_prs[0]
        return ForgejoGitActivityMatch(
            repo_full_name=repo_full_name,
            stage="pr_merged",
            target_status=pr_merged_status,
            branch_name=primary_branch or (chosen.get("head") or {}).get("ref"),
            branch_url=branch_url,
            pr_number=chosen.get("number"),
            pr_title=chosen.get("title"),
            pr_url=chosen.get("html_url"),
            issue_number=issue_num,
        )

    open_prs = [p for p in matched_prs if str(p.get("state", "")).lower() == "open"]
    if open_prs:
        chosen = open_prs[0]
        return ForgejoGitActivityMatch(
            repo_full_name=repo_full_name,
            stage="pr_open",
            target_status=pr_open_status,
            branch_name=primary_branch or (chosen.get("head") or {}).get("ref"),
            branch_url=branch_url,
            pr_number=chosen.get("number"),
            pr_title=chosen.get("title"),
            pr_url=chosen.get("html_url"),
            issue_number=issue_num,
        )

    if primary_branch:
        return ForgejoGitActivityMatch(
            repo_full_name=repo_full_name,
            stage="branch",
            target_status=branch_status,
            branch_name=primary_branch,
            branch_url=branch_url,
            pr_number=None,
            pr_title=None,
            pr_url=None,
            issue_number=issue_num,
        )

    return None
