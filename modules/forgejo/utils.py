"""
Pure stateless helpers for routing ClickUp tasks to Forgejo repositories by Area/Tags,
extracting ClickUp/Issue identifiers, and evaluating the Gitflow status lifecycle:
  0%   TICKETS / PENDIENTE : Issue / Task without feature branch
  20%  EN PROCESO          : Feature branch created
  40%  TESTING             : Open PR targeting dev/development
  60%  DOCUMENTANDO        : Manual ClickUp status (preserved against lower stages)
  70%  DEV                 : PR merged into dev/development (not yet in QA or prod)
  80%  EN REVISIÓN (QA)    : Merged commit promoted into QA/qa/staging branch
  95%  READY TO PUBLISH    : Open release PR targeting prod/main containing the commit
  100% FINALIZADO / COMPLETADO : Commit merged into prod/main branch
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional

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
    "base de datos",
    "bases de datos",
    "bd",
    "db",
    "database",
    "sql",
    "modelo de datos",
    "data & analytics",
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
    "ai": "backend",
    "inteligencia artificial": "backend",
    "infraestructura": "infraestructura",
    "infra": "infraestructura",
    "devops": "infraestructura",
    "iac": "infraestructura",
    "cloud": "infraestructura",
    "ciberseguridad": "infraestructura",
    "seguridad": "infraestructura",
}

DEV_BRANCH_CANDIDATES = ("dev", "development", "develop")
QA_BRANCH_CANDIDATES = ("qa", "staging", "test")
PROD_BRANCH_CANDIDATES = ("prod", "production", "main", "master")

SHARED_BASE_BRANCHES = {
    *DEV_BRANCH_CANDIDATES,
    *QA_BRANCH_CANDIDATES,
    *PROD_BRANCH_CANDIDATES,
    "dev-to-qa",
    "qa-to-main",
}

STAGE_RANK: Dict[str, int] = {
    "branch": 1,  # 20% - EN PROCESO (branch created)
    "pr_open_dev": 2,  # 40% - TESTING (PR open to dev)
    "merged_dev": 3,  # 70% - DEV (PR merged to dev)
    "in_qa": 4,  # 80% - EN REVISIÓN (QA) (commits promoted to QA)
    "pr_open_prod": 5,  # 95% - READY TO PUBLISH (PR open to prod/main)
    "in_prod": 6,  # 100% - FINALIZADO / COMPLETADO (merged to prod/main)
}


@dataclass(frozen=True)
class RepoEnvBranches:
    dev_branch: Optional[str]
    qa_branch: Optional[str]
    prod_branch: Optional[str]


@dataclass(frozen=True)
class ForgejoGitActivityMatch:
    repo_full_name: str
    stage: str
    target_status: str
    progress_ratio: float
    branch_name: Optional[str]
    branch_url: Optional[str]
    pr_number: Optional[int]
    pr_title: Optional[str]
    pr_url: Optional[str]
    release_pr_number: Optional[int]
    release_pr_url: Optional[str]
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
    # Avoid appending duplicate footer if already present
    if clickup_task_id and extract_clickup_id_from_body(base) == clickup_task_id:
        return base
    footer = (
        f"\n\n---\n🔗 **ClickUp Task:** [{clickup_task_id}](https://app.clickup.com/t/{clickup_task_id})\n"
        f"<!-- clickup-task-id: {clickup_task_id} -->"
    )
    return f"{base}{footer}" if base else footer.lstrip()


def detect_repo_env_branches(branches: List[Dict[str, Any]]) -> RepoEnvBranches:
    """Identifies exact case-preserved dev, QA, and prod/main branch names present in a repo."""
    by_lower: Dict[str, str] = {}
    for b in branches:
        name = str(b.get("name") or "").strip()
        if name:
            by_lower[name.lower()] = name

    dev_b = next((by_lower[c] for c in DEV_BRANCH_CANDIDATES if c in by_lower), None)
    qa_b = next((by_lower[c] for c in QA_BRANCH_CANDIDATES if c in by_lower), None)
    prod_b = next((by_lower[c] for c in PROD_BRANCH_CANDIDATES if c in by_lower), None)
    return RepoEnvBranches(dev_branch=dev_b, qa_branch=qa_b, prod_branch=prod_b)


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

    for candidate in normalized_candidates:
        if candidate in SKIPPED_NON_CODE_AREAS:
            continue

        if candidate in norm_area_map:
            return norm_area_map[candidate]

        canonical = AREA_CANONICAL_ALIASES.get(candidate)
        if canonical and canonical in norm_area_map:
            return norm_area_map[canonical]

        if canonical and len(repos) == 1:
            return repos[0]

        if canonical:
            for r in repos:
                rl = r.lower()
                if canonical == "frontend" and ("front" in rl or "web" in rl):
                    return r
                if canonical == "backend" and ("back" in rl or "api" in rl):
                    return r
                if canonical == "infraestructura" and ("infra" in rl or "iac" in rl):
                    return r

    return None


def should_advance_clickup_status(current_status_raw: str, target_status_raw: str) -> bool:
    """
    Ensures Forgejo sync only advances task progress forward and never downgrades completed
    or blocked tasks (unless merging to ready-to-publish / finalizado).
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
    is_commit_in_ref_fn: Optional[Callable[[str, str], bool]] = None,
    closed_status_name: str = "finalizado",
) -> Optional[ForgejoGitActivityMatch]:
    """
    Evaluates the Gitflow lifecycle for a task against a Forgejo repository:
      - 100% FINALIZADO       : Merged PR commit is in prod/main (or merged directly into prod/main)
      - 95%  READY TO PUBLISH : Open PR targeting prod/main contains the commit (or is the task PR)
      - 80%  EN REVISIÓN (QA) : Merged PR commit is contained in QA branch
      - 70%  DEV              : Feature PR merged into dev/development
      - 40%  TESTING          : Feature PR open targeting dev/development (or QA)
      - 20%  EN PROCESO       : Feature branch exists (no PR yet)
    """
    title_code = extract_title_code(task_name)
    issue_num: Optional[int] = matched_issue.get("number") if matched_issue else None
    env_branches = detect_repo_env_branches(branches)

    # 1. Identify linked feature branch(es)
    linked_branches: List[str] = []
    if matched_issue and matched_issue.get("ref"):
        ref_str = str(matched_issue["ref"]).strip()
        branch_from_ref = ref_str.removeprefix("refs/heads/")
        if branch_from_ref and branch_from_ref.lower() not in SHARED_BASE_BRANCHES:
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

    # 2. Identify Pull Requests belonging directly to this task/issue
    matched_prs: List[Dict[str, Any]] = []
    linked_branch_set = {b.lower() for b in linked_branches}

    for pr in pulls:
        head_ref = str((pr.get("head") or {}).get("ref") or "").strip()
        pr_title = str(pr.get("title") or "")
        pr_body = str(pr.get("body") or "")

        # Skip broad environment promotion PRs (dev -> QA, QA -> main) unless they explicitly mention this task
        is_env_promotion_branch = head_ref.lower() in SHARED_BASE_BRANCHES

        is_match = False
        if not is_env_promotion_branch and head_ref and head_ref.lower() in linked_branch_set:
            is_match = True
        elif title_code and (
            (not is_env_promotion_branch and contains_exact_code(head_ref, title_code))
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

    prod_lower = env_branches.prod_branch.lower() if env_branches.prod_branch else None
    qa_lower = env_branches.qa_branch.lower() if env_branches.qa_branch else None

    open_prod_release_prs = [
        p
        for p in pulls
        if str(p.get("state") or "").lower() == "open"
        and prod_lower
        and str((p.get("base") or {}).get("ref") or "").strip().lower() == prod_lower
    ]

    # 3. Evaluate Merged Feature PRs (check promotion to prod -> open prod PR -> QA -> dev)
    merged_prs = [p for p in matched_prs if p.get("merged")]
    if merged_prs:
        chosen = merged_prs[0]
        base_ref_lower = str((chosen.get("base") or {}).get("ref") or "").strip().lower()
        commit_sha = str(
            chosen.get("merge_commit_sha")
            or chosen.get("merged_commit_id")
            or (chosen.get("head") or {}).get("sha")
            or ""
        ).strip()
        pr_branch = (
            primary_branch or str((chosen.get("head") or {}).get("ref") or "").strip() or None
        )

        # 3a. Merged directly into prod/main OR promoted into prod/main
        in_prod = False
        if prod_lower and base_ref_lower == prod_lower:
            in_prod = True
        elif (
            env_branches.prod_branch
            and commit_sha
            and is_commit_in_ref_fn is not None
            and is_commit_in_ref_fn(env_branches.prod_branch, commit_sha)
        ):
            in_prod = True

        if in_prod:
            return ForgejoGitActivityMatch(
                repo_full_name=repo_full_name,
                stage="in_prod",
                target_status=closed_status_name,
                progress_ratio=1.0,
                branch_name=pr_branch,
                branch_url=branch_url,
                pr_number=chosen.get("number"),
                pr_title=chosen.get("title"),
                pr_url=chosen.get("html_url"),
                release_pr_number=None,
                release_pr_url=None,
                issue_number=issue_num,
            )

        # 3b. Commit is inside an OPEN PR from QA (or release branch) targeting prod/main -> 95%
        if commit_sha and is_commit_in_ref_fn is not None:
            for rel_pr in open_prod_release_prs:
                rel_head_sha = str((rel_pr.get("head") or {}).get("sha") or "").strip()
                rel_head_ref = str((rel_pr.get("head") or {}).get("ref") or "").strip()
                check_ref = rel_head_sha or rel_head_ref
                if check_ref and is_commit_in_ref_fn(check_ref, commit_sha):
                    return ForgejoGitActivityMatch(
                        repo_full_name=repo_full_name,
                        stage="pr_open_prod",
                        target_status="ready to publish",
                        progress_ratio=0.95,
                        branch_name=pr_branch,
                        branch_url=branch_url,
                        pr_number=chosen.get("number"),
                        pr_title=chosen.get("title"),
                        pr_url=chosen.get("html_url"),
                        release_pr_number=rel_pr.get("number"),
                        release_pr_url=rel_pr.get("html_url"),
                        issue_number=issue_num,
                    )

        # 3c. Merged directly into QA OR promoted from dev into QA -> 80%
        in_qa = False
        if qa_lower and base_ref_lower == qa_lower:
            in_qa = True
        elif (
            env_branches.qa_branch
            and commit_sha
            and is_commit_in_ref_fn is not None
            and is_commit_in_ref_fn(env_branches.qa_branch, commit_sha)
        ):
            in_qa = True

        if in_qa:
            return ForgejoGitActivityMatch(
                repo_full_name=repo_full_name,
                stage="in_qa",
                target_status="en revisión (qa)",
                progress_ratio=0.80,
                branch_name=pr_branch,
                branch_url=branch_url,
                pr_number=chosen.get("number"),
                pr_title=chosen.get("title"),
                pr_url=chosen.get("html_url"),
                release_pr_number=None,
                release_pr_url=None,
                issue_number=issue_num,
            )

        # 3d. Merged into dev/development (not yet in QA or prod) -> 70% DEV
        return ForgejoGitActivityMatch(
            repo_full_name=repo_full_name,
            stage="merged_dev",
            target_status="dev",
            progress_ratio=0.70,
            branch_name=pr_branch,
            branch_url=branch_url,
            pr_number=chosen.get("number"),
            pr_title=chosen.get("title"),
            pr_url=chosen.get("html_url"),
            release_pr_number=None,
            release_pr_url=None,
            issue_number=issue_num,
        )

    # 4. Evaluate Open Feature PRs
    open_prs = [p for p in matched_prs if str(p.get("state") or "").lower() == "open"]
    if open_prs:
        chosen = open_prs[0]
        base_ref_lower = str((chosen.get("base") or {}).get("ref") or "").strip().lower()
        pr_branch = (
            primary_branch or str((chosen.get("head") or {}).get("ref") or "").strip() or None
        )

        # Direct open PR targeting prod/main (e.g. single-branch repo or direct hotfix) -> 95%
        if prod_lower and base_ref_lower == prod_lower and not env_branches.dev_branch:
            return ForgejoGitActivityMatch(
                repo_full_name=repo_full_name,
                stage="pr_open_prod",
                target_status="ready to publish",
                progress_ratio=0.95,
                branch_name=pr_branch,
                branch_url=branch_url,
                pr_number=chosen.get("number"),
                pr_title=chosen.get("title"),
                pr_url=chosen.get("html_url"),
                release_pr_number=chosen.get("number"),
                release_pr_url=chosen.get("html_url"),
                issue_number=issue_num,
            )

        # Open PR to dev / development -> 40% TESTING
        return ForgejoGitActivityMatch(
            repo_full_name=repo_full_name,
            stage="pr_open_dev",
            target_status="testing",
            progress_ratio=0.40,
            branch_name=pr_branch,
            branch_url=branch_url,
            pr_number=chosen.get("number"),
            pr_title=chosen.get("title"),
            pr_url=chosen.get("html_url"),
            release_pr_number=None,
            release_pr_url=None,
            issue_number=issue_num,
        )

    # 5. Feature Branch Only (no PR yet) -> 20% EN PROCESO
    if primary_branch:
        return ForgejoGitActivityMatch(
            repo_full_name=repo_full_name,
            stage="branch",
            target_status="en proceso",
            progress_ratio=0.20,
            branch_name=primary_branch,
            branch_url=branch_url,
            pr_number=None,
            pr_title=None,
            pr_url=None,
            release_pr_number=None,
            release_pr_url=None,
            issue_number=issue_num,
        )

    return None
