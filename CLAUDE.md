# CLAUDE.md

@AGENTS.md

`AGENTS.md` (imported above) holds the shared rules: reading map, codebase-inspection rules,
debugging workflow, must/must-not list, definition of done. This file adds only how Claude works.

## Working loop

UNDERSTAND → READ DOCS → INSPECT CODE → TRACE DATA/CODE FLOW → PLAN → IMPLEMENT → TEST → REVIEW DIFF → UPDATE DOCS

Before coding:

1. Read this file and `AGENTS.md`.
2. Read `docs/project/overview.md`.
3. Read `docs/architecture/overview.md`.
4. Read `docs/engineering/standards.md`.
5. Read task-specific documentation (table in `AGENTS.md`).
6. Inspect existing implementation.
7. Inspect existing tests.
8. Check relevant configuration.
9. Identify assumptions — say them out loud before relying on them.

Read the minimum relevant context for tiny tasks; never skip the architectural constraints.

## Collaboration style

The owner wants to understand significant decisions. For those: state the problem, constraints,
options, trade-offs, and a recommendation — then wait for agreement and record it as an ADR in
`docs/decisions/`. Do not start the next milestone unprompted.

Challenge the documented design when there is a concrete engineering reason. Do not agree by default.

## Agent skills

### Issue tracker

Issues live as local markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default canonical labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: glossary in `docs/project/glossary.md`, decisions in `docs/decisions/`. See `docs/agents/domain.md`.
