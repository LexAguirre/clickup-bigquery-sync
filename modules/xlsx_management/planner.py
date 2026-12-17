"""
Pure planning logic for removing tasks from an Excel schedule while bridging
transitive dependencies, preserving text dependency formatting, and renumbering IDs.
"""

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Set, Tuple

import pandas as pd


@dataclass(frozen=True)
class RemovedTaskInfo:
    old_id: int
    excel_row: int
    title: str
    clickup_id: str


@dataclass(frozen=True)
class DependencyChangeInfo:
    old_id: int
    new_id: int
    old_deps_formatted: str
    new_deps_formatted: str


@dataclass(frozen=True)
class ContiguousRangePatch:
    start_row: int
    end_row: int
    id_values: List[List[int]]
    dep_values: List[List[str]]


@dataclass(frozen=True)
class TaskRemovalPlan:
    removed_tasks: List[RemovedTaskInfo]
    delete_row_ranges_desc: List[Tuple[int, int]]
    range_patches: List[ContiguousRangePatch]
    bridged_changes: List[DependencyChangeInfo]
    id_col_letter: str
    dep_col_letter: str
    surviving_count: int
    renumbered_count: int


def parse_task_ids_arg(raw_ids: str) -> List[int]:
    """Parses a string like '34, 56, 78, 90, 284' into unique positive integers."""
    if not raw_ids or not str(raw_ids).strip():
        raise ValueError("Task IDs string cannot be empty.")

    tokens = [tok.strip() for tok in re.split(r"[\s,;]+", str(raw_ids).strip()) if tok.strip()]
    if not tokens:
        raise ValueError("No valid task IDs provided.")

    parsed: List[int] = []
    for tok in tokens:
        if not tok.isdigit() or int(tok) <= 0:
            raise ValueError(f"Invalid task ID '{tok}'. Task IDs must be positive integers.")
        val = int(tok)
        if val not in parsed:
            parsed.append(val)
    return parsed


def parse_excel_dependency_ids(val: Any) -> List[int]:
    """
    Safely parses Excel DEPENDENCIAS cell values into a deduplicated list of positive integers.
    Handles '-', leading apostrophes ("'13 15 16"), ints, floats (33.0 from pandas), and NaNs.
    """
    if val is None or pd.isna(val):
        return []
    if isinstance(val, bool):
        return []
    if isinstance(val, int):
        return [val] if val > 0 else []
    if isinstance(val, float):
        int_val = int(round(val))
        return [int_val] if int_val > 0 else []

    raw = str(val).strip().lstrip("'").strip()
    if not raw or raw in {"-", "nan", "none", "null"}:
        return []

    result: List[int] = []
    for token in re.split(r"[\s,;]+", raw):
        if not token or token == "-":
            continue
        # Handle float-like string tokens such as "33.0" without splitting into 33 and 0
        if re.fullmatch(r"\d+\.0+", token):
            num = int(float(token))
            if num > 0 and num not in result:
                result.append(num)
            continue
        for match in re.findall(r"\d+", token):
            num = int(match)
            if num > 0 and num not in result:
                result.append(num)
    return result


def format_excel_dependencies(dep_ids: List[int]) -> str:
    """
    Formats dependency IDs with a leading apostrophe so Excel stores them as text:
    - No dependencies: '-
    - One dependency: '1
    - Multiple dependencies: '13 15 16
    """
    if not dep_ids:
        return "'-"
    return "'" + " ".join(str(d) for d in dep_ids)


def group_rows_descending(excel_rows: List[int]) -> List[Tuple[int, int]]:
    """
    Groups Excel row numbers into contiguous (start_row, end_row) ranges ordered
    strictly from bottom to top so deleting earlier ranges never shifts upper row indices.
    """
    if not excel_rows:
        return []
    sorted_asc = sorted(set(excel_rows))
    ranges: List[Tuple[int, int]] = []
    start = sorted_asc[0]
    end = sorted_asc[0]
    for r in sorted_asc[1:]:
        if r == end + 1:
            end = r
        else:
            ranges.append((start, end))
            start = r
            end = r
    ranges.append((start, end))
    ranges.reverse()
    return ranges


def build_task_removal_plan(
    df: pd.DataFrame,
    ids_to_remove_list: List[int],
    id_col_letter: str,
    dep_col_letter: str,
    id_col_name: str,
    dep_col_name: str,
) -> TaskRemovalPlan:
    """
    Computes the complete deterministic removal, dependency bridging, and ID renumbering plan.
    Raises ValueError before any mutation if requested IDs do not exist or duplicate IDs are present.
    """
    ids_to_remove: Set[int] = set(ids_to_remove_list)
    if not ids_to_remove:
        raise ValueError("No task IDs specified for removal.")

    # 1. Extract all valid task rows with their 1-based Excel row index (pos + 3, since header=1 is Row 2)
    task_rows: List[Dict[str, Any]] = []
    seen_ids: Set[int] = set()

    for pos_idx, (_, row) in enumerate(df.iterrows()):
        raw_id = row.get(id_col_name)
        if raw_id is None or pd.isna(raw_id) or str(raw_id).strip() == "":
            continue
        try:
            task_id = int(round(float(str(raw_id).strip().lstrip("'"))))
        except (ValueError, TypeError):
            continue
        if task_id <= 0:
            continue
        if task_id in seen_ids:
            raise ValueError(
                f"Duplicate task ID '{task_id}' detected in column '{id_col_name}' (Excel row {pos_idx + 3}). "
                "Resolve duplicate IDs before running automatic removal."
            )
        seen_ids.add(task_id)

        deps = parse_excel_dependency_ids(row.get(dep_col_name))
        activity = str(row.get("DESCRIPCIÓN ACTIVIDAD", "") or "").strip()
        title_id = str(row.get("CLICKUP TITLE ID", "") or "").strip()
        clickup_id = str(row.get("CLICKUP ID", "") or "").strip()
        if clickup_id.lower() == "nan":
            clickup_id = ""
        display_title = (
            f"{title_id} - {activity}" if title_id and title_id.lower() != "nan" else activity
        )

        task_rows.append(
            {
                "old_id": task_id,
                "excel_row": pos_idx + 3,
                "orig_deps": deps,
                "title": display_title[:70],
                "clickup_id": clickup_id,
            }
        )

    missing_ids = sorted(ids_to_remove - seen_ids)
    if missing_ids:
        missing_str = ", ".join(str(i) for i in missing_ids)
        raise ValueError(f"Task ID(s) not found in Excel column '{id_col_name}': {missing_str}")

    orig_deps_map: Dict[int, List[int]] = {r["old_id"]: r["orig_deps"] for r in task_rows}

    # 2. Transitively resolve predecessors through any deleted task(s), cycle-safe
    memo: Dict[int, List[int]] = {}

    def resolve_dep(dep_id: int, visiting: Set[int]) -> List[int]:
        if dep_id in memo:
            return memo[dep_id]
        if dep_id in visiting:
            return []
        if dep_id not in ids_to_remove:
            return [dep_id] if dep_id in seen_ids else []

        next_visiting = visiting | {dep_id}
        resolved: List[int] = []
        for parent_id in orig_deps_map.get(dep_id, []):
            for anc in resolve_dep(parent_id, next_visiting):
                if anc not in resolved:
                    resolved.append(anc)
        if not visiting:
            memo[dep_id] = resolved
        return resolved

    removed_tasks: List[RemovedTaskInfo] = []
    surviving_rows: List[Dict[str, Any]] = []

    for r in task_rows:
        tid = r["old_id"]
        if tid in ids_to_remove:
            removed_tasks.append(
                RemovedTaskInfo(
                    old_id=tid,
                    excel_row=r["excel_row"],
                    title=r["title"],
                    clickup_id=r["clickup_id"],
                )
            )
        else:
            bridged_old: List[int] = []
            for d in r["orig_deps"]:
                for resolved_d in resolve_dep(d, set()):
                    if resolved_d != tid and resolved_d not in bridged_old:
                        bridged_old.append(resolved_d)
            surviving_rows.append({**r, "bridged_old_deps": bridged_old})

    deleted_excel_rows = [rm.excel_row for rm in removed_tasks]
    delete_ranges_desc = group_rows_descending(deleted_excel_rows)

    # 3. Assign contiguous sequential IDs (1..M) and remap all dependencies
    old_to_new_id: Dict[int, int] = {
        r["old_id"]: new_idx for new_idx, r in enumerate(surviving_rows, start=1)
    }

    bridged_changes: List[DependencyChangeInfo] = []
    renumbered_count = 0
    post_delete_rows: List[Dict[str, Any]] = []

    for r in surviving_rows:
        old_id = r["old_id"]
        new_id = old_to_new_id[old_id]
        if new_id != old_id:
            renumbered_count += 1

        new_deps: List[int] = []
        for old_d in r["bridged_old_deps"]:
            mapped = old_to_new_id.get(old_d)
            if mapped is not None and mapped != new_id and mapped not in new_deps:
                new_deps.append(mapped)

        old_fmt = format_excel_dependencies(r["orig_deps"])
        new_fmt = format_excel_dependencies(new_deps)

        # Record explicit dependency rewires (where predecessors changed beyond uniform ID shift, or any change)
        had_deleted_dep = any(d in ids_to_remove for d in r["orig_deps"])
        if had_deleted_dep or old_fmt != new_fmt:
            bridged_changes.append(
                DependencyChangeInfo(
                    old_id=old_id,
                    new_id=new_id,
                    old_deps_formatted=old_fmt,
                    new_deps_formatted=new_fmt,
                )
            )

        shifted_up_by = sum(1 for del_row in deleted_excel_rows if del_row < r["excel_row"])
        new_excel_row = r["excel_row"] - shifted_up_by

        post_delete_rows.append(
            {
                "new_excel_row": new_excel_row,
                "new_id": new_id,
                "new_dep_str": new_fmt,
            }
        )

    # 4. Group surviving rows into contiguous range patches (normally 1 single range A3:A{M+2} & D3:D{M+2})
    range_patches: List[ContiguousRangePatch] = []
    if post_delete_rows:
        seg_start = post_delete_rows[0]["new_excel_row"]
        seg_end = seg_start
        seg_ids: List[List[int]] = [[post_delete_rows[0]["new_id"]]]
        seg_deps: List[List[str]] = [[post_delete_rows[0]["new_dep_str"]]]

        for item in post_delete_rows[1:]:
            r_num = item["new_excel_row"]
            if r_num == seg_end + 1:
                seg_end = r_num
                seg_ids.append([item["new_id"]])
                seg_deps.append([item["new_dep_str"]])
            else:
                range_patches.append(
                    ContiguousRangePatch(
                        start_row=seg_start,
                        end_row=seg_end,
                        id_values=seg_ids,
                        dep_values=seg_deps,
                    )
                )
                seg_start = r_num
                seg_end = r_num
                seg_ids = [[item["new_id"]]]
                seg_deps = [[item["new_dep_str"]]]

        range_patches.append(
            ContiguousRangePatch(
                start_row=seg_start,
                end_row=seg_end,
                id_values=seg_ids,
                dep_values=seg_deps,
            )
        )

    return TaskRemovalPlan(
        removed_tasks=removed_tasks,
        delete_row_ranges_desc=delete_ranges_desc,
        range_patches=range_patches,
        bridged_changes=bridged_changes,
        id_col_letter=id_col_letter,
        dep_col_letter=dep_col_letter,
        surviving_count=len(surviving_rows),
        renumbered_count=renumbered_count,
    )
