"""
CLI command definitions and handlers for workspace diagnostics and Excel-ClickUp integrity checks.
"""

import argparse

from modules.config import parse_list_ids_arg
from modules.constants import DEFAULT_EXCEL_SHEET
from modules.diagnostics.service import (
    compare_dates_service,
    diagnose_workspace_service,
    verify_clickup_ids_service,
)


def _handle_diagnose(args: argparse.Namespace) -> None:
    diagnose_workspace_service()


def _handle_compare_dates(args: argparse.Namespace) -> None:
    list_ids = parse_list_ids_arg(args.list_ids, config_file=args.config_file)
    compare_dates_service(
        list_ids=list_ids,
        inter_list_delay=args.delay,
        drive_item_id=args.drive_item_id,
        user_email=args.user_email,
        sheet_name=args.sheet_name,
        config_file=args.config_file,
    )


def _handle_verify_clickup_ids(args: argparse.Namespace) -> None:
    list_ids = parse_list_ids_arg(args.list_ids, config_file=args.config_file)
    verify_clickup_ids_service(
        list_ids=list_ids,
        inter_list_delay=args.delay,
        drive_item_id=args.drive_item_id,
        user_email=args.user_email,
        sheet_name=args.sheet_name,
        config_file=args.config_file,
    )


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    """Registers workspace diagnostic and integrity verification subcommands."""
    diag_parser = subparsers.add_parser(
        "diagnose",
        help="Explores ClickUp workspaces, spaces, folders, and lists to diagnose API access",
    )
    diag_parser.set_defaults(handler=_handle_diagnose)

    cd_parser = subparsers.add_parser(
        "compare-dates",
        help="Compares start_date and due_date between Excel Online and ClickUp tasks (flags weekends)",
    )
    cd_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma")
    cd_parser.add_argument(
        "--delay",
        type=float,
        default=1.5,
        help="Pause in seconds between processing lists (default: 1.5s)",
    )
    cd_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    cd_parser.add_argument(
        "--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file"
    )
    cd_parser.add_argument(
        "--sheet-name",
        type=str,
        default=DEFAULT_EXCEL_SHEET,
        help="Worksheet name in Excel (default: Tareas)",
    )
    cd_parser.add_argument(
        "--config-file",
        type=str,
        help="Path to JSON/TXT file containing list_id to drive_item_id mappings",
    )
    cd_parser.set_defaults(handler=_handle_compare_dates)

    vids_parser = subparsers.add_parser(
        "verify-clickup-ids",
        help="Verifies that ClickUp IDs in Excel Online actually exist in ClickUp; prints details for missing ones",
    )
    vids_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma")
    vids_parser.add_argument(
        "--delay",
        type=float,
        default=1.5,
        help="Pause in seconds between processing lists (default: 1.5s)",
    )
    vids_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    vids_parser.add_argument(
        "--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file"
    )
    vids_parser.add_argument(
        "--sheet-name",
        type=str,
        default=DEFAULT_EXCEL_SHEET,
        help="Worksheet name in Excel (default: Tareas)",
    )
    vids_parser.add_argument(
        "--config-file",
        type=str,
        help="Path to JSON/TXT file containing list_id to drive_item_id mappings",
    )
    vids_parser.set_defaults(handler=_handle_verify_clickup_ids)
