# Testing

Test behavior, not implementation details. A refactor that keeps behavior should not break tests.

## Levels

| Level | Tests | Tools | Touches network/DB? |
|---|---|---|---|
| Unit | Parsing, validation, key/hash computation, period math | pytest | No |
| Contract/source | Real saved payloads (`tests/fixtures/`) pass the contract; mutated payloads fail correctly | pytest | No |
| Integration | Load into a real PostgreSQL: constraints, transactions, idempotency | pytest + Docker Postgres | DB yes, network no |
| dbt | Data tests on models, source freshness | dbt | DB |
| End-to-end | CLI run against fixtures (mocked HTTP) → raw → dbt → marts | pytest + dbt | DB, mocked network |

**No live source calls in CI.** A separate, manually run smoke check against the real source is
allowed for verification (it detects source drift, so it isn't a regression test).

Fixtures are real payloads captured during source verification. Trim them only if they are large,
and document that they were trimmed. Never hand-write a "realistic" fixture as if it were a verified source shape.

## Required scenarios (per dataset, as applicable)

| Scenario | Expected |
|---|---|
| Valid response | Loaded; counts correct |
| Malformed response (bad JSON/CSV, HTML error page) | Validation failure; nothing loaded |
| Empty response | Fail (or explicit no-op if an empty period is legitimate, and documented) |
| Missing required field | Fail with field name in message |
| Unexpected field | Warning; load proceeds |
| Timeout | Retried up to limit, then fail |
| Temporary server failure (503) | Retried, then succeed or fail |
| Permanent error (404) | No retry; fail |
| Duplicate ingestion (same payload twice) | Zero new rows on second run |
| Revision (same key, new value) | New version row; staging picks latest |
| Database failure mid-load | Rollback; nothing partially visible; rerun succeeds |
| Partial execution (crash after preserve, before load) | Rerun completes correctly |
| Schema change | Contract failure with a clear message |
| Backfill over a range | All periods loaded; overlapping backfill creates no duplicates |

## Rules

- Never delete or weaken a failing test to make CI green. Fix the code or update the contract deliberately.
- A bug fix comes with a regression test that failed before the fix.
