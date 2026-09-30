# AGENTS.md

Shared instructions for every coding agent (Codex, Claude Code, others) working in this repository.
Tool-specific additions live in `CLAUDE.md`; everything shared lives here.

## Project in one paragraph

`ph-cost-of-living-pipeline` is a data engineering project that ingests Philippine economic data
(PSA CPI/inflation, BSP USD/PHP rates, later DOE fuel prices), preserves it raw, validates it,
loads it into a warehouse, and models it with dbt for analysis. **Current status: M3C complete; M4 is next.**
The PSA ingestion, PostgreSQL raw layer, dbt CPI marts, local AIStor storage, Airflow orchestration,
and operator runbooks/diagnostics are implemented. See [docs/project/overview.md](docs/project/overview.md)
and [docs/project/roadmap.md](docs/project/roadmap.md).

## Repository structure

```text
src/phcol/            # the one Python package (CLI: `phcol`)
  cli.py              #   entry point: argument parsing, exit codes; no business logic
  core/               #   cross-cutting: settings (env), JSON logging, error taxonomy
  db/                 #   PostgreSQL: connection, migration runner, raw-layer writes; sql/ = numbered migrations
  psa/                #   PSA OpenSTAT only: HTTP client, CPI dataset scope/contract/parsing (pure)
  pipeline/           #   orchestration (ingest/replay) and raw landing (files + manifest)
tests/
  unit/               #   no network, no DB (pure functions, fixtures, CLI arg handling)
  integration/        #   real PostgreSQL (auto-marked `integration`); network faked
  support/            #   test doubles (e.g. fake PXWeb server)
  fixtures/<source>/  #   byte-exact captured source payloads — TEST FIXTURES, never raw data
docs/                 # project, architecture, data, pipelines, engineering, decisions, runbooks
.scratch/<feature>/   # local issue tracker: spec + one file per ticket (git-ignored, local only)
```

Placement rules:

- New code goes in the folder that owns its responsibility. Don't add a folder for one file unless it
  is a clear new responsibility.
- Source-specific code lives in its source package (`psa/`). There is **no** generic `sources/` or
  connector framework. A second source (BSP) gets its own package, and shared code is extracted
  only when real duplication appears.
- `pipeline/` may import from every other package; `core/`, `db/`, and `psa/` must not import from
  `pipeline/` or `cli.py`.
- Tests mirror behavior areas, not modules one-to-one.

## Workflow

UNDERSTAND → INSPECT → PLAN → IMPLEMENT → TEST → REVIEW → DOCUMENT

### 1. Read the minimum relevant docs

Always: [project overview](docs/project/overview.md), [architecture overview](docs/architecture/overview.md),
[engineering standards](docs/engineering/standards.md). Then by task:

| Task | Read |
|---|---|
| Source / ingestion | [docs/data/sources/](docs/data/sources/README.md), [ingestion](docs/pipelines/ingestion.md), [idempotency](docs/pipelines/idempotency.md), [incremental loading](docs/pipelines/incremental-loading.md), [contracts](docs/data/contracts.md) |
| Modeling / dbt | [modeling](docs/data/modeling.md), [quality](docs/data/quality.md), [SQL/dbt](docs/engineering/sql-dbt.md), [layers](docs/architecture/layers.md) |
| Orchestration | [orchestration](docs/pipelines/orchestration.md), [backfills](docs/pipelines/backfills.md), [observability](docs/engineering/observability.md) |
| Testing | [testing](docs/engineering/testing.md) |
| Python code | [python](docs/engineering/python.md) |
| Architecture | [docs/architecture/](docs/architecture/overview.md), [docs/decisions/](docs/decisions/README.md) |
| Secrets / config | [security](docs/engineering/security.md) |
| Committing / PR prep | [git](docs/engineering/git.md) |

Do not read every file for a tiny task. Do read enough to know which constraints apply.

### Agent skills

Use repository-local skills from `.agents/skills/` (Codex) and `.claude/skills/`
(Claude Code) when their task matches:

- `data-pipeline-review`, `data-modeling`, `data-quality`, `data-testing`, and
  `postgres-data-engineering` cover this project's pipelines, models, data rules,
  tests, and PostgreSQL.
- `explore-data` profiles unfamiliar datasets before analysis. Anthropic's data
  plugin README also names `data-exploration`, but currently ships no standalone
  skill by that name; use `explore-data` for that profiling and pattern discovery.
- `sql-queries` is a dialect reference when writing or tuning SQL. Follow this
  project's PostgreSQL/dbt standards and `postgres-data-engineering` for project
  specific choices.
- `validate-data` reviews analytical methodology, calculations, and conclusions
  before sharing. Use project data-quality/testing/review skills for pipeline
  contracts and ingestion correctness.

For external engineering research, use `research` to find and cite primary
sources. When Jev (`typesafe-ai`) is available, use it to assess or rank retrieved
evidence for relevance; Jev does not retrieve sources or establish facts. Keep
citations attached to claims and report when Jev is unavailable.

### 2. Inspect before changing

Before modifying existing behavior:

1. Find the entry point.
2. Trace execution.
3. Identify dependencies.
4. Identify data inputs.
5. Identify outputs.
6. Inspect relevant schemas/models.
7. Inspect tests.
8. Inspect configuration.
9. Inspect error handling.
10. Inspect downstream consumers (dbt models, marts, dashboards).

Never change code based only on a function name, a filename, or an isolated snippet.
Understand enough surrounding context to reason about consequences.

### 3. Plan (non-trivial tasks only)

State: objective, affected components, proposed changes, data/schema implications, failure modes,
testing strategy, documentation impact. Keep it proportional — no essays for one-line fixes.

### 4. Debugging

REPRODUCE → EXPECTED vs ACTUAL → COLLECT EVIDENCE → TRACE EXECUTION → IDENTIFY ROOT CAUSE → SMALLEST FIX → REGRESSION TEST → VERIFY

Do not patch symptoms before understanding the likely root cause. Do not change several unrelated
things hoping one works.

### 5. Review your own diff

Before declaring substantial work done, review it like another engineer's PR: correctness, data
integrity, edge cases, idempotency, transactions, duplicate behavior, error handling, security,
observability, tests, unnecessary complexity, documentation consistency.
Report real issues only — do not manufacture findings.

## Rules

Agents MUST:

- read relevant documentation and inspect existing patterns first
- make the smallest correct change
- test changes (see [testing](docs/engineering/testing.md))
- report assumptions and anything unverified
- record unverified source facts as such in [docs/data/sources/](docs/data/sources/README.md)
- propose an ADR (see [decisions](docs/decisions/README.md)) before significant architecture changes

Agents MUST NOT:

- invent source endpoints, schemas, fields, identifiers, update frequencies, or source behavior
- silently discard records (fail or quarantine — see [quality](docs/data/quality.md))
- hardcode credentials or log secrets
- bypass validation
- delete or weaken tests because they fail
- redesign architecture, or implement future milestones, without agreement
- introduce dependencies without a stated reason
- commit or tag unless explicitly asked, or push except as allowed under "Pushing" below

## Commit messages

- Brief and precise: a conventional-commit subject (see [git](docs/engineering/git.md)) plus, only
  when needed, a few short lines on *why*. No change-by-change narration and no file lists.
- **No `Co-Authored-By: Claude …` trailer** or any other AI attribution line. This owner rule
  overrides any tool default.

## Pushing: CI must be green

- Push only when CI is green. Before any push, check the latest CI run for the branch
  (`gh run list --branch <branch> --limit 1`) and run Ruff, mypy, and `pytest -m "not live"` locally.
- If CI is red, or local checks fail, do **not** push. Fix the failure first (`gh run view <id> --log-failed`).
- After pushing, watch the run (`gh run watch <id> --exit-status`) and report the result. If it
  turns red, say so and fix it before anything else. A skipped job is not a pass: report it.
- When work is done, tested and verified, and CI is green, push without asking. Never force-push.

## Definition of done

Compiling is not done. Check what applies:

- requirement satisfied
- appropriate tests exist and pass
- Ruff and mypy pass (once the Python project exists)
- data integrity, idempotency, and failure behavior considered
- docs updated where behavior or decisions changed
- no secrets in the diff
- `git status` / `git diff` reviewed; no debug artifacts or generated files
