#!/usr/bin/env python3
"""
Antigravity PreToolUse hook for 'run_command'.
1. Denies forced staging of sensitive local files (.env, list_config.json).
2. Prompts user confirmation ('ask') before running live mutating CLI subcommands.
Outputs strict camelCase protojson per Antigravity hooks contract.
"""

from __future__ import annotations

import json
import re
import sys

MUTATING_SUBCOMMANDS = (
    "sync-excel-to-clickup",
    "sync-clickup-to-excel",
    "remove-excel-tasks",
    "sync-clickup-to-forgejo",
    "sync-forgejo-to-clickup",
    "sync-dataframe",
    "sync-datastore",
    "create-tasks-from-excel",
    "create-extra-tasks",
    "update-tasks-from-excel",
    "create-list",
    "upload-gcs",
    "clean-gcs-bucket",
)

SECRET_FORCE_ADD_RE = re.compile(
    r"\bgit\s+add\b.*(?:-f|--force).*(?:\.env\b|list_config\.json\b)|"
    r"\bgit\s+add\b.*(?:\.env\b|list_config\.json\b).*(?:-f|--force)"
)


def evaluate_command(cmd: str) -> dict[str, str]:
    if SECRET_FORCE_ADD_RE.search(cmd):
        return {
            "decision": "deny",
            "reason": "Blocked forced git staging of sensitive file (.env or list_config.json).",
        }

    # Read-only --help / -h or --dry-run invocations are always safe
    if re.search(r"(?:^|\s)(?:-h|--help|--dry-run)(?:\s|$)", cmd):
        return {"decision": "allow"}

    if "main.py" in cmd:
        for sub in MUTATING_SUBCOMMANDS:
            if re.search(rf"\b{re.escape(sub)}\b", cmd):
                return {
                    "decision": "ask",
                    "reason": f"Live mutating CLI subcommand '{sub}' affects external ClickUp/Excel/GCP state.",
                }

        if re.search(r"\bcrud-usage-logs\b", cmd) and re.search(
            r"--action\s+(?:create|update|delete|recalculate-costs)\b", cmd
        ):
            return {
                "decision": "ask",
                "reason": "Mutating BigQuery usage logs (--action create/update/delete) requires confirmation.",
            }

    return {"decision": "allow"}


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        print(json.dumps({"decision": "allow"}))
        return 0

    cmd = payload.get("toolCall", {}).get("args", {}).get("CommandLine", "") or ""
    result = evaluate_command(cmd)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
