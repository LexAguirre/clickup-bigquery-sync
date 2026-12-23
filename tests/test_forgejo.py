"""
Unit tests for ForgejoRepository, Area/Tag routing, decimal-code boundary matching,
and Branch / Pull Request -> ClickUp status progression.
"""

import json

import pytest

from modules.forgejo.repository import ForgejoRepository
from modules.forgejo.service import assign_repos_to_list_config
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


def test_area_and_tag_routing_skips_design_and_pm() -> None:
    list_cfg = {
        "forgejo_repos": [
            "Mxmart/mxconnect-frontend",
            "Mxmart/mxconnect-backend",
            "Mxmart/Mxconnect-infrastructure",
        ],
        "forgejo_area_map": {
            "frontend": "Mxmart/mxconnect-frontend",
            "backend": "Mxmart/mxconnect-backend",
            "base de datos": "Mxmart/mxconnect-backend",
            "infraestructura": "Mxmart/Mxconnect-infrastructure",
        },
    }

    assert (
        resolve_target_forgejo_repo(["Frontend"], "MXC-REO-009 - Modal", list_cfg)
        == "Mxmart/mxconnect-frontend"
    )
    assert (
        resolve_target_forgejo_repo(["Base de datos"], "MXC-MDD-001 - Tabla", list_cfg)
        == "Mxmart/mxconnect-backend"
    )
    assert (
        resolve_target_forgejo_repo(["Ciberseguridad"], "MXC-PRU-006 - Pentest", list_cfg)
        == "Mxmart/Mxconnect-infrastructure"
    )
    # Non-code areas and Milestones must return None
    assert (
        resolve_target_forgejo_repo(["Análisis y diseño"], "MXC-DIS-001 - Wireframes", list_cfg)
        is None
    )
    assert (
        resolve_target_forgejo_repo(["Gestión del proyecto"], "MXC-PRU-008 - Cierre", list_cfg)
        is None
    )
    assert (
        resolve_target_forgejo_repo(["Infraestructura"], "HITO · MVP en producción", list_cfg)
        is None
    )


def test_exact_code_matching_prevents_decimal_collisions() -> None:
    assert extract_title_code("MXC-ADU-017.2 - Agregar búsqueda") == "MXC-ADU-017.2"
    assert contains_exact_code("MXC-ADU-017.2", "MXC-ADU-017") is False
    assert contains_exact_code("MXC-ADU-017.2", "MXC-ADU-017.2") is True
    assert contains_exact_code("feat/MXC-ADU-017-select", "MXC-ADU-017") is True


def test_issue_body_marker_roundtrip() -> None:
    body = build_forgejo_issue_body("# Objetivo\nCrear endpoint", "1dfc7p9xt06")
    assert extract_clickup_id_from_body(body) == "1dfc7p9xt06"


def test_branch_and_pr_matching_and_status_progression() -> None:
    issue = {"number": 30, "ref": "refs/heads/max-endpoints"}
    branches = [{"name": "dev"}, {"name": "max-endpoints"}]

    # Stage 1: Branch linked via issue.ref, no PR yet -> 'dev'
    m1 = match_repo_git_activity(
        repo_full_name="Mxmart/mxconnect-backend",
        repo_html_url="https://forgejo.mxmart.mx/Mxmart/mxconnect-backend",
        clickup_task_id="cu123",
        task_name="MXC-REO-004 - Endpoint POST /opportunities",
        matched_issue=issue,
        branches=branches,
        pulls=[],
    )
    assert m1 is not None
    assert m1.stage == "branch"
    assert m1.target_status == "dev"
    assert should_advance_clickup_status("pendiente", m1.target_status) is True
    assert should_advance_clickup_status("finalizado", m1.target_status) is False

    # Stage 2: Open PR on that branch -> 'en revisión (qa)'
    m2 = match_repo_git_activity(
        repo_full_name="Mxmart/mxconnect-backend",
        repo_html_url="https://forgejo.mxmart.mx/Mxmart/mxconnect-backend",
        clickup_task_id="cu123",
        task_name="MXC-REO-004 - Endpoint POST /opportunities",
        matched_issue=issue,
        branches=branches,
        pulls=[
            {
                "number": 40,
                "title": "feat: implement create opportunity",
                "state": "open",
                "merged": False,
                "head": {"ref": "max-endpoints"},
                "html_url": "https://forgejo.mxmart.mx/Mxmart/mxconnect-backend/pulls/40",
            }
        ],
    )
    assert m2 is not None and m2.stage == "pr_open"
    assert m2.target_status == "en revisión (qa)"
    assert should_advance_clickup_status("dev", m2.target_status) is True

    # Stage 3: Merged PR -> 'ready to publish'
    m3 = match_repo_git_activity(
        repo_full_name="Mxmart/mxconnect-backend",
        repo_html_url="https://forgejo.mxmart.mx/Mxmart/mxconnect-backend",
        clickup_task_id="cu123",
        task_name="MXC-REO-004 - Endpoint POST /opportunities",
        matched_issue=issue,
        branches=branches,
        pulls=[
            {
                "number": 40,
                "title": "feat: implement create opportunity",
                "state": "closed",
                "merged": True,
                "head": {"ref": "max-endpoints"},
                "html_url": "https://forgejo.mxmart.mx/Mxmart/mxconnect-backend/pulls/40",
            }
        ],
    )
    assert m3 is not None and m3.stage == "pr_merged"
    assert m3.target_status == "ready to publish"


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
