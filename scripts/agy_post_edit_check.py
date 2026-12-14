#!/usr/bin/env python3
"""
Antigravity PostToolUse hook for 'edit_file' and 'write_file'.
Auto-formats edited workspace Python files with Ruff and validates architecture guardrails.
Outputs strict camelCase protojson ('{}' on success, 'overwriteResult' only on guardrail failure).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
VENV_RUFF = REPO_ROOT / ".venv" / "bin" / "ruff"
VENV_PYTHON = REPO_ROOT / ".venv" / "bin" / "python"
ARCH_SCRIPT = REPO_ROOT / "scripts" / "check_architecture.py"


def _is_within_repo(path: Path) -> bool:
    try:
        path.resolve().relative_to(REPO_ROOT)
        return True
    except ValueError:
        return False


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        print("{}")
        return 0

    if payload.get("error"):
        print("{}")
        return 0

    raw_path = payload.get("toolCall", {}).get("args", {}).get("Path", "")
    if not raw_path:
        print("{}")
        return 0

    target = Path(raw_path).resolve()
    if not target.exists() or not _is_within_repo(target):
        print("{}")
        return 0

    if target.suffix == ".py" and VENV_RUFF.exists():
        subprocess.run(
            [str(VENV_RUFF), "check", "--fix", "--quiet", str(target)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            timeout=10,
        )
        subprocess.run(
            [str(VENV_RUFF), "format", "--quiet", str(target)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            timeout=10,
        )

    rel = target.relative_to(REPO_ROOT)
    should_check_arch = (
        target.suffix == ".py"
        or rel.name in {"AGENTS.md", "CLAUDE.md"}
        or (rel.parts and rel.parts[0] == ".agents")
    )

    if should_check_arch and ARCH_SCRIPT.exists():
        python_bin = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable
        proc = subprocess.run(
            [python_bin, str(ARCH_SCRIPT)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode != 0:
            err_msg = (proc.stderr or proc.stdout).strip()
            print(
                json.dumps(
                    {
                        "overwriteResult": (
                            f"File written ({rel}), but Compound Engineering guardrail failed:\n"
                            f"{err_msg}\nFix this violation immediately."
                        )
                    }
                )
            )
            return 0

    print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
