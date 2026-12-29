"""
CLI command definitions and handlers for Forgejo repository discovery, Issue creation,
and 7-stage Gitflow synchronization back into ClickUp.
"""

import argparse

from modules.config import parse_list_ids_arg
from modules.forgejo.service import (
    list_forgejo_repos_service,
    sync_clickup_to_forgejo_service,
    sync_forgejo_to_clickup_service,
)


def _handle_list_forgejo_repos(args: argparse.Namespace) -> None:
    list_forgejo_repos_service(
        query=args.query,
        org=args.org,
        assign_list_id=args.assign_list_id,
        repos_arg=args.repos,
        config_file=args.config_file,
    )


def _handle_sync_clickup_to_forgejo(args: argparse.Namespace) -> None:
    list_ids = parse_list_ids_arg(args.list_ids, config_file=args.config_file)
    sync_clickup_to_forgejo_service(
        list_ids=list_ids,
        limit=args.limit,
        include_closed=args.include_closed,
        comment_clickup=not args.no_comment,
        config_file=args.config_file,
        dry_run=args.dry_run,
    )


def _handle_sync_forgejo_to_clickup(args: argparse.Namespace) -> None:
    list_ids = parse_list_ids_arg(args.list_ids, config_file=args.config_file)
    sync_forgejo_to_clickup_service(
        list_ids=list_ids,
        comment_clickup=not args.no_comment,
        config_file=args.config_file,
        dry_run=args.dry_run,
    )


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    """Registers Forgejo integration subcommands."""
    fg_parser = subparsers.add_parser(
        "list-forgejo-repos",
        help="Lists accessible Forgejo repositories and optionally links them into list_config.json",
    )
    fg_parser.add_argument("--query", type=str, help="Optional search keyword to filter repos")
    fg_parser.add_argument("--org", type=str, help="Optional Forgejo organization name")
    fg_parser.add_argument(
        "--assign-list-id",
        type=str,
        help="ClickUp list_id in list_config.json to associate with --repos",
    )
    fg_parser.add_argument(
        "--repos",
        type=str,
        help="Comma-separated Forgejo 'owner/repo' names to link with --assign-list-id",
    )
    fg_parser.add_argument(
        "--config-file",
        type=str,
        help="Path to list_config.json (default: list_config.json)",
    )
    fg_parser.set_defaults(handler=_handle_list_forgejo_repos)

    c2f_parser = subparsers.add_parser(
        "sync-clickup-to-forgejo",
        help="Creates Forgejo Issues from ClickUp tasks routed by Area/Tags (skips Design/PM tasks)",
    )
    c2f_parser.add_argument("--list-ids", type=str, help="Comma-separated ClickUp list IDs")
    c2f_parser.add_argument(
        "--limit",
        type=int,
        default=30,
        help="Maximum new Forgejo Issues to create per list (default: 30)",
    )
    c2f_parser.add_argument(
        "--include-closed",
        action="store_true",
        help="Also create Forgejo Issues for already closed/finalizado ClickUp tasks",
    )
    c2f_parser.add_argument(
        "--no-comment",
        action="store_true",
        help="Skip posting a ClickUp comment with the created Forgejo Issue link",
    )
    c2f_parser.add_argument("--config-file", type=str, help="Path to list_config.json")
    c2f_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview which Forgejo Issues would be created without mutating Forgejo or ClickUp",
    )
    c2f_parser.set_defaults(handler=_handle_sync_clickup_to_forgejo)

    f2c_parser = subparsers.add_parser(
        "sync-forgejo-to-clickup",
        help="Evaluates the 7-stage Forgejo Gitflow pipeline (branch -> dev -> QA -> prod) and updates ClickUp",
    )
    f2c_parser.add_argument("--list-ids", type=str, help="Comma-separated ClickUp list IDs")
    f2c_parser.add_argument(
        "--no-comment",
        action="store_true",
        help="Skip posting branch/PR promotion comments on ClickUp tasks",
    )
    f2c_parser.add_argument("--config-file", type=str, help="Path to list_config.json")
    f2c_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview 7-stage ClickUp status transitions without mutating ClickUp",
    )
    f2c_parser.set_defaults(handler=_handle_sync_forgejo_to_clickup)
