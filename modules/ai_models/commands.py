"""
CLI command definitions and handlers for Gemini AI task creation and updates.
"""

import argparse

from modules.ai_models.service import (
    create_extra_tasks_from_excel_service,
    create_tasks_from_excel_service,
    update_tasks_from_excel_service,
)
from modules.constants import DEFAULT_EXCEL_SHEET, EXTRA_TASK_SHEETS


def _handle_create_tasks(args: argparse.Namespace) -> None:
    create_tasks_from_excel_service(
        list_id=args.list_id,
        execution_limit=args.limit,
        drive_item_id=args.drive_item_id,
        user_email=args.user_email,
        sheet_name=args.sheet_name,
        instruction_path=args.instruction_file,
        model_name=args.model,
        config_file=args.config_file,
        no_ai=args.no_ai,
        create_forgejo_issues=not args.no_forgejo,
    )


def _handle_update_tasks(args: argparse.Namespace) -> None:
    update_tasks_from_excel_service(
        execution_limit=args.limit,
        drive_item_id=args.drive_item_id,
        user_email=args.user_email,
        sheet_name=args.sheet_name,
        instruction_path=args.instruction_file,
        model_name=args.model,
        config_file=args.config_file,
        sync_forgejo_issues=not args.no_forgejo,
    )


def _handle_create_extra_tasks(args: argparse.Namespace) -> None:
    selected_sheets = (
        [s.strip() for s in args.sheets.split(",") if s.strip()]
        if args.sheets
        else list(EXTRA_TASK_SHEETS)
    )
    create_extra_tasks_from_excel_service(
        list_id=args.list_id,
        sheets=selected_sheets,
        execution_limit=args.limit,
        drive_item_id=args.drive_item_id,
        user_email=args.user_email,
        base_sheet_name=args.base_sheet,
        instruction_path=args.instruction_file,
        model_name=args.model,
        config_file=args.config_file,
        no_ai=args.no_ai,
        create_forgejo_issues=not args.no_forgejo,
        dry_run=args.dry_run,
    )


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    """Registers AI-powered ClickUp story creation and update subcommands."""
    c_parser = subparsers.add_parser(
        "create-tasks-from-excel",
        help="Creates new ClickUp tasks from Excel rows using Gemini AI description generator and deferred dependencies",
    )
    c_parser.add_argument(
        "--list-id",
        type=str,
        help="Target ClickUp List ID where tasks will be created (default: reads active items from list_config.json)",
    )
    c_parser.add_argument(
        "--limit",
        type=int,
        default=3,
        help="Max number of unlinked Excel rows to process (default: 3)",
    )
    c_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    c_parser.add_argument(
        "--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file"
    )
    c_parser.add_argument(
        "--sheet-name",
        type=str,
        default=DEFAULT_EXCEL_SHEET,
        help="Worksheet name in Excel (default: Tareas)",
    )
    c_parser.add_argument(
        "--instruction-file", type=str, help="Custom path to system_instruction.txt file"
    )
    c_parser.add_argument(
        "--model", type=str, help="Gemini model name (e.g. gemini-2.5-flash, gemini-3.5-flash-lite)"
    )
    c_parser.add_argument(
        "--config-file",
        type=str,
        help="Path to JSON/TXT file containing list_id to drive_item_id mappings",
    )
    c_parser.add_argument(
        "--no-ai",
        action="store_true",
        help="Bypass Gemini AI description generation and use raw activity description for fast testing",
    )
    c_parser.add_argument(
        "--no-forgejo",
        action="store_true",
        help="Skip automatic Forgejo Issue creation alongside ClickUp task creation",
    )
    c_parser.set_defaults(handler=_handle_create_tasks)

    u_parser = subparsers.add_parser(
        "update-tasks-from-excel",
        help="Updates existing ClickUp tasks where Excel column 'NEEDS UPDATE' is TRUE",
    )
    u_parser.add_argument(
        "--limit", type=int, default=5, help="Max number of tasks to update (default: 5)"
    )
    u_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    u_parser.add_argument(
        "--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file"
    )
    u_parser.add_argument(
        "--sheet-name",
        type=str,
        default=DEFAULT_EXCEL_SHEET,
        help="Worksheet name in Excel (default: Tareas)",
    )
    u_parser.add_argument(
        "--instruction-file", type=str, help="Custom path to update_task_instruction.txt file"
    )
    u_parser.add_argument("--model", type=str, help="Gemini model name (e.g. gemini-2.5-flash)")
    u_parser.add_argument(
        "--config-file",
        type=str,
        help="Path to JSON/TXT file containing list_id to drive_item_id mappings",
    )
    u_parser.add_argument(
        "--no-forgejo",
        action="store_true",
        help="Skip automatic update of the corresponding Forgejo Issue",
    )
    u_parser.set_defaults(handler=_handle_update_tasks)

    e_parser = subparsers.add_parser(
        "create-extra-tasks",
        help="Generates stories from 'Secundarias' and 'Tickets' sheets, creates ClickUp tasks + Tareas dependencies and Forgejo Issues",
    )
    e_parser.add_argument(
        "--list-id",
        type=str,
        help="Target ClickUp List ID (default: active items in list_config.json)",
    )
    e_parser.add_argument(
        "--sheets",
        type=str,
        default=",".join(EXTRA_TASK_SHEETS),
        help="Comma-separated sheet names to process (default: 'Secundarias,Tickets')",
    )
    e_parser.add_argument(
        "--base-sheet",
        type=str,
        default=DEFAULT_EXCEL_SHEET,
        help="Reference worksheet name for TAREA_DEPENDENCIA lookups (default: Tareas)",
    )
    e_parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Max number of tasks to create per list across selected sheets (default: 10)",
    )
    e_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    e_parser.add_argument(
        "--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file"
    )
    e_parser.add_argument(
        "--instruction-file", type=str, help="Custom path to system_instruction.txt file"
    )
    e_parser.add_argument(
        "--model", type=str, help="Gemini model name (e.g. gemini-3.5-flash-lite)"
    )
    e_parser.add_argument("--config-file", type=str, help="Path to list_config.json mapping file")
    e_parser.add_argument(
        "--no-ai",
        action="store_true",
        help="Bypass Gemini AI generation and use raw title/prompt text for fast testing",
    )
    e_parser.add_argument(
        "--no-forgejo",
        action="store_true",
        help="Skip automatic Forgejo Issue creation alongside ClickUp task creation",
    )
    e_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview pending rows, TAREA_DEPENDENCIA links, and Forgejo routing without creating tasks",
    )
    e_parser.set_defaults(handler=_handle_create_extra_tasks)
