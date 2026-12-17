"""
Business logic for CRUD operations on Gemini AI process usage and cost metrics.
"""

from typing import Optional

from modules.config import get_gemini_model_pricing
from modules.error_messages import ERR_MISSING_LOG_ID
from modules.usage_logs.repository import UsageLogsRepository


def crud_usage_logs_service(
    action: str,
    log_id: Optional[str] = None,
    process_name: Optional[str] = None,
    model_name: Optional[str] = None,
    amount_of_calls: Optional[int] = None,
    context_tokens: Optional[int] = None,
    output_tokens: Optional[int] = None,
    total_tokens: Optional[int] = None,
    context_cost: Optional[float] = None,
    output_cost: Optional[float] = None,
    total_cost: Optional[float] = None,
    limit: int = 20,
) -> None:
    """Executes CREATE, READ, UPDATE, or DELETE operations on gemini_process_usage_logs."""
    repo = UsageLogsRepository()
    action = action.lower().strip()

    if action == "create":
        if not process_name:
            print("❌ '--process-name' is required for creating a log entry.")
            return
        model = model_name or "gemini-2.5-flash"
        calls = amount_of_calls if amount_of_calls is not None else 1
        c_tok = context_tokens if context_tokens is not None else 0
        o_tok = output_tokens if output_tokens is not None else 0
        t_tok = total_tokens if total_tokens is not None else (c_tok + o_tok)

        pricing = get_gemini_model_pricing(model)
        c_cost = (
            context_cost if context_cost is not None else ((c_tok / 1_000_000.0) * pricing["input"])
        )
        o_cost = (
            output_cost if output_cost is not None else ((o_tok / 1_000_000.0) * pricing["output"])
        )
        t_cost = total_cost if total_cost is not None else (c_cost + o_cost)

        new_id = repo.create(
            process_name=process_name,
            model_name=model,
            amount_of_calls=calls,
            context_tokens=c_tok,
            output_tokens=o_tok,
            total_tokens=t_tok,
            context_cost=c_cost,
            output_cost=o_cost,
            total_cost=t_cost,
        )
        print(f"✅ Record created successfully with log_id: '{new_id}'.")
        print(f"✨ Created record ID: {new_id}")

    elif action == "read":
        results = repo.read(log_id=log_id, process_name=process_name, limit=limit)
        if not results:
            print("🔍 No usage log records found matching the criteria.")
            return

        print(f"\n📊 --- BigQuery Process Usage Logs ({len(results)} record(s)) ---")
        for r in results:
            dt_str = str(r.get("date", "N/A"))
            print(f"🔹 LOG ID: {r.get('log_id')}")
            print(f"   ├─ Date: {dt_str}")
            print(f"   ├─ Process: {r.get('process_name')} | Model: {r.get('model_name')}")
            print(
                f"   ├─ Calls: {r.get('amount_of_calls')} | "
                f"Tokens (Prompt/Candidate/Total): {r.get('context_tokens')}/{r.get('output_tokens')}/{r.get('total_tokens')}"
            )
            print(
                f"   └─ Cost USD (Prompt/Candidate/Total): "
                f"${r.get('context_cost', 0.0):.6f} / ${r.get('output_cost', 0.0):.6f} / ${r.get('total_cost', 0.0):.6f}\n"
            )

    elif action == "update":
        if not log_id:
            print(f"❌ {ERR_MISSING_LOG_ID}")
            return
        updates = {}
        if process_name:
            updates["process_name"] = process_name
        if model_name:
            updates["model_name"] = model_name
        if amount_of_calls is not None:
            updates["amount_of_calls"] = amount_of_calls
        if context_tokens is not None:
            updates["context_tokens"] = context_tokens
        if output_tokens is not None:
            updates["output_tokens"] = output_tokens
        if total_tokens is not None:
            updates["total_tokens"] = total_tokens
        if context_cost is not None:
            updates["context_cost"] = context_cost
        if output_cost is not None:
            updates["output_cost"] = output_cost
        if total_cost is not None:
            updates["total_cost"] = total_cost

        if not updates:
            print("⚠️ No fields specified to update.")
            return

        success = repo.update(log_id=log_id, updates=updates)
        if success:
            print(f"✅ Record '{log_id}' updated successfully in BigQuery.")

    elif action == "delete":
        if not log_id:
            print(f"❌ {ERR_MISSING_LOG_ID}")
            return
        success = repo.delete(log_id=log_id)
        if success:
            print(f"✅ Record '{log_id}' deleted successfully from BigQuery.")

    elif action == "recalculate-costs":
        models = [model_name] if model_name else repo.get_distinct_models()
        if not models:
            print("🔍 No models found in BigQuery usage logs to recalculate.")
            return
        total_updated = 0
        for mdl in models:
            rates = get_gemini_model_pricing(mdl)
            affected = repo.recalculate_costs_for_model(
                model_name=mdl,
                input_rate_per_m=rates["input"],
                output_rate_per_m=rates["output"],
            )
            total_updated += affected
            print(
                f"   ✅ Model '{mdl}': recalculated {affected} record(s) "
                f"(Input: ${rates['input']}/1M, Output: ${rates['output']}/1M)."
            )
        print(f"✨ Finished cost recalculation. Total updated records: {total_updated}.")

    else:
        print(
            f"❌ Invalid action '{action}'. Choose from: create, read, update, delete, recalculate-costs."
        )


def calculate_per_ticket_averages(
    total_tokens: int, total_cost: float, total_calls: int
) -> tuple[float, float]:
    """Calculates real per-ticket (per-API-call) average tokens and USD cost."""
    if not total_calls or total_calls <= 0:
        return 0.0, 0.0
    return total_tokens / total_calls, total_cost / total_calls


def get_usage_stats_service(
    process_name: Optional[str] = None,
    model_name: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    group_by: str = "process",
) -> None:
    """Retrieves and prints formatted Gemini API token usage and cost statistics from BigQuery."""
    repo = UsageLogsRepository()
    stats = repo.get_stats(
        process_name=process_name,
        model_name=model_name,
        start_date=start_date,
        end_date=end_date,
        group_by=group_by,
    )
    summary = stats.get("summary", {})
    breakdown = stats.get("breakdown", [])

    total_records = summary.get("total_records", 0)
    if total_records == 0:
        print("🔍 No process usage records found matching the specified filters.")
        return

    print("\n📈 =========================================================")
    print("      GEMINI API USAGE & COST METRICS SUMMARY (BIGQUERY)     ")
    print("=========================================================")

    filters = []
    if process_name:
        filters.append(f"Process: '{process_name}'")
    if model_name:
        filters.append(f"Model: '{model_name}'")
    if start_date:
        filters.append(f"From: '{start_date}'")
    if end_date:
        filters.append(f"To: '{end_date}'")

    filter_str = " | ".join(filters) if filters else "All Time / All Processes"
    print(f"🎯 Applied Filters: {filter_str}\n")

    total_calls = summary.get("total_calls", 0)
    c_tok = summary.get("total_context_tokens", 0)
    o_tok = summary.get("total_output_tokens", 0)
    t_tok = summary.get("total_tokens", 0)
    c_cost = summary.get("total_context_cost", 0.0)
    o_cost = summary.get("total_output_cost", 0.0)
    t_cost = summary.get("total_cost", 0.0)
    fallback_tok, fallback_cost = calculate_per_ticket_averages(t_tok, t_cost, total_calls)
    avg_tok = summary.get("avg_tokens_per_call", fallback_tok)
    avg_cost = summary.get("avg_cost_per_call", fallback_cost)

    print("📊 GENERAL TOTALS:")
    print(f"   ├─ 📁 Total Executions / Logs: {total_records:,}")
    print(f"   ├─ 📞 Total API Calls:         {total_calls:,}")
    print(f"   ├─ 🔤 Total Tokens:            {t_tok:,}")
    print(f"   │    ├─ Prompt / Context:     {c_tok:,}")
    print(f"   │    └─ Candidate / Output:   {o_tok:,}")
    print(f"   ├─ 💵 Total Estimated Cost:    ${t_cost:,.6f} USD")
    print(f"   │    ├─ Prompt Cost:          ${c_cost:,.6f} USD")
    print(f"   │    └─ Output Cost:          ${o_cost:,.6f} USD")
    print(f"   ├─ ⚡ Avg Tokens / Ticket:     {avg_tok:,.2f}")
    print(f"   └─ 💰 Avg Cost / Ticket:       ${avg_cost:,.6f} USD\n")

    if breakdown:
        group_label = group_by.capitalize() if group_by else "Group"
        print(f"📋 BREAKDOWN BY {group_label.upper()}:")
        print(
            f"{'Key':<32} | {'Records':<7} | {'Calls':<7} | {'Total Tokens':<13} | {'Total Cost':<12} | {'Avg/Ticket':<12}"
        )
        print("-" * 98)
        for row in breakdown:
            key = str(row.get("group_key", "N/A"))[:31]
            recs = row.get("total_records", 0)
            calls = row.get("total_calls", 0)
            toks = row.get("total_tokens", 0)
            cost = row.get("total_cost", 0.0)
            _, row_avg_cost = calculate_per_ticket_averages(toks, cost, calls)
            avg_ticket_cost = row.get("avg_cost_per_call", row_avg_cost)
            print(
                f"{key:<32} | {recs:<7} | {calls:<7} | {toks:<13,} | ${cost:<11.6f} | ${avg_ticket_cost:<11.6f}"
            )
        print("-" * 98 + "\n")
