# Idempotency

Running the same logical ingestion more than once MUST NOT create unintended duplicate business records.

## Every pipeline documents

| Item | PSA CPI (proposed from M1A evidence, see [psa.md](../data/sources/psa.md#grain-and-identity)) |
|---|---|
| Dataset grain | one value per source table × geography × commodity × year × period |
| Business key | `(source_table_id, geography_name, commodity_code, ref_year, ref_period)` |
| Duplicate strategy | Compare with the **current version** numerically: equal → no new version; different → new version |
| DB uniqueness | One current version per business key (partial unique index), one version per key per run |
| Rerun behavior | Unchanged source → zero new versions; the run and payload are still recorded as events |
| Replay behavior | Loading from a preserved payload goes through the same compare-and-version code |

## Five things that look like "duplicates" but aren't the same

| # | Situation | Recognized by | Outcome |
|---|---|---|---|
| 1 | Duplicate API response (same bytes again) | payload SHA-256 | New payload file + run recorded; observations unchanged |
| 2 | Duplicate ingestion attempt (rerun, overlapping backfill) | same values vs current version | No new versions |
| 3 | Source revision of a recent period | value ≠ current version | New version, previous one superseded |
| 4 | Historical revision (old period, or rebuilt geography) | same as 3, any period | Same as 3. No "old month = immutable" assumption |
| 5 | Ingestion event | `run_id` | Always a new run row, even when nothing changed |

## Why not `content_hash = version` (the M0 idea)

`ON CONFLICT (key, value_hash) DO NOTHING` fails three ways against observed PSA behavior:

- **A → B → A:** the second A collides with the first A's row, so the source returning to A is lost and "latest" stays B.
- **Formatting drift:** PSA pads the same number to 12 or 13 decimals in different tables (`"97.200000000000"` vs `"97.2000000000000"`). A hash of the raw string would record false revisions. Comparison must be **numeric** (`Decimal`).
- **No source version exists:** PSA has no per-cell revision timestamp, version, or release id. The only signal is the table-level `LAST-UPDATED`. So "version" can only mean *the run in which we first observed this value*.

Hashes remain useful for **payload identity** (skip-able duplicate responses) and cheap change detection. They don't define revision semantics.

## Pattern for `raw` ([ADR-003](../decisions/003-revision-idempotency-strategy.md))

Compare against the **current** version only, not against any past version:

```text
for each observation in the validated snapshot:
    current = version where business key matches and superseded_by_run_id is null
    if current is none:                 insert version (first_seen_run_id = run)
    elif numeric value/status equal:    nothing (optionally bump last_seen_run_id)
    else:                               set current.superseded_by_run_id = run; insert new version
```

- A → A: no change. A → B: 2 versions. A → B → A: 3 versions, current = A. All correct.
- Enforced in PostgreSQL: `UNIQUE (business key) WHERE superseded_by_run_id IS NULL` (one current version), plus `UNIQUE (business key, first_seen_run_id)` (a run can't create two versions of one key).
- Keys that disappear from a later snapshot are **not** deleted or superseded automatically. The contract fails when in-scope labels vanish (see [psa.md contract](../data/sources/psa.md#source-contract-proposed-from-observed-responses)).
- If an existing available CPI value becomes `..`, the current version remains current and the cell is quarantined as `value_disappeared`.
- Staging reads current versions. History stays queryable for "as first published" analysis.

## Transactions

A run's load happens inside **one transaction**: valid records, quarantined records, and the
run-metadata row commit together or not at all. A crash mid-load leaves nothing to clean up.

## Rules

- The database enforces uniqueness. Application-side dedup alone is not enough.
- Never generate business keys from load time or row order.
- `run_id` identifies a run, never a record.
