"""
Deterministic regression tests for core domain invariants (dates, hours, Excel columns,
BigQuery table naming, Gemini pricing, and CLI registration).
"""

from datetime import datetime, timedelta, timezone

import main
from modules.config import get_gemini_model_pricing
from modules.usage_logs.service import calculate_per_ticket_averages, get_usage_stats_service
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
    assert calculate_status_progress("finalizado") == 1.0
    assert calculate_status_progress("completado") == 1.0


def test_gemini_model_pricing_rates() -> None:
    flash = get_gemini_model_pricing("gemini-2.5-flash")
    assert flash["input"] > 0 and flash["output"] > 0
    lite = get_gemini_model_pricing("gemini-3.5-flash-lite")
    assert lite["input"] <= flash["input"]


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
