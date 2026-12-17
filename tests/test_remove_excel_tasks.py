"""
Unit and service tests for remove-excel-tasks:
- Linear chain bridging (e.g. 23 -> 29 -> 33 -> 34 -> 68 -> 85 removing 34)
- Multi-hop consecutive deletions in a chain
- Root task deletion ('-) and multi-dependency text formatting ('-, '1, '13 15 16)
- Pandas float dependency parsing (33.0 -> [33])
- Bottom-to-top Excel row deletion ordering & contiguous range patches
- Service execution order & --dry-run safety
"""

from typing import Any, List, Tuple

import pandas as pd
import pytest

from modules.xlsx_management.planner import (
    build_task_removal_plan,
    format_excel_dependencies,
    group_rows_descending,
    parse_excel_dependency_ids,
    parse_task_ids_arg,
)
from modules.xlsx_management.service import remove_excel_tasks_service
from scripts.agy_pre_command_guard import evaluate_command


def test_format_and_parse_excel_dependencies() -> None:
    assert format_excel_dependencies([]) == "'-"
    assert format_excel_dependencies([1]) == "'1"
    assert format_excel_dependencies([13, 15, 16]) == "'13 15 16"

    assert parse_excel_dependency_ids("'-") == []
    assert parse_excel_dependency_ids("-") == []
    assert parse_excel_dependency_ids(None) == []
    assert parse_excel_dependency_ids("'1") == [1]
    assert parse_excel_dependency_ids(33.0) == [33]
    assert parse_excel_dependency_ids("33.0") == [33]
    assert parse_excel_dependency_ids("'13 15 16") == [13, 15, 16]


def test_parse_task_ids_arg() -> None:
    assert parse_task_ids_arg("34, 56, 78, 90, 284") == [34, 56, 78, 90, 284]
    assert parse_task_ids_arg("34, 34, 56") == [34, 56]
    with pytest.raises(ValueError):
        parse_task_ids_arg("")
    with pytest.raises(ValueError):
        parse_task_ids_arg("34, abc")


def test_group_rows_descending_order() -> None:
    assert group_rows_descending([36, 58, 59, 92]) == [(92, 92), (58, 59), (36, 36)]


def test_chain_bridge_and_contiguous_renumbering() -> None:
    """
    Matches exact user scenario:
    23 -> 29 -> 33 -> 34 -> 68 -> 85 (in a 1..85 schedule)
    Deleting 34:
      - Former 68 (now 67) inherits 33 -> "'33"
      - Former 85 (now 84) points to former 68 -> "'67"
      - Former 35..85 become 34..84 with zero gaps.
    """
    rows = []
    chain_deps = {23: "-", 29: "23", 33: "29", 34: "33", 68: "34", 85: "68"}
    for i in range(1, 86):
        dep = chain_deps.get(i, "-" if i == 1 else str(i - 1))
        rows.append({"ID": i, "DESCRIPCIÓN ACTIVIDAD": f"Tarea {i}", "DEPENDENCIAS": dep})

    df = pd.DataFrame(rows)
    plan = build_task_removal_plan(
        df=df,
        ids_to_remove_list=[34],
        id_col_letter="A",
        dep_col_letter="D",
        id_col_name="ID",
        dep_col_name="DEPENDENCIAS",
    )

    assert plan.surviving_count == 84
    # ID 34 is at pos_idx=33 -> Excel Row 36
    assert plan.delete_row_ranges_desc == [(36, 36)]
    assert len(plan.range_patches) == 1

    patch = plan.range_patches[0]
    assert (patch.start_row, patch.end_row) == (3, 86)
    final_ids = [r[0] for r in patch.id_values]
    assert final_ids == list(range(1, 85))

    deps_by_new_id = {
        patch.id_values[idx][0]: patch.dep_values[idx][0] for idx in range(len(patch.id_values))
    }
    assert deps_by_new_id[1] == "'-"
    assert deps_by_new_id[23] == "'-"
    assert deps_by_new_id[29] == "'23"
    assert deps_by_new_id[33] == "'29"
    # Former 35 had dep 34 (deleted -> 33); former 35 is now 34 -> "'33"
    assert deps_by_new_id[34] == "'33"
    # Former 68 is now 67 -> bridged from 34 to 33 -> "'33"
    assert deps_by_new_id[67] == "'33"
    # Former 85 is now 84 -> depended on former 68 (now 67) -> "'67"
    assert deps_by_new_id[84] == "'67"


def test_consecutive_and_root_deletions_with_multi_dependencies() -> None:
    """
    Tests deleting root ID 1, consecutive IDs (3, 4), and multi-dependency formatting ('13 15 16).
    """
    df = pd.DataFrame(
        [
            {"ID": 1, "DESCRIPCIÓN ACTIVIDAD": "Root", "DEPENDENCIAS": "'-"},
            {"ID": 2, "DESCRIPCIÓN ACTIVIDAD": "Depends on 1", "DEPENDENCIAS": "'1"},
            {"ID": 3, "DESCRIPCIÓN ACTIVIDAD": "Step 3", "DEPENDENCIAS": "'2"},
            {"ID": 4, "DESCRIPCIÓN ACTIVIDAD": "Step 4", "DEPENDENCIAS": "'3"},
            {"ID": 5, "DESCRIPCIÓN ACTIVIDAD": "Join", "DEPENDENCIAS": "'2 4"},
            {"ID": 6, "DESCRIPCIÓN ACTIVIDAD": "Parallel A", "DEPENDENCIAS": "'-"},
            {"ID": 7, "DESCRIPCIÓN ACTIVIDAD": "Parallel B", "DEPENDENCIAS": "'-"},
            {"ID": 8, "DESCRIPCIÓN ACTIVIDAD": "Final Milestone", "DEPENDENCIAS": "'5 6 7"},
        ]
    )

    plan = build_task_removal_plan(
        df=df,
        ids_to_remove_list=[1, 3, 4],
        id_col_letter="A",
        dep_col_letter="D",
        id_col_name="ID",
        dep_col_name="DEPENDENCIAS",
    )

    # Surviving old IDs: [2, 5, 6, 7, 8] -> new IDs: [1, 2, 3, 4, 5]
    # Delete Excel rows: ID 1 (row 3), ID 3 & 4 (rows 5:6) -> descending [(5, 6), (3, 3)]
    assert plan.delete_row_ranges_desc == [(5, 6), (3, 3)]
    patch = plan.range_patches[0]
    deps_by_new_id = {
        patch.id_values[i][0]: patch.dep_values[i][0] for i in range(len(patch.id_values))
    }

    # Old 2 (now 1): depended on deleted root 1 -> becomes no dependency "'-"
    assert deps_by_new_id[1] == "'-"
    # Old 5 (now 2): depended on '2 and '4 (4->3->2), deduplicated -> old 2 (new 1) -> "'1"
    assert deps_by_new_id[2] == "'1"
    # Old 8 (now 5): depended on old '5 6 7 -> new "'2 3 4"
    assert deps_by_new_id[5] == "'2 3 4"


def test_missing_id_aborts_before_mutation() -> None:
    df = pd.DataFrame([{"ID": 1, "DEPENDENCIAS": "'-"}, {"ID": 2, "DEPENDENCIAS": "'1"}])
    with pytest.raises(ValueError, match="99"):
        build_task_removal_plan(df, [2, 99], "A", "D", "ID", "DEPENDENCIAS")


def test_remove_excel_tasks_service_execution_order_and_dry_run(monkeypatch) -> None:
    events: List[Tuple[str, Any]] = []

    class FakeMSRepo:
        def __init__(self, **_kwargs):
            pass

        def download_excel_dataframe(self, sheet_name: str = "Tareas") -> pd.DataFrame:
            return pd.DataFrame(
                [
                    {"ID": 1, "DESCRIPCIÓN ACTIVIDAD": "A", "DEPENDENCIAS": "'-"},
                    {"ID": 2, "DESCRIPCIÓN ACTIVIDAD": "B", "DEPENDENCIAS": "'1"},
                    {"ID": 3, "DESCRIPCIÓN ACTIVIDAD": "C", "DEPENDENCIAS": "'2"},
                    {"ID": 4, "DESCRIPCIÓN ACTIVIDAD": "D", "DEPENDENCIAS": "'3"},
                ]
            )

        def open_workbook_session(self, **_kwargs):
            events.append(("open_session", None))
            return "sess-1"

        def delete_excel_row_range(self, start_row: int, end_row: int, **_kwargs) -> bool:
            events.append(("delete_rows", (start_row, end_row)))
            return True

        def update_excel_range(
            self, start_cell: str, end_cell: str, values: List[List[Any]], **_kwargs
        ) -> bool:
            events.append(("update_range", (f"{start_cell}:{end_cell}", values)))
            return True

        def close_workbook_session(self, **_kwargs) -> None:
            events.append(("close_session", None))

    monkeypatch.setattr("modules.xlsx_management.service.MSGraphRepository", FakeMSRepo)

    # 1. Dry-run must perform zero mutations
    remove_excel_tasks_service(
        raw_task_ids="2",
        drive_item_id="drive-123",
        user_email="pm@mxmart.mx",
        dry_run=True,
    )
    assert events == []

    # 2. Live execution deletes bottom-to-top first, then updates ID and DEPENDENCIAS, then closes session
    remove_excel_tasks_service(
        raw_task_ids="2",
        drive_item_id="drive-123",
        user_email="pm@mxmart.mx",
        dry_run=False,
    )
    assert events == [
        ("open_session", None),
        ("delete_rows", (4, 4)),
        ("update_range", ("A3:A5", [[1], [2], [3]])),
        ("update_range", ("C3:C5", [["'-"], ["'1"], ["'2"]])),
        ("close_session", None),
    ]


def test_pre_command_guard_covers_remove_excel_tasks() -> None:
    assert (
        evaluate_command('.venv/bin/python main.py remove-excel-tasks --ids "34, 56"')["decision"]
        == "ask"
    )
    assert (
        evaluate_command('.venv/bin/python main.py remove-excel-tasks --ids "34, 56" --dry-run')[
            "decision"
        ]
        == "allow"
    )
