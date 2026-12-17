#!/usr/bin/env python3
"""
Deterministic architecture & Compound Engineering guardrail checker.
Runs identically in pre-commit, CI, CLI, and Antigravity PostToolUse hooks.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MAX_AGENTS_MD_LINES = 120
MAX_MAIN_PY_LINES = 100
VALID_RULE_TRIGGERS = {"always_on", "model_decision", "glob", "manual"}
FORBIDDEN_MAIN_IMPORTS = {"requests", "pandas", "msal", "google", "openpyxl"}


def _parse_frontmatter(text: str) -> dict[str, str] | None:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return None

    data: dict[str, str] = {}
    current_key: str | None = None
    for line in lines[1:end_idx]:
        if ":" in line and not line.startswith((" ", "\t")):
            key, val = line.split(":", 1)
            clean_val = val.strip().strip("\"'")
            current_key = key.strip()
            data[current_key] = "" if clean_val in {">", ">-", "|", "|-"} else clean_val
        elif current_key and line.startswith((" ", "\t")) and line.strip():
            prev = data.get(current_key, "")
            data[current_key] = f"{prev} {line.strip()}".strip()
    return data


def _extract_imports(py_path: Path) -> list[str]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append(node.module)
    return imports


def check_agents_docs(errors: list[str]) -> None:
    agents_md = REPO_ROOT / "AGENTS.md"
    if not agents_md.exists():
        errors.append("Missing root AGENTS.md file.")
    else:
        line_count = len(agents_md.read_text(encoding="utf-8").splitlines())
        if line_count > MAX_AGENTS_MD_LINES:
            errors.append(
                f"AGENTS.md has {line_count} lines (exceeds max {MAX_AGENTS_MD_LINES}). "
                "Run the 'compound-lesson' skill pruning step to move details to .agents/rules/ or tests/."
            )

    claude_md = REPO_ROOT / "CLAUDE.md"
    if claude_md.exists():
        content = claude_md.read_text(encoding="utf-8").strip()
        if content != "@AGENTS.md":
            errors.append(
                "CLAUDE.md must contain only '@AGENTS.md' to avoid duplicating sources of truth."
            )


def check_agy_customizations(errors: list[str]) -> None:
    rules_dir = REPO_ROOT / ".agents" / "rules"
    if rules_dir.exists():
        for md_file in sorted(rules_dir.rglob("*.md")):
            if md_file.parent != rules_dir:
                errors.append(
                    f"{md_file.relative_to(REPO_ROOT)}: Antigravity scans only flat .agents/rules/*.md files."
                )
            fm = _parse_frontmatter(md_file.read_text(encoding="utf-8"))
            if not fm or fm.get("trigger") not in VALID_RULE_TRIGGERS:
                errors.append(
                    f"{md_file.relative_to(REPO_ROOT)}: Missing or invalid YAML frontmatter 'trigger' "
                    f"(expected one of {sorted(VALID_RULE_TRIGGERS)})."
                )
            elif fm.get("trigger") == "model_decision" and not fm.get("description"):
                errors.append(
                    f"{md_file.relative_to(REPO_ROOT)}: 'description' is required when trigger=model_decision."
                )

    skills_dir = REPO_ROOT / ".agents" / "skills"
    if skills_dir.exists():
        for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
            fm = _parse_frontmatter(skill_md.read_text(encoding="utf-8"))
            if not fm or not fm.get("name") or not fm.get("description"):
                errors.append(
                    f"{skill_md.relative_to(REPO_ROOT)}: Missing required 'name' or 'description' frontmatter."
                )


def check_main_py(errors: list[str]) -> None:
    main_py = REPO_ROOT / "main.py"
    if not main_py.exists():
        errors.append("Missing entry point main.py.")
        return

    lines = main_py.read_text(encoding="utf-8").splitlines()
    if len(lines) > MAX_MAIN_PY_LINES:
        errors.append(
            f"main.py has {len(lines)} lines (max {MAX_MAIN_PY_LINES}). Keep main.py as a pure CLI dispatcher."
        )

    for imp in _extract_imports(main_py):
        top_pkg = imp.split(".")[0]
        if top_pkg in FORBIDDEN_MAIN_IMPORTS:
            errors.append(
                f"main.py imports '{imp}'. External SDK/HTTP calls belong in modules/<domain>/repository.py."
            )
        if imp.startswith("modules.") and not imp.endswith(".commands"):
            errors.append(
                f"main.py imports '{imp}'. main.py may only import register_commands from modules.<domain>.commands."
            )


def check_module_layers(errors: list[str]) -> None:
    modules_dir = REPO_ROOT / "modules"
    if not modules_dir.exists():
        return

    for py_file in sorted(modules_dir.rglob("*.py")):
        rel = py_file.relative_to(REPO_ROOT)
        role = py_file.stem  # commands | service | repository | schemas | utils | ...
        imports = _extract_imports(py_file)

        if role in {"repository", "schemas", "utils", "planner"}:
            for imp in imports:
                if imp == "argparse" or imp.endswith(".commands") or imp.endswith(".service"):
                    errors.append(
                        f"{rel}: Lower layer '{role}.py' must not import upward module '{imp}'."
                    )
        elif role == "service":
            for imp in imports:
                if imp == "argparse" or imp.endswith(".commands"):
                    errors.append(f"{rel}: 'service.py' must not import CLI layer '{imp}'.")


def main() -> int:
    errors: list[str] = []
    check_agents_docs(errors)
    check_agy_customizations(errors)
    check_main_py(errors)
    check_module_layers(errors)

    if errors:
        print("❌ Architecture & Compound Engineering guardrails failed:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("✅ Architecture & Compound Engineering guardrails passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
