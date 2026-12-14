"""
CLI command definitions and handlers for BigQuery DataFrame synchronization.
"""

import argparse

from modules.bigquery_sync.service import sync_dataframe_to_bigquery_service
from modules.config import parse_list_ids_arg
from modules.constants import DEFAULT_EXCEL_SHEET


def _handle_sync_dataframe(args: argparse.Namespace) -> None:
    list_ids = parse_list_ids_arg(args.list_ids, config_file=args.config_file)
    sync_dataframe_to_bigquery_service(
        list_ids=list_ids,
        inter_list_delay=args.delay,
        update_excel=args.update_excel,
        drive_item_id=args.drive_item_id,
        user_email=args.user_email,
        sheet_name=args.sheet_name,
        config_file=args.config_file,
    )


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    """Registers BigQuery DataFrame sync subcommands."""
    df_parser = subparsers.add_parser(
        "sync-dataframe",
        help="Extracts lists, generates Pandas DataFrames, and sends them to BigQuery",
    )
    df_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma")
    df_parser.add_argument(
        "--delay",
        type=float,
        default=1.5,
        help="Pause in seconds between processing lists (default: 1.5s)",
    )
    df_parser.add_argument(
        "--update-excel",
        action="store_true",
        help="Updates task status and progress in Excel Online via CLICKUP ID",
    )
    df_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    df_parser.add_argument(
        "--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file"
    )
    df_parser.add_argument(
        "--sheet-name",
        type=str,
        default=DEFAULT_EXCEL_SHEET,
        help="Worksheet name in Excel (default: Tareas)",
    )
    df_parser.add_argument(
        "--config-file",
        type=str,
        help="Path to JSON/TXT file containing list_id to drive_item_id mappings",
    )
    df_parser.set_defaults(handler=_handle_sync_dataframe)
