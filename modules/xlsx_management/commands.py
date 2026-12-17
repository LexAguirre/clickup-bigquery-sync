"""
CLI command definitions and handlers for Excel Online search and ClickUp <-> Excel synchronization.
"""

import argparse

from modules.config import parse_list_ids_arg
from modules.constants import DEFAULT_EXCEL_SHEET
from modules.xlsx_management.service import (
    remove_excel_tasks_service,
    search_excel_service,
    sync_clickup_to_excel_service,
    sync_excel_to_clickup_service,
)


def _handle_search_excel(args: argparse.Namespace) -> None:
    search_excel_service(file_name=args.name, user_email=args.user_email)


def _handle_sync_excel_to_clickup(args: argparse.Namespace) -> None:
    list_ids = parse_list_ids_arg(args.list_ids, config_file=args.config_file)
    update_dur = args.update_duration or (not args.update_dates)
    sync_excel_to_clickup_service(
        list_ids=list_ids,
        update_duration=update_dur,
        update_dates=args.update_dates,
        inter_list_delay=args.delay,
        drive_item_id=args.drive_item_id,
        user_email=args.user_email,
        sheet_name=args.sheet_name,
        config_file=args.config_file,
    )


def _handle_sync_clickup_to_excel(args: argparse.Namespace) -> None:
    list_ids = parse_list_ids_arg(args.list_ids, config_file=args.config_file)
    sync_clickup_to_excel_service(
        list_ids=list_ids,
        inter_list_delay=args.delay,
        drive_item_id=args.drive_item_id,
        user_email=args.user_email,
        sheet_name=args.sheet_name,
        config_file=args.config_file,
    )


def _handle_remove_excel_tasks(args: argparse.Namespace) -> None:
    remove_excel_tasks_service(
        raw_task_ids=args.ids,
        list_id=args.list_id,
        drive_item_id=args.drive_item_id,
        user_email=args.user_email,
        sheet_name=args.sheet_name,
        config_file=args.config_file,
        dry_run=args.dry_run,
    )


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    """Registers Excel management and bidirectional sync subcommands."""
    search_parser = subparsers.add_parser(
        "search-excel",
        help="Searches OneDrive for matching .xlsx files and prints metadata",
    )
    search_parser.add_argument(
        "--name", type=str, required=True, help="File name to search in OneDrive"
    )
    search_parser.add_argument(
        "--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file"
    )
    search_parser.set_defaults(handler=_handle_search_excel)

    e2c_parser = subparsers.add_parser(
        "sync-excel-to-clickup",
        help="Reads Excel data and updates specific fields in ClickUp tickets (HORAS -> Duración estimada, INICIO ACT/FIN ACT -> Dates)",
    )
    e2c_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma")
    e2c_parser.add_argument(
        "--update-duration",
        action="store_true",
        help="Updates ClickUp task time_estimate (Duración estimada) using Excel HORAS column",
    )
    e2c_parser.add_argument(
        "--update-dates",
        action="store_true",
        help="Updates ClickUp task start_date and due_date using Excel INICIO ACT and FIN ACT columns",
    )
    e2c_parser.add_argument(
        "--delay",
        type=float,
        default=1.5,
        help="Pause in seconds between processing lists (default: 1.5s)",
    )
    e2c_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    e2c_parser.add_argument(
        "--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file"
    )
    e2c_parser.add_argument(
        "--sheet-name",
        type=str,
        default=DEFAULT_EXCEL_SHEET,
        help="Worksheet name in Excel (default: Tareas)",
    )
    e2c_parser.add_argument(
        "--config-file",
        type=str,
        help="Path to JSON/TXT file containing list_id to drive_item_id mappings",
    )
    e2c_parser.set_defaults(handler=_handle_sync_excel_to_clickup)

    c2e_parser = subparsers.add_parser(
        "sync-clickup-to-excel",
        help="Reads ClickUp tasks and updates status, assignees, HORAS, TAGS, and %% AVANCE in Excel Online",
    )
    c2e_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma")
    c2e_parser.add_argument(
        "--delay",
        type=float,
        default=1.5,
        help="Pause in seconds between processing lists (default: 1.5s)",
    )
    c2e_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    c2e_parser.add_argument(
        "--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file"
    )
    c2e_parser.add_argument(
        "--sheet-name",
        type=str,
        default=DEFAULT_EXCEL_SHEET,
        help="Worksheet name in Excel (default: Tareas)",
    )
    c2e_parser.add_argument(
        "--config-file",
        type=str,
        help="Path to JSON/TXT file containing list_id to drive_item_id mappings",
    )
    c2e_parser.set_defaults(handler=_handle_sync_clickup_to_excel)

    rm_parser = subparsers.add_parser(
        "remove-excel-tasks",
        help="Removes tasks by Column A 'ID' from Excel Online, bridges dependencies, and renumbers IDs without breaking formulas",
    )
    rm_parser.add_argument(
        "--ids",
        type=str,
        required=True,
        help="Comma-separated task IDs from Column A 'ID' (e.g. \"34, 56, 78, 90, 284\")",
    )
    rm_parser.add_argument(
        "--list-id",
        type=str,
        help="ClickUp List ID in list_config.json identifying the target Excel file",
    )
    rm_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    rm_parser.add_argument(
        "--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file"
    )
    rm_parser.add_argument(
        "--sheet-name",
        type=str,
        default=None,
        help="Worksheet name in Excel (defaults to list_config.json sheet_name or 'Tareas')",
    )
    rm_parser.add_argument(
        "--config-file",
        type=str,
        help="Path to JSON/TXT file containing list_id to drive_item_id mappings",
    )
    rm_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview rows to delete, bridged dependencies, and new IDs without modifying Excel Online",
    )
    rm_parser.set_defaults(handler=_handle_remove_excel_tasks)
