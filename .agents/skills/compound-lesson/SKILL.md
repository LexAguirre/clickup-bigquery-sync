---
name: compound-lesson
description: >-
  Captures lessons learned after fixing a bug, hitting an external API gotcha, or finishing a complex task,
  converting them into deterministic repository artifacts while pruning AGENTS.md against context bloat.
  Use this skill when the user asks to record a lesson, run a retrospective, or compound engineering knowledge.
---

# Compound Lesson & Context Pruning Workflow

Follow these steps whenever closing a non-trivial bug fix, API surprise, or architectural change.

## Step 1: Classify the Lesson (Lowest Deterministic Layer Wins)

Inspect what went wrong or what took multiple attempts, and pick **one** primary artifact target from top to bottom:

1. **Recurrent bug, edge case, or conversion formula** (dates, hours, status maps, sanitizers, pricing)
   ➔ Add or extend a unit test in [tests/test_invariants.py](../../../tests/test_invariants.py) (or a domain test file under `tests/`).
2. **Rule that MUST NEVER fail** (layer imports, file line budgets, dangerous CLI commands, secret files)
   ➔ Encode it in [scripts/check_architecture.py](../../../scripts/check_architecture.py) (runs in `pre-commit`) and, if tool-execution related, in [scripts/agy_pre_command_guard.py](../../../scripts/agy_pre_command_guard.py) / [.agents/hooks.json](../../hooks.json).
3. **Domain API nuance or style convention a linter cannot check**
   ➔ Add a concise bullet to the matching conditional rule in `.agents/rules/*.md` (`trigger: model_decision`), or create a new flat `.agents/rules/<domain>.md` file with valid YAML frontmatter (`trigger` + `description`). Only add to [AGENTS.md](../../../AGENTS.md) if it applies to **every** task across the entire repo.
4. **Repeatable multi-step operational procedure**
   ➔ Create or update `.agents/skills/<skill-name>/SKILL.md` and index it in `AGENTS.md`.
5. **High-cost architectural decision or external platform trade-off**
   ➔ Copy [docs/adr/000-template.md](../../../docs/adr/000-template.md) to `docs/adr/NNN-<slug>.md` and index it in `AGENTS.md`.

## Step 2: Inflation Control & Pruning (Mandatory Gate)

Before finishing, audit [AGENTS.md](../../../AGENTS.md) and `.agents/rules/*.md`:

1. **Promote prose to code:** Check if any existing bullet in `AGENTS.md` or `.agents/rules/*.md` can now be enforced by `pytest`, `ruff`, or `scripts/check_architecture.py`. If promoted, delete or shorten the prose rule.
2. **Deduplicate & resolve conflicts:** Ensure the new rule does not contradict or repeat existing bullets across `AGENTS.md`, `.agents/rules/*.md`, or `README.md`. Keep `CLAUDE.md` strictly as `@AGENTS.md`.
3. **Enforce strict line budget:** `AGENTS.md` MUST stay **≤120 lines** (target 80–105 lines). If adding an index entry pushes it near the cap, move domain-specific details into `.agents/rules/`.

## Step 3: Validate Deterministically

Run all three verification commands and confirm exit code `0`:

```bash
.venv/bin/pytest
.venv/bin/python scripts/check_architecture.py
.venv/bin/pre-commit run --all-files
```
