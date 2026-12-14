"""
CLI command definitions and handlers for ClickUp list creation and activity extraction.
"""

import argparse

from modules.clickup.service import create_clickup_list_service, fetch_activities_service
from modules.config import parse_list_ids_arg
from modules.constants import DEFAULT_EXCEL_SHEET


def _handle_fetch_activities(args: argparse.Namespace) -> None:
    list_ids = parse_list_ids_arg(args.list_ids)
    fetch_activities_service(
        list_ids=list_ids,
        sync_bq=args.sync_bq,
        inter_list_delay=args.delay,
    )


def _handle_create_list(args: argparse.Namespace) -> None:
    create_clickup_list_service(
        name=args.name,
        folder_id=args.folder_id,
        space_id=args.space_id,
        content=args.content,
        save_to_config=args.save_config,
        drive_item_id=args.drive_item_id,
        user_email=args.user_email,
        excel_file_name=args.excel_file_name,
        sheet_name=args.sheet_name,
        config_file=args.config_file,
    )


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    """Registers ClickUp domain subcommands onto the root CLI parser."""
    fetch_parser = subparsers.add_parser(
        "fetch-activities",
        help="Extracts activities from ClickUp and prints structured summaries",
    )
    fetch_parser.add_argument(
        "--list-ids",
        type=str,
        help="ClickUp list IDs separated by comma (e.g., 901705208158,1600210000001089)",
    )
    fetch_parser.add_argument(
        "--sync-bq",
        action="store_true",
        help="Syncs activities directly into BigQuery",
    )
    fetch_parser.add_argument(
        "--delay",
        type=float,
        default=1.5,
        help="Pause in seconds between processing lists (default: 1.5s)",
    )
    fetch_parser.set_defaults(handler=_handle_fetch_activities)

    create_list_parser = subparsers.add_parser(
        "create-list",
        help="Creates a new list in ClickUp inside a Folder or Space and optionally saves it to list_config.json",
    )
    create_list_parser.add_argument(
        "--name", type=str, required=True, help="Name of the new ClickUp List"
    )
    create_list_parser.add_argument(
        "--folder-id", type=str, help="Folder ID where the list will be created"
    )
    create_list_parser.add_argument(
        "--space-id",
        type=str,
        help="Space ID where the list will be created (if creating list outside a folder)",
    )
    create_list_parser.add_argument(
        "--content", type=str, help="Description/content for the new list"
    )
    create_list_parser.add_argument(
        "--save-config",
        action="store_true",
        help="Save the new list entry automatically to list_config.json",
    )
    create_list_parser.add_argument(
        "--drive-item-id", type=str, help="OneDrive item ID of the associated Excel file"
    )
    create_list_parser.add_argument(
        "--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file"
    )
    create_list_parser.add_argument(
        "--excel-file-name", type=str, help="Associated Excel file name"
    )
    create_list_parser.add_argument(
        "--sheet-name",
        type=str,
        default=DEFAULT_EXCEL_SHEET,
        help="Worksheet name in Excel (default: Tareas)",
    )
    create_list_parser.add_argument(
        "--config-file",
        type=str,
        help="Path to JSON/TXT file containing list mappings (default: list_config.json)",
    )
    create_list_parser.set_defaults(handler=_handle_create_list)
