# ADR NNN: <Short Decision Title>

- **Status:** Proposed | Accepted | Superseded by ADR-XXX
- **Date:** YYYY-MM-DD

## Context
What operational pain, technical constraint, external API behavior, or failure mode forced this decision? Keep to 3-6 factual bullets or 1 short paragraph.

## Decision
What concrete architecture, library, or invariant did we choose, and why over the alternatives?

## Consequences & Agent Boundaries
- **Positive:** What becomes simpler, safer, or faster?
- **Trade-offs:** What limitations or operational costs do we accept?
- **Hard Boundaries for Agents:**
  - Explicit "MUST / MUST NOT" constraints agents must respect when modifying affected modules (promote enforceable ones to `tests/` or `scripts/check_architecture.py`).
