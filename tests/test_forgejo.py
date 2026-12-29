"""
Unit tests for ForgejoRepository, Area/Tag routing, decimal-code boundary matching,
7-stage Gitflow lifecycle (0%, 10%, 30%, 40%, 80%, 95%, 100%), and Issue auto-sync.
"""

import json
from typing import Any, Dict, List

import pytest

from modules.forgejo.repository import ForgejoRepository
from modules.forgejo.service import (
    _resolve_forgejo_assignees,
    assign_repos_to_list_config,
    sync_updated_task_to_forgejo_issue,
)
from modules.forgejo.utils import (
    build_forgejo_issue_body,
    contains_exact_code,
    extract_clickup_id_from_body,
    extract_title_code,
    match_repo_git_activity,
    resolve_target_forgejo_repo,
    should_advance_clickup_status,
)
from scripts.agy_pre_command_guard import evaluate_command


class FakeResponse:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_forgejo_basic_and_token_auth_headers() -> None:
    basic_repo = ForgejoRepository(
        base_url="https://forgejo.mxmart.mx/api/v1", username="dev", password="secret", token=""
    )
    auth, headers = basic_repo._get_auth_and_headers()
    assert auth == ("dev", "secret")
    assert "Authorization" not in headers

    tok_repo = ForgejoRepository(
        base_url="https://forgejo.mxmart.mx/api/v1", username="", password="", token="pat_123"
    )
    auth2, headers2 = tok_repo._get_auth_and_headers()
    assert auth2 is None
    assert headers2["Authorization"] == "token pat_123"


def test_forgejo_password_change_required_raises_clear_permission_error(monkeypatch) -> None:
    repo = ForgejoRepository(username="dev", password="temp_password", token="")
    monkeypatch.setattr(
        repo,
        "_request_with_retry",
        lambda *_a, **_kw: FakeResponse(
            403,
            {
                "message": "You must change your password. Change it at: https://forgejo.mxmart.mx//user/change_password"
            },
        ),
    )
    with pytest.raises(PermissionError, match="must change your password"):
        repo.get_authenticated_user()


def test_forgejo_list_repositories_handles_search_envelope(monkeypatch) -> None:
    repo = ForgejoRepository(username="dev", password="ok", token="")
    monkeypatch.setattr(
        repo,
        "_request_with_retry",
        lambda *_a, **_kw: FakeResponse(
            200,
            {
                "ok": True,
                "data": [
                    {"id": 2, "full_name": "mxmart/mxconnect-web", "private": True},
                    {"id": 1, "full_name": "mxmart/mxconnect-api", "private": True},
                ],
            },
        ),
    )
    repos = repo.list_repositories()
    assert [r["full_name"] for r in repos] == ["mxmart/mxconnect-api", "mxmart/mxconnect-web"]


def test_assign_repos_to_list_config_preserves_fields(tmp_path) -> None:
    cfg_path = tmp_path / "list_config.json"
    cfg_path.write_text(
        json.dumps(
            [
                {
                    "list_id": "1600210000001089",
                    "list_name": "mxConnect_CRM",
                    "drive_item_id": "DRV1",
                    "is_active": True,
                }
            ]
        ),
        encoding="utf-8",
    )

    ok = assign_repos_to_list_config(
        list_id="1600210000001089",
        repo_full_names=["mxmart/mxconnect-api", "mxmart/mxconnect-web"],
        config_file=str(cfg_path),
    )
    assert ok is True

    updated = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert updated[0]["drive_item_id"] == "DRV1"
    assert updated[0]["forgejo_repos"] == ["mxmart/mxconnect-api", "mxmart/mxconnect-web"]


def test_area_and_tag_routing_ia_to_backend_and_skips_db_design_pm() -> None:
    multi_repo_cfg = {
        "forgejo_repos": [
            "Mxmart/mxconnect-frontend",
            "Mxmart/mxconnect-backend",
            "Mxmart/Mxconnect-infrastructure",
        ],
        "forgejo_area_map": {
            "frontend": "Mxmart/mxconnect-frontend",
            "backend": "Mxmart/mxconnect-backend",
            "ia": "Mxmart/mxconnect-backend",
            "infraestructura": "Mxmart/Mxconnect-infrastructure",
        },
    }
    single_repo_cfg = {
        "forgejo_repos": ["Mxmart/Nextract"],
        "forgejo_area_map": {
            "frontend": "Mxmart/Nextract",
            "backend": "Mxmart/Nextract",
            "ia": "Mxmart/Nextract",
            "infraestructura": "Mxmart/Nextract",
        },
    }

    assert (
        resolve_target_forgejo_repo(["Frontend"], "MXC-REO-009 - Modal", multi_repo_cfg)
        == "Mxmart/mxconnect-frontend"
    )
    assert (
        resolve_target_forgejo_repo(["IA"], "MXC-AIA-001 - Agente", multi_repo_cfg)
        == "Mxmart/mxconnect-backend"
    )
    assert (
        resolve_target_forgejo_repo(["ia"], "NXT6-AIA-007 - Vertex", single_repo_cfg)
        == "Mxmart/Nextract"
    )
    assert (
        resolve_target_forgejo_repo(["Ciberseguridad"], "MXC-PRU-006 - Pentest", multi_repo_cfg)
        == "Mxmart/Mxconnect-infrastructure"
    )
    # Base de datos must NOT generate Forgejo issues in either multi-repo or single-repo configs
    assert (
        resolve_target_forgejo_repo(["Base de datos"], "MXC-MDD-001 - Tabla", multi_repo_cfg)
        is None
    )
    assert (
        resolve_target_forgejo_repo(["base de datos"], "NXT6-BDD-001 - Tabla", single_repo_cfg)
        is None
    )
    assert (
        resolve_target_forgejo_repo(
            ["Análisis y diseño"], "MXC-DIS-001 - Wireframes", multi_repo_cfg
        )
        is None
    )
    assert (
        resolve_target_forgejo_repo(
            ["Gestión del proyecto"], "MXC-PRU-008 - Cierre", multi_repo_cfg
        )
        is None
    )
    assert (
        resolve_target_forgejo_repo(["Infraestructura"], "HITO · MVP en producción", multi_repo_cfg)
        is None
    )


def test_exact_code_matching_prevents_decimal_collisions() -> None:
    assert extract_title_code("MXC-ADU-017.2 - Agregar búsqueda") == "MXC-ADU-017.2"
    assert contains_exact_code("MXC-ADU-017.2", "MXC-ADU-017") is False
    assert contains_exact_code("MXC-ADU-017.2", "MXC-ADU-017.2") is True
    assert contains_exact_code("feat/MXC-ADU-017-select", "MXC-ADU-017") is True


def test_issue_body_marker_roundtrip_and_no_duplicate_footer() -> None:
    body_once = build_forgejo_issue_body("# Objetivo\nCrear endpoint", "1dfc7p9xt06")
    body_twice = build_forgejo_issue_body(body_once, "1dfc7p9xt06")
    assert body_once == body_twice
    assert extract_clickup_id_from_body(body_once) == "1dfc7p9xt06"


def test_seven_stage_gitflow_progression() -> None:
    """
    Validates all Gitflow & status stages requested by user:
      0%   TICKETS / PENDIENTE : No branch
      20%  EN PROCESO          : Branch created
      40%  TESTING             : PR open to dev
      60%  DOCUMENTANDO        : Manual status (never downgraded to 40%, advances to 70% on merge)
      70%  DEV                 : PR merged into dev (not in QA/main)
      80%  EN REVISIÓN (QA)    : Commit promoted to QA
      95%  READY TO PUBLISH    : Open PR from QA -> main containing commit
      100% FINALIZADO          : Commit merged into main
    """
    repo = "Mxmart/Nextract"
    url = "https://forgejo.mxmart.mx/Mxmart/Nextract"
    issue = {"number": 178, "ref": "refs/heads/feat/vid-003"}
    env_and_feat_branches = [
        {"name": "dev"},
        {"name": "QA"},
        {"name": "main"},
        {"name": "feat/vid-003"},
    ]

    # Stage 0 (0%): Issue without branch
    s0 = match_repo_git_activity(
        repo, url, "cu1", "NXT6-VID-003 - Video", {"number": 178}, [{"name": "dev"}], []
    )
    assert s0 is None

    # Stage 1 (20%): Branch created -> en proceso (0.20)
    s1 = match_repo_git_activity(
        repo, url, "cu1", "NXT6-VID-003 - Video", issue, env_and_feat_branches, []
    )
    assert s1 is not None and s1.stage == "branch"
    assert (s1.target_status, s1.progress_ratio) == ("en proceso", 0.20)
    assert should_advance_clickup_status("pendiente", s1.target_status) is True

    # Stage 2 (40%): Open PR to dev -> testing (0.40)
    open_dev_pr = {
        "number": 200,
        "title": "feat: video tables",
        "state": "open",
        "merged": False,
        "head": {"ref": "feat/vid-003", "sha": "sha_feat"},
        "base": {"ref": "dev"},
        "html_url": f"{url}/pulls/200",
    }
    s2 = match_repo_git_activity(
        repo, url, "cu1", "NXT6-VID-003 - Video", issue, env_and_feat_branches, [open_dev_pr]
    )
    assert s2 is not None and s2.stage == "pr_open_dev"
    assert (s2.target_status, s2.progress_ratio) == ("testing", 0.40)
    assert should_advance_clickup_status("en proceso", s2.target_status) is True
    # Manual 'documentando' (60%) must NOT be downgraded to 'testing' (40%)
    assert should_advance_clickup_status("documentando", s2.target_status) is False

    # Stage 3 (70%): PR merged into dev (not yet in QA or main) -> dev (0.70)
    merged_dev_pr = {
        **open_dev_pr,
        "state": "closed",
        "merged": True,
        "merge_commit_sha": "sha_merged_dev",
    }
    s3 = match_repo_git_activity(
        repo,
        url,
        "cu1",
        "NXT6-VID-003 - Video",
        issue,
        env_and_feat_branches,
        [merged_dev_pr],
        is_commit_in_ref_fn=lambda _ref, _sha: False,
    )
    assert s3 is not None and s3.stage == "merged_dev"
    assert (s3.target_status, s3.progress_ratio) == ("dev", 0.70)
    assert should_advance_clickup_status("documentando", s3.target_status) is True

    # Stage 4 (80%): Commit promoted from dev into QA -> en revisión (qa) (0.80)
    s4 = match_repo_git_activity(
        repo,
        url,
        "cu1",
        "NXT6-VID-003 - Video",
        issue,
        env_and_feat_branches,
        [merged_dev_pr],
        is_commit_in_ref_fn=lambda ref, _sha: ref == "QA",
    )
    assert s4 is not None and s4.stage == "in_qa"
    assert (s4.target_status, s4.progress_ratio) == ("en revisión (qa)", 0.80)

    # Stage 5 (95%): Open release PR from QA -> main containing commit -> ready to publish (0.95)
    open_prod_pr = {
        "number": 210,
        "title": "Release QA to main",
        "state": "open",
        "merged": False,
        "head": {"ref": "QA", "sha": "sha_qa_release"},
        "base": {"ref": "main"},
        "html_url": f"{url}/pulls/210",
    }
    s5 = match_repo_git_activity(
        repo,
        url,
        "cu1",
        "NXT6-VID-003 - Video",
        issue,
        env_and_feat_branches,
        [merged_dev_pr, open_prod_pr],
        is_commit_in_ref_fn=lambda ref, _sha: ref in {"QA", "sha_qa_release"},
    )
    assert s5 is not None and s5.stage == "pr_open_prod"
    assert (s5.target_status, s5.progress_ratio) == ("ready to publish", 0.95)
    assert s5.release_pr_number == 210

    # Stage 6 (100%): Release PR merged into main -> finalizado (1.0)
    s6 = match_repo_git_activity(
        repo,
        url,
        "cu1",
        "NXT6-VID-003 - Video",
        issue,
        env_and_feat_branches,
        [merged_dev_pr],
        is_commit_in_ref_fn=lambda ref, _sha: ref in {"QA", "main"},
        closed_status_name="finalizado",
    )
    assert s6 is not None and s6.stage == "in_prod"
    assert (s6.target_status, s6.progress_ratio) == ("finalizado", 1.0)


def test_sync_updated_task_updates_existing_forgejo_issue() -> None:
    patched: List[Dict[str, Any]] = []

    class FakeFG:
        def list_repo_issues(self, *_a, **_kw):
            return [
                {
                    "number": 30,
                    "title": "MXC-REO-004 - Old",
                    "body": "Old desc\n<!-- clickup-task-id: cu_30 -->",
                }
            ]

        def update_issue(self, full_name: str, issue_number: int, body=None, title=None):
            patched.append(
                {"repo": full_name, "number": issue_number, "body": body, "title": title}
            )
            return {"number": issue_number}

    class FakeCU:
        pass

    list_cfg = {
        "forgejo_repos": ["Mxmart/mxconnect-backend"],
        "forgejo_area_map": {"backend": "Mxmart/mxconnect-backend"},
    }
    res = sync_updated_task_to_forgejo_issue(
        fg_repo=FakeFG(),
        cu_repo=FakeCU(),
        list_cfg=list_cfg,
        task_id="cu_30",
        task_name="MXC-REO-004 - Updated Title",
        new_markdown_description="# Nuevo Objetivo\nActualizado",
        tags_or_areas=["Backend"],
    )
    assert res is not None
    assert len(patched) == 1
    assert patched[0]["repo"] == "Mxmart/mxconnect-backend"
    assert patched[0]["number"] == 30
    assert "# Nuevo Objetivo" in patched[0]["body"]
    assert "clickup-task-id: cu_30" in patched[0]["body"]


def test_resolve_forgejo_assignees_handles_org_teams_noreply_and_aliases() -> None:
    repo_assignees = [
        {
            "login": "cesar.garcia",
            "email": "cesar.garcia@noreply.forgejo.mxmart.mx",
            "full_name": "",
        },
        {
            "login": "rafael.ochoa",
            "email": "rafael.ochoa@mxmart.mx",
            "full_name": "Rafael Ochoa",
        },
        {
            "login": "Hiram",
            "email": "Hiram@noreply.forgejo.mxmart.mx",
            "full_name": "",
        },
        {
            "login": "mxmart-forgejo-admin",
            "email": "eduardo.herrera@mxmart.mx",
            "full_name": "",
        },
    ]
    global_email_map = {
        "hiram.brizuela@mxmart.mx": "Hiram",
        "eduardo.herrera@mxmart.mx": "mxmart-forgejo-admin",
    }
    cu_assignees = [
        {"username": "César García Pérez", "email": "cesar.garcia@mxmart.mx"},
        {"username": "Rafael Alejandro Ochoa Sandoval", "email": "rafael.ochoa@mxmart.mx"},
        {"username": "Hiram Avalos", "email": "hiram.brizuela@mxmart.mx"},
        {"username": "Eduardo Herrera", "email": "eduardo.herrera@mxmart.mx"},
    ]
    resolved = _resolve_forgejo_assignees(
        cu_assignees, repo_assignees, global_email_map=global_email_map
    )
    assert resolved == ["cesar.garcia", "rafael.ochoa", "Hiram", "mxmart-forgejo-admin"]


def test_pre_command_guard_covers_forgejo_sync_commands() -> None:
    assert evaluate_command(".venv/bin/python main.py sync-clickup-to-forgejo")["decision"] == "ask"
    assert (
        evaluate_command(".venv/bin/python main.py sync-clickup-to-forgejo --dry-run")["decision"]
        == "allow"
    )
    assert evaluate_command(".venv/bin/python main.py sync-forgejo-to-clickup")["decision"] == "ask"
    assert (
        evaluate_command(".venv/bin/python main.py sync-forgejo-to-clickup --dry-run")["decision"]
        == "allow"
    )
