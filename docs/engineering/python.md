# Python

Applies from M1. General principles: [standards](standards.md).

## Toolchain

| Tool | Use |
|---|---|
| Python 3.13+ | Runtime |
| uv | Env, dependencies, lockfile (`uv.lock` committed), running tools (`uv run …`) |
| Ruff | Lint + format. CI fails on violations |
| mypy | Type checking, strict on project code. CI fails on errors |
| pytest | Tests. See [testing](testing.md) |

Exact Ruff rule set and mypy flags are configured in `pyproject.toml` in M1.

## Prefer

- Type hints on every function signature.
- `pathlib.Path` over string paths.
- Small, cohesive modules named for what they do (`psa_cpi.py`, not `helpers.py`).
- Pure functions for parsing and validation. Push I/O to the edges.
- Explicit dependencies passed as arguments (an `httpx.Client`, a DB connection) so tests can inject fakes.
- **Pydantic** at boundaries: settings (`pydantic-settings`, from env vars) and external payload contracts. Plain dataclasses or dicts inside.
- **Polars** only for real tabular reshaping (wide spreadsheets, pivots). A list of dicts is fine for a few thousand rows of JSON.
- `logging` with structured context (see [observability](observability.md)); no `print` in pipeline code.
- Timezone-aware `datetime` in UTC for all timestamps we generate.

## Avoid

- Wildcard imports.
- `except Exception: pass` or any broad catch that doesn't re-raise or fail the run.
- Inheritance where a function or composition works.
- Giant classes and modules. A split is due when a file stops fitting in your head.
- Dataframes as a default data structure.
- Mutable default arguments and module-level mutable state.

## Layout

`src/` layout, one package `phcol`, organized into responsibility subpackages (`core`, `db`, `psa`,
`pipeline`). Tests are split into `unit/`, `integration/`, and `support/`. The full tree and the placement
rules live in [AGENTS.md](../../AGENTS.md#repository-structure). CLI entry point `phcol`
(`phcol.cli:main`). SQL migrations ship inside the package (`phcol/db/sql/NNN_name.sql`). Ruff and
mypy (strict) config live in `pyproject.toml`.
