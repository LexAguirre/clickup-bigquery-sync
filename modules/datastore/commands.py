"""
CLI command definitions and handlers for Gemini Enterprise / Vertex AI Search Data Store sync.
"""

import argparse

from modules.config import parse_list_ids_arg
from modules.datastore.service import sync_datastore_service


def _handle_sync_datastore(args: argparse.Namespace) -> None:
    list_ids = parse_list_ids_arg(args.list_ids, config_file=args.config_file)
    sync_datastore_service(
        list_ids=list_ids,
        inter_list_delay=args.delay,
        sync_bq=not args.skip_bq,
        update_excel=args.update_excel,
        drive_item_id=args.drive_item_id,
        user_email=args.user_email,
        config_file=args.config_file,
    )


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    """Registers Vertex AI Search / Gemini Enterprise Datastore subcommands."""
    ds_parser = subparsers.add_parser(
        "sync-datastore",
        help="Extracts ClickUp lists to BigQuery and connects them to Gemini Enterprise Structured Data Store",
    )
    ds_parser.add_argument("--list-ids", type=str, help="ClickUp list IDs separated by comma")
    ds_parser.add_argument(
        "--delay",
        type=float,
        default=1.5,
        help="Pause in seconds between processing lists (default: 1.5s)",
    )
    ds_parser.add_argument(
        "--skip-bq",
        action="store_true",
        help="Skip BigQuery sync step and directly trigger Gemini Datastore import",
    )
    ds_parser.add_argument(
        "--update-excel",
        action="store_true",
        help="Updates task status and progress in Excel Online via CLICKUP ID",
    )
    ds_parser.add_argument("--drive-item-id", type=str, help="OneDrive item ID of the Excel file")
    ds_parser.add_argument(
        "--user-email", type=str, help="Microsoft 365 User Email owning the OneDrive file"
    )
    ds_parser.add_argument(
        "--config-file",
        type=str,
        help="Path to JSON/TXT file containing list_id to drive_item_id mappings",
    )
    ds_parser.set_defaults(handler=_handle_sync_datastore)
