"""
CLI command definitions and handlers for Gemini AI usage statistics CRUD in BigQuery.
"""

import argparse

from modules.usage_logs.service import crud_usage_logs_service, get_usage_stats_service


def _handle_crud_usage_logs(args: argparse.Namespace) -> None:
    crud_usage_logs_service(
        action=args.action,
        log_id=args.log_id,
        process_name=args.process_name,
        model_name=args.model_name,
        amount_of_calls=args.amount_of_calls,
        context_tokens=args.context_tokens,
        output_tokens=args.output_tokens,
        total_tokens=args.total_tokens,
        context_cost=args.context_cost,
        output_cost=args.output_cost,
        total_cost=args.total_cost,
        limit=args.limit,
    )


def _handle_usage_stats(args: argparse.Namespace) -> None:
    get_usage_stats_service(
        process_name=args.process_name,
        model_name=args.model_name,
        start_date=args.start_date,
        end_date=args.end_date,
        group_by=args.group_by,
    )


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    """Registers usage logs CRUD subcommand."""
    crud_parser = subparsers.add_parser(
        "crud-usage-logs",
        help="CRUD operations for BigQuery process statistics table (gemini_process_usage_logs)",
    )
    crud_parser.add_argument(
        "--action",
        type=str,
        required=True,
        choices=["create", "read", "update", "delete", "recalculate-costs"],
        help="CRUD action to perform (use recalculate-costs to refresh historical USD costs)",
    )
    crud_parser.add_argument(
        "--log-id",
        type=str,
        help="Record UUID in BigQuery (required for update and delete, optional filter for read)",
    )
    crud_parser.add_argument(
        "--process-name",
        type=str,
        help="Process name (e.g. create-tasks-from-excel, update-tasks-from-excel)",
    )
    crud_parser.add_argument(
        "--model-name", type=str, help="Gemini Model name (e.g. gemini-2.5-flash)"
    )
    crud_parser.add_argument(
        "--calls", type=int, dest="amount_of_calls", help="Amount of API calls executed"
    )
    crud_parser.add_argument("--context-tokens", type=int, help="Number of prompt/context tokens")
    crud_parser.add_argument("--output-tokens", type=int, help="Number of candidate/output tokens")
    crud_parser.add_argument("--total-tokens", type=int, help="Total tokens")
    crud_parser.add_argument("--context-cost", type=float, help="Context cost in USD")
    crud_parser.add_argument("--output-cost", type=float, help="Output cost in USD")
    crud_parser.add_argument("--total-cost", type=float, help="Total cost in USD")
    crud_parser.add_argument(
        "--limit", type=int, default=20, help="Max records to fetch for read action (default: 20)"
    )
    crud_parser.set_defaults(handler=_handle_crud_usage_logs)

    # USAGE STATS COMMAND
    stats_parser = subparsers.add_parser(
        "usage-stats",
        help="Query aggregated token usage & cost statistics from BigQuery (gemini_process_usage_logs)",
    )
    stats_parser.add_argument(
        "--process-name",
        type=str,
        help="Filter stats by process name",
    )
    stats_parser.add_argument(
        "--model-name",
        type=str,
        help="Filter stats by Gemini model name",
    )
    stats_parser.add_argument(
        "--start-date",
        type=str,
        help="Filter stats on or after date (YYYY-MM-DD or ISO timestamp)",
    )
    stats_parser.add_argument(
        "--end-date",
        type=str,
        help="Filter stats on or before date (YYYY-MM-DD or ISO timestamp)",
    )
    stats_parser.add_argument(
        "--group-by",
        type=str,
        choices=["process", "model", "day", "none"],
        default="process",
        help="Group breakdown by 'process', 'model', 'day', or 'none' (default: process)",
    )
    stats_parser.set_defaults(handler=_handle_usage_stats)
