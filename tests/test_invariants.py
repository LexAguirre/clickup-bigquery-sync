"""
Deterministic regression tests for core domain invariants (dates, hours, Excel columns,
BigQuery table naming, Gemini pricing, and CLI registration).
"""

from datetime import datetime, timedelta, timezone

import pandas as pd

import main
from modules.ai_models.service import create_extra_tasks_from_excel_service
from modules.clickup.repository import ClickUpRepository
from modules.config import get_gemini_model_pricing
from modules.usage_logs.service import (
    calculate_per_ticket_averages,
    crud_usage_logs_service,
    get_usage_stats_service,
)
from modules.utils import (
    calculate_status_progress,
    check_weekend_date,
    construct_table_name,
    excel_date_to_clickup_ms,
    format_timestamp_date_only,
    sanitize_table_name,
)
from modules.xlsx_management.utils import (
    clickup_ms_to_excel_hours,
    col_index_to_letter,
    excel_hours_to_clickup_ms,
    extract_sheet_dataframe_and_row_offset,
    normalize_excel_id_str,
    parse_dependency_ids_from_cell,
)
from scripts.agy_pre_command_guard import evaluate_command
from scripts.check_architecture import main as run_architecture_check


def test_excel_date_anchored_at_utc_noon_prevents_day_shift() -> None:
    """Dates sent to ClickUp must anchor at 12:00:00 UTC so UTC-6 never shifts -1 day."""
    ms = excel_date_to_clickup_ms("2026-11-13")
    assert ms is not None

    dt_utc = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    assert (dt_utc.year, dt_utc.month, dt_utc.day, dt_utc.hour) == (2026, 11, 13, 12)

    # Even in UTC-6 (Mexico City), 12:00 UTC is 06:00 on the SAME calendar date
    tz_mexico = timezone(timedelta(hours=-6))
    dt_local = dt_utc.astimezone(tz_mexico)
    assert dt_local.strftime("%Y-%m-%d") == "2026-11-13"
    assert format_timestamp_date_only(ms) == "2026-11-13"


def test_check_weekend_date_detection() -> None:
    assert check_weekend_date("2026-12-12", "Test") == "Sábado"
    assert check_weekend_date("2026-12-13", "Test") == "Domingo"
    assert check_weekend_date("2026-12-14", "Test") is None


def test_hours_and_milliseconds_roundtrip() -> None:
    cases = [
        (0.25, 15 * 60 * 1000),
        (0.50, 30 * 60 * 1000),
        (0.75, 45 * 60 * 1000),
        (1.50, 90 * 60 * 1000),
        (8.0, 480 * 60 * 1000),
    ]
    for hours, expected_ms in cases:
        ms = excel_hours_to_clickup_ms(hours)
        assert ms == expected_ms
        assert clickup_ms_to_excel_hours(ms) == hours


def test_col_index_to_letter_1_based() -> None:
    assert col_index_to_letter(1) == "A"
    assert col_index_to_letter(26) == "Z"
    assert col_index_to_letter(27) == "AA"
    assert col_index_to_letter(32) == "AF"


def test_bigquery_table_name_sanitization() -> None:
    assert sanitize_table_name("901716803734") == "list_901716803734"
    table = construct_table_name("Fase 1 / Backend", "Tareas AI & Sync!", "901716")
    assert table == "Fase_1_Backend_Tareas_AI_Sync_901716"


def test_status_progress_preserves_blocked_advance() -> None:
    assert calculate_status_progress("bloqueado", current_excel_progress=45) == 0.45
    assert calculate_status_progress("bloqueado", current_excel_progress=0.45) == 0.45
    assert calculate_status_progress("tickets") == 0.0
    assert calculate_status_progress("pendiente") == 0.0
    assert calculate_status_progress("en proceso") == 0.20
    assert calculate_status_progress("testing") == 0.40
    assert calculate_status_progress("documentando") == 0.60
    assert calculate_status_progress("dev") == 0.70
    assert calculate_status_progress("en revisión (qa)") == 0.80
    assert calculate_status_progress("en revision (qa)") == 0.80
    assert calculate_status_progress("ready to publish") == 0.95
    assert calculate_status_progress("finalizado") == 1.0
    assert calculate_status_progress("completado") == 1.0


def test_gemini_model_pricing_rates() -> None:
    lite_35 = get_gemini_model_pricing("gemini-3.5-flash-lite")
    assert lite_35 == {"input": 0.30, "output": 2.50}

    lite_31 = get_gemini_model_pricing("gemini-3.1-flash-lite")
    assert lite_31 == {"input": 0.25, "output": 1.50}

    pro = get_gemini_model_pricing("gemini-2.5-pro")
    assert lite_31["input"] < lite_35["input"] < pro["input"]


def test_crud_recalculate_costs_service(monkeypatch) -> None:
    calls = []

    class FakeUsageRepo:
        def get_distinct_models(self):
            return ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]

        def recalculate_costs_for_model(
            self, model_name: str, input_rate_per_m: float, output_rate_per_m: float
        ) -> int:
            calls.append((model_name, input_rate_per_m, output_rate_per_m))
            return 5

    monkeypatch.setattr("modules.usage_logs.service.UsageLogsRepository", FakeUsageRepo)
    crud_usage_logs_service(action="recalculate-costs")
    assert calls == [
        ("gemini-3.5-flash-lite", 0.30, 2.50),
        ("gemini-3.1-flash-lite", 0.25, 1.50),
    ]


def test_per_ticket_usage_averages() -> None:
    """Usage stats must divide totals by API calls (tickets), never by batch log rows."""
    avg_tokens, avg_cost = calculate_per_ticket_averages(19_355_224, 0.743121, 168)
    assert round(avg_tokens, 2) == 115209.67
    assert round(avg_cost, 6) == 0.004423
    assert calculate_per_ticket_averages(1000, 0.05, 0) == (0.0, 0.0)


def test_usage_stats_service_prints_per_ticket_metrics(monkeypatch, capsys) -> None:
    class FakeRepo:
        def get_stats(self, **_kwargs):
            return {
                "summary": {
                    "total_records": 16,
                    "total_calls": 168,
                    "total_context_tokens": 19_201_441,
                    "total_output_tokens": 153_783,
                    "total_tokens": 19_355_224,
                    "total_context_cost": 0.720052,
                    "total_output_cost": 0.023068,
                    "total_cost": 0.743121,
                    "avg_tokens_per_call": 19_355_224 / 168,
                    "avg_cost_per_call": 0.743121 / 168,
                },
                "breakdown": [
                    {
                        "group_key": "create-tasks-from-excel",
                        "total_records": 12,
                        "total_calls": 158,
                        "total_tokens": 19_318_836,
                        "total_cost": 0.740770,
                        "avg_cost_per_call": 0.740770 / 158,
                    },
                    {
                        "group_key": "update-tasks-from-excel",
                        "total_records": 4,
                        "total_calls": 10,
                        "total_tokens": 36_388,
                        "total_cost": 0.002351,
                        "avg_cost_per_call": 0.002351 / 10,
                    },
                ],
                "group_by": "process",
            }

    monkeypatch.setattr("modules.usage_logs.service.UsageLogsRepository", FakeRepo)
    get_usage_stats_service()
    out = capsys.readouterr().out
    assert "Avg Tokens / Ticket:     115,209.67" in out
    assert "Avg Cost / Ticket:       $0.004423 USD" in out
    assert "$0.004688" in out
    assert "$0.000235" in out


def test_cli_registers_core_subcommands() -> None:
    parser = main.build_cli()
    expected = {
        "diagnose",
        "compare-dates",
        "verify-clickup-ids",
        "sync-excel-to-clickup",
        "sync-clickup-to-excel",
        "sync-dataframe",
        "crud-usage-logs",
        "usage-stats",
        "create-extra-tasks",
    }
    subparsers_actions = [
        action for action in parser._actions if hasattr(action, "_name_parser_map")
    ]
    assert subparsers_actions
    registered = set(subparsers_actions[0]._name_parser_map.keys())
    assert expected.issubset(registered)


def test_architecture_guardrails_pass() -> None:
    assert run_architecture_check() == 0


def test_pre_command_guard_decisions() -> None:
    assert evaluate_command("git add -f .env")["decision"] == "deny"
    assert evaluate_command("git add list_config.json --force")["decision"] == "deny"
    assert evaluate_command(".venv/bin/python main.py sync-excel-to-clickup")["decision"] == "ask"
    assert (
        evaluate_command(".venv/bin/python main.py sync-excel-to-clickup --help")["decision"]
        == "allow"
    )
    assert evaluate_command(".venv/bin/python main.py usage-stats")["decision"] == "allow"
    assert (
        evaluate_command(".venv/bin/python main.py crud-usage-logs --action delete --log-id 1")[
            "decision"
        ]
        == "ask"
    )
    assert (
        evaluate_command(".venv/bin/python main.py crud-usage-logs --action read")["decision"]
        == "allow"
    )
    assert evaluate_command(".venv/bin/python main.py create-extra-tasks")["decision"] == "ask"
    assert (
        evaluate_command(".venv/bin/python main.py create-extra-tasks --dry-run")["decision"]
        == "allow"
    )


def test_clickup_get_tasks_in_list_includes_timl_and_full_pagination(monkeypatch) -> None:
    """Tasks assigned to Sprints live in TIML (locations) and intermediate pages may have <100 items."""
    captured_params = []

    class FakeResp:
        status_code = 200

        def __init__(self, payload):
            self._payload = payload

        def json(self):
            return self._payload

    pages = [
        FakeResp({"tasks": [{"id": "t1"}, {"id": "t2"}], "last_page": False}),
        FakeResp({"tasks": [{"id": "t2"}, {"id": "t3"}], "last_page": True}),
    ]

    repo = ClickUpRepository(api_key="fake")

    def fake_req(_method, _url, params=None, **_kwargs):
        captured_params.append(params)
        return pages[len(captured_params) - 1]

    monkeypatch.setattr(repo, "_request_with_retry", fake_req)
    tasks = repo.get_tasks_in_list("1600210000001089", request_delay=0)

    assert [t["id"] for t in tasks] == ["t1", "t2", "t3"]
    assert len(captured_params) == 2
    assert captured_params[0]["include_timl"] == "true"
    assert captured_params[0]["include_closed"] == "true"
    assert captured_params[0]["subtasks"] == "true"


def test_fetch_list_and_missing_tasks_recovers_moved_sprint_tasks(monkeypatch) -> None:
    repo = ClickUpRepository(api_key="fake")
    monkeypatch.setattr(
        repo,
        "get_tasks_in_list",
        lambda *_a, **_kw: [{"id": "in_list", "status": {"status": "pendiente"}}],
    )
    monkeypatch.setattr(
        repo,
        "get_task_details",
        lambda cid: (
            {"id": cid, "status": {"status": "finalizado"}} if cid == "moved_sprint" else None
        ),
    )

    resolved = repo.fetch_list_and_missing_tasks(
        "1600210000001089", ["in_list", "moved_sprint", "deleted_404"]
    )
    assert set(resolved.keys()) == {"in_list", "moved_sprint"}
    assert resolved["moved_sprint"]["status"]["status"] == "finalizado"


def test_dynamic_header_offset_and_float_dependency_id_parsing() -> None:
    """
    Secundarias/Tickets may place headers on Row 1 (offset=2) or Row 2 (offset=3),
    and pandas float64 IDs like 92.0 must never split into ['92', '0'].
    """
    raw_row1 = pd.DataFrame(
        [
            ["ID", "TITULO ACTIVIDAD", "TAREA_DEPENDENCIA", "CLICKUP ID"],
            [1, "Endpoint comment-labels", 92.0, None],
            [2, None, None, None],
        ]
    )
    df1, offset1 = extract_sheet_dataframe_and_row_offset(raw_row1)
    assert offset1 == 2
    assert list(df1.columns) == ["ID", "TITULO ACTIVIDAD", "TAREA_DEPENDENCIA", "CLICKUP ID"]
    assert len(df1) == 2

    raw_row2 = pd.DataFrame(
        [
            ["banner", None, None, None],
            ["ID", "DESCRIPCIÓN ACTIVIDAD", "TAREA_DEPENDENCIA", "CLICKUP ID"],
            [1, "Nuevo flujo", "13 15", None],
        ]
    )
    df2, offset2 = extract_sheet_dataframe_and_row_offset(raw_row2)
    assert offset2 == 3
    assert len(df2) == 1

    assert normalize_excel_id_str(92.0) == "92"
    assert normalize_excel_id_str("'92") == "92"
    assert normalize_excel_id_str("-") == ""
    assert parse_dependency_ids_from_cell(92.0) == ["92"]
    assert parse_dependency_ids_from_cell("'13 15 16") == ["13", "15", "16"]
    assert parse_dependency_ids_from_cell("-") == []


def test_create_extra_tasks_links_tareas_dependency_and_forgejo_issue(monkeypatch) -> None:
    created_cu_tasks = []
    linked_deps = []
    written_cells = []
    created_fg_issues = []

    df_tareas = pd.DataFrame(
        [
            {
                "ID": 92.0,
                "CLICKUP ID": "cu_parent_92",
                "CLICKUP TITLE ID": "MXC-CAT-001",
                "DESCRIPCIÓN ACTIVIDAD": "Catálogo base",
            }
        ]
    )
    df_secundarias = pd.DataFrame(
        [
            {
                "ID": 1,
                "TITULO ACTIVIDAD": "Endpoint comment-labels",
                "ÁREA": "Backend",
                "EMPRESA": "MXMART",
                "TAREA_DEPENDENCIA": 92.0,
                "HORAS": 2.5,
                "PROMPT": "Agregar comment-labels",
                "ESTATUS": "PENDIENTE",
                "CLICKUP ID": None,
                "CLICKUP TITLE ID": "MXC-SEC-001",
                "TAGS": "backend",
                "CORREO RESPONSABLE": "rafael.ochoa@mxmart.mx",
            },
            {
                "ID": 2,
                "TITULO ACTIVIDAD": None,  # Blank template row -> must be skipped!
                "ÁREA": "Análisis y diseño",
                "EMPRESA": "MXMART",
                "TAREA_DEPENDENCIA": None,
                "HORAS": 0,
                "PROMPT": None,
                "ESTATUS": "PENDIENTE",
                "CLICKUP ID": None,
                "CLICKUP TITLE ID": None,
                "TAGS": "Análisis y diseño",
                "CORREO RESPONSABLE": "oscar.bass@mxmart.mx",
            },
        ]
    )
    df_tickets = pd.DataFrame(
        [
            {
                "ID": 1,
                "TITULO ACTIVIDAD": "Ajuste visual de wireframe",
                "ÁREA": "Análisis y diseño",
                "EMPRESA": "MXMART",
                "TAREA_DEPENDENCIA": None,
                "HORAS": 1.0,
                "PROMPT": "Corregir espaciado",
                "ESTATUS": "TICKETS",
                "CLICKUP ID": None,
                "CLICKUP TITLE ID": "MXC-TCK-001",
                "TAGS": "Análisis y diseño",
                "CORREO RESPONSABLE": "oscar.bass@mxmart.mx",
            }
        ]
    )

    class FakeMSRepo:
        def __init__(self, **_kw):
            pass

        def download_workbook_sheets_with_offsets(self, _names):
            return {
                "Tareas": (df_tareas, 3, "Tareas"),
                "Secundarias": (df_secundarias, 2, "Secundarias"),
                "Tickets": (df_tickets, 3, "Tickets"),
            }

        def update_excel_cell(self, row_index, col_letter, value, sheet_name="Tareas"):
            written_cells.append((sheet_name, f"{col_letter}{row_index}", value))
            return True

    class FakeResp:
        status_code = 200

        def __init__(self, tid):
            self._tid = tid

        def json(self):
            return {
                "id": self._tid,
                "assignees": [{"username": "Rafael Ochoa", "email": "rafael.ochoa@mxmart.mx"}],
            }

    class FakeCURepo:
        def get_clickup_userid_by_email(self, email):
            return 101 if "rafael" in email else 102

        def create_task(self, list_id, payload):
            new_id = f"cu_new_{len(created_cu_tasks) + 1}"
            created_cu_tasks.append((list_id, payload))
            return FakeResp(new_id)

        def create_dependency(self, blocked_task_id, blocking_task_id):
            linked_deps.append((blocked_task_id, blocking_task_id))
            return True

        def add_task_comment(self, *_a, **_kw):
            return True

    class FakeFGRepo:
        def list_repo_issues(self, *_a, **_kw):
            return []

        def list_repo_collaborators(self, *_a, **_kw):
            return [{"login": "rafael.ochoa", "email": "rafael.ochoa@mxmart.mx"}]

        def list_all_users_email_map(self):
            return {"rafael.ochoa@mxmart.mx": "rafael.ochoa"}

        def create_issue(self, full_name, title, body, assignees=None, due_date_iso=None):
            created_fg_issues.append((full_name, title, assignees))
            return {"number": 77, "html_url": f"https://forgejo.mxmart.mx/{full_name}/issues/77"}

    monkeypatch.setattr(
        "modules.ai_models.service.load_list_mappings",
        lambda *_a, **_kw: [
            {
                "list_id": "1600210000001089",
                "list_name": "mxConnect_CRM",
                "drive_item_id": "DRV_1",
                "user_email": "cecilia.lopez@mxmart.mx",
                "sheet_name": "Tareas",
                "is_active": True,
                "forgejo_repos": ["Mxmart/mxconnect-backend", "Mxmart/mxconnect-frontend"],
                "forgejo_area_map": {
                    "backend": "Mxmart/mxconnect-backend",
                    "frontend": "Mxmart/mxconnect-frontend",
                },
            }
        ],
    )
    monkeypatch.setattr("modules.ai_models.service.MSGraphRepository", FakeMSRepo)
    monkeypatch.setattr("modules.ai_models.service.ClickUpRepository", FakeCURepo)
    monkeypatch.setattr("modules.ai_models.service.ForgejoRepository", FakeFGRepo)

    create_extra_tasks_from_excel_service(
        list_id="1600210000001089",
        no_ai=True,
        execution_limit=10,
    )

    # Only the 2 populated rows (1 in Secundarias, 1 in Tickets) are created; blank template row skipped
    assert len(created_cu_tasks) == 2
    assert created_cu_tasks[0][1]["name"] == "MXC-SEC-001 - Endpoint comment-labels"
    assert created_cu_tasks[0][1]["status"] == "pendiente"
    assert created_cu_tasks[0][1]["time_estimate"] == 150 * 60 * 1000
    assert created_cu_tasks[1][1]["name"] == "MXC-TCK-001 - Ajuste visual de wireframe"
    assert created_cu_tasks[1][1]["status"] == "tickets"

    # Secundarias had offset=2 (Row 2) and Tickets had offset=3 (Row 3); CLICKUP ID is col 9 ('I')
    assert written_cells == [
        ("Secundarias", "I2", "cu_new_1"),
        ("Tickets", "I3", "cu_new_2"),
    ]
    # TAREA_DEPENDENCIA=92.0 linked cu_new_1 blocked by cu_parent_92 from 'Tareas'
    assert linked_deps == [("cu_new_1", "cu_parent_92")]
    # Forgejo issue created ONLY for Backend row (Design row in Tickets skipped)
    assert created_fg_issues == [
        ("Mxmart/mxconnect-backend", "MXC-SEC-001 - Endpoint comment-labels", ["rafael.ochoa"])
    ]
