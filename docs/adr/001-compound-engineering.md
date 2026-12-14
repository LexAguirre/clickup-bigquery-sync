# ADR 001: Compound Engineering & Multi-Agent Customization Architecture

- **Status:** Accepted
- **Date:** 2026-12-14

## Context
`clickup-bigquery-sync` integrates four live external platforms (ClickUp API v2, Microsoft Graph Excel Online, Google BigQuery/GCS/Discovery Engine, and Gemini AI). Early iterations suffered from subtle cross-system bugs:
- Timezone shifts (`00:00` local vs. UTC shifting ClickUp dates by -1 day in `UTC-6`).
- Excel Online row indexing offsets (`header=1` requiring `excel_row = df_index + 3`).
- BigQuery DML failures (`400 BadRequest`) when running `UPDATE`/`DELETE` on rows inside the 30-90 min `insert_rows_json` streaming buffer.
- Risk of agents running live mutating sync commands or bloating `main.py` during feature additions.

Relying on chat memory loses these lessons across sessions and across different coding agents.

## Decision
Adopt a **Compound Engineering** architecture optimized for Google Antigravity's native customization discovery while remaining 100% portable to Claude Code, Cursor, Codex, and GitHub Copilot:

1. **Single Root Source of Truth (`AGENTS.md` ≤120 lines + `@AGENTS.md` in `CLAUDE.md`):** Holds only universal commands, architecture map, safety gates, and the routing table.
2. **Progressive Disclosure in `.agents/`:**
   - Domain-specific invariants live in `.agents/rules/*.md` with `trigger: model_decision` so they only consume tokens when relevant.
   - Multi-step workflows (`compound-lesson`, `new-cli-process`) live in `.agents/skills/*/SKILL.md`.
3. **Dual-Surface Deterministic Guardrails:**
   - **Git / CI surface (`.pre-commit-config.yaml`):** Runs file hygiene, `ruff-check`, `ruff-format`, `scripts/check_architecture.py`, and `pytest` regardless of which agent or IDE authored the change.
   - **Antigravity runtime surface (`.agents/hooks.json`):** `PreToolUse` gates live mutating CLI commands (`decision: "ask"`) and secret leaks (`decision: "deny"`), while `PostToolUse` runs instant formatting and architecture validation on edited Python files.

## Consequences & Agent Boundaries
- **Positive:** Every bug fix compounds into permanent regression tests or static checks; context window stays lean via progressive disclosure.
- **Trade-offs:** Adding new domain modules requires maintaining clean downward layer imports and keeping `AGENTS.md` under 120 lines.
- **Hard Boundaries for Agents:**
  - **MUST** route new lessons to the lowest deterministic layer (`pytest` > `scripts/` + hook > `.agents/rules/` > `.agents/skills/` > `docs/adr/`).
  - **MUST NOT** duplicate `AGENTS.md` prose inside `CLAUDE.md`, `README.md`, or skills.
  - **MUST** prune or promote older prose rules whenever `AGENTS.md` approaches 120 lines.
