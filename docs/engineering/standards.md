# Engineering Standards

General rules for all code. Language specifics: [python](python.md), [sql-dbt](sql-dbt.md).

## Priorities (in order, when they conflict)

1. **Correctness**
2. **Data integrity**
3. **Simplicity**
4. **Maintainability**
5. **Observability**
6. **Security**. It is never traded away in practice. The ordering governs design effort, not whether to skip safeguards.
7. **Performance**. The data is small, so optimize only against a measured problem.

## Principles

- **KISS / YAGNI:** build for the current milestone. "We might need it in M6" is not a reason.
- **DRY where meaningful:** duplicate twice, abstract on the third real occurrence. Two datasets with similar code is not yet a framework.
- **Separation of concerns:** network, parsing, validation, and persistence are separate functions (see [ingestion](../pipelines/ingestion.md#shape)).
- **Explicit interfaces:** typed function signatures, explicit parameters, no hidden globals.
- **Prefer the smallest correct implementation.** Stdlib, then an existing dependency, then new code, then a new dependency.

## Avoid

- Premature abstraction (base classes for one implementation, plugin systems for two sources)
- Design patterns without a problem they solve
- Speculative frameworks ("generic ingestion engine")
- Giant `utils.py` modules
- Hidden side effects (functions that look pure but write files or DB rows)
- Global mutable state
- Wrappers that only rename a library call

## Dependencies

Each new dependency needs a one-line reason in the PR/commit. Prefer well-maintained, widely used
packages. See [security](security.md#dependency-hygiene).
