"""
CLI Entry Point for ClickUp <-> BigQuery <-> Excel Online <-> Gemini Automation Toolkit.
Registers domain command modules and dispatches CLI executions.
"""

import argparse

from modules.ai_models.commands import register_commands as register_ai_models_commands
from modules.bigquery_sync.commands import (
    register_commands as register_bigquery_commands,
)
from modules.clickup.commands import register_commands as register_clickup_commands
from modules.datastore.commands import register_commands as register_datastore_commands
from modules.diagnostics.commands import (
    register_commands as register_diagnostics_commands,
)
from modules.forgejo.commands import register_commands as register_forgejo_commands
from modules.multimedia.commands import (
    register_commands as register_multimedia_commands,
)
from modules.usage_logs.commands import (
    register_commands as register_usage_logs_commands,
)
from modules.xlsx_management.commands import register_commands as register_xlsx_commands


def build_cli() -> argparse.ArgumentParser:
    """Instantiates the root CLI ArgumentParser and registers all domain modules."""
    parser = argparse.ArgumentParser(
        description="ClickUp <-> BigQuery <-> Excel Online <-> Gemini CLI Toolkit"
    )
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    # DIAGNOSTICS & INTEGRITY CHECKS (DIAGNOSE, COMPARE-DATES, VERIFY-IDS) #
    register_diagnostics_commands(subparsers)

    # CLICKUP MANAGEMENT & EXTRACTION #
    register_clickup_commands(subparsers)

    # XLSX MANAGEMENT & BIDIRECTIONAL SYNC #
    register_xlsx_commands(subparsers)

    # BIGQUERY SYNCHRONIZATION #
    register_bigquery_commands(subparsers)

    # GEMINI ENTERPRISE DATASTORE #
    register_datastore_commands(subparsers)

    # AI MODELS (STORY GENERATION & UPDATES) #
    register_ai_models_commands(subparsers)

    # USAGE LOGS & METRICS (BIGQUERY CRUD) #
    register_usage_logs_commands(subparsers)

    # MULTIMEDIA (GOOGLE CLOUD STORAGE) #
    register_multimedia_commands(subparsers)

    # FORGEJO GIT INTEGRATION #
    register_forgejo_commands(subparsers)

    return parser


def main() -> None:
    """CLI Entry Point: parses arguments and invokes the registered module handler."""
    parser = build_cli()
    args = parser.parse_args()

    if hasattr(args, "handler"):
        args.handler(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
