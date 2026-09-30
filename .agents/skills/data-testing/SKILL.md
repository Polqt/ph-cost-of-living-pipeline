---
name: data-testing
description: "Plan or write tests for data pipelines, contracts, database loads, dbt models, and recovery. Use when adding data behavior, debugging pipeline regressions, or reviewing test coverage."
---

# Data testing

Prove data behavior at the seam where users observe it; avoid tests coupled to private implementation details.

## Workflow

1. Read `AGENTS.md`, `docs/engineering/testing.md`, `docs/engineering/python.md`, and the existing tests, fixtures, fakes, and CI configuration for the affected behavior.
2. Choose the smallest suitable layer:
   - Pure parsing, range, and contract behavior: unit tests with byte-exact source fixtures.
   - Database invariants, transactions, idempotency, revisions, and replay: integration tests against PostgreSQL with network faked.
   - dbt semantics: schema and singular tests on model outputs.
   - Real-source drift: a separately marked, opt-in smoke test; keep it out of ordinary runs and CI.
3. Assert observable outcomes: rows and versions, quarantine evidence, manifests and hashes, run status, request/retry counts, and CLI exit behavior as appropriate.
4. Cover success, invalid or incomplete payloads, retries and permanent errors, duplicates and revisions, partial failure, rollback, replay, and overlapping backfills when relevant.
5. Reuse existing fixtures and test seams. Keep fake source behavior independent enough to catch production parser assumptions. Do not hand-write a fixture as if it were real source evidence.
6. Run the narrow test first, then the applicable full suite and checks. Report skipped tests and required external services clearly.

## Done

Each changed behavior has at least one regression test at the appropriate boundary, relevant failure paths are covered, and tests pass in the documented environment. Do not weaken or delete a failing test to get a green run.
