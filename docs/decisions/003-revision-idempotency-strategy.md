# ADR-003: Revision, deduplication, and idempotency strategy

## Status

Proposed (2026-09-28). The owner accepts it on review.

## Context

Reruns, overlapping backfills, and scheduled runs must not create duplicate business records, and
source revisions must be captured without losing history
([requirements](../project/requirements.md), [idempotency](../pipelines/idempotency.md)).

M1A evidence ([psa.md](../data/sources/psa.md)):

- PSA provides **no per-cell version, revision timestamp, or release id**. Only a table-level
  `updated` stamp exists, and it doesn't say which cells changed.
- **Positional codes are not identities:** 61 of 118 shared geographies have different codes across
  tables, and Year codes differ per table.
- **The same label can mean different things:** Region VI, Jan 2023 is 124.1 in the old-geo-code table
  and 120.3 in the new one, because NIR was carved out.
- **The same number arrives with different padding** (`"97.200000000000"` vs `"97.2000000000000"`).

Four concepts must stay separate:

| Concept | Identified by |
|---|---|
| Business identity | `(source_table_id, geography_name, commodity_code, ref_year, ref_period)` |
| Source record version | business identity + the run that first observed that value |
| Ingestion event | `run_id` (`raw.ingestion_run`) |
| Raw payload identity | sha256 of landed bytes (`raw.source_payload`) |

Why each business-key part is included:
- `source_table_id` fixes the base year and the geo-code vintage (the Region VI evidence).
- The geography *name* and commodity *code* come from labels, because codes shift.
- Year and period come from labels, and `Ave` is its own period.

## Options Considered

1. **Content hash as version** (`ON CONFLICT (key, value_hash) DO NOTHING`). Rejected:
   - A→B→A: the second A collides with the first, so the return to A is lost and B stays "latest".
   - Hashing raw strings turns padding drift into false revisions.
2. **Upsert and overwrite.** Loses history, so revisions become invisible.
3. **Full append per run** (every run inserts every cell). Trivially correct, but grows by the full
   scope every run, and "what changed" must be recomputed downstream.
4. **Compare with the current version only (versioned rows).** A new version is created only when a
   cell's status or numeric value differs from its *current* version.

## Decision

Option 4. In one transaction per run (T1), under a per-dataset advisory lock:

1. Supersede current versions whose `value_status` differs, or whose value is numerically different
   (`IS NOT DISTINCT FROM` on `numeric`, which ignores padding).
2. Bump `last_seen_run_id` on unchanged current versions.
3. Insert new keys and changed keys as new current versions (`first_seen_run_id` = this run).

The PostgreSQL schema enforces:
- a partial unique index: one current version per business key
- `UNIQUE (business key, first_seen_run_id)`
- `CHECK ((value_status = 'available') = (value IS NOT NULL))`
- `CHECK (value > 0)`

Outcomes: A→A no new version; A→B two versions; A→B→A three versions with A current; `..`→value a new
version. Keys absent from a snapshot are untouched. A previously available value that becomes `..` is to be
quarantined rather than versioned (planned: ticket 08; until then it is recorded as a version).

## Consequences

- Reruns and overlapping backfills are naturally idempotent, and history stays queryable.
- "Version" means *when we first observed it*, not when PSA changed it. This is a limitation of the
  source, and it is documented.
- Unchanged rows are updated every run (`last_seen`). That is cheap at 3,640 cells per year.
- Verified by integration tests, including two runs forced to overlap at the lock. A mutation check
  (lock removed) fails that test.

## Revisit When

- 2–3 real PSA releases have been observed. Measure the actual revision frequency, and decide whether
  `last_seen` bumps are worth keeping.
- The scope grows ~30× (provinces × all items), or PSA starts publishing release/version identifiers.

_Decision support: Jev was unavailable during M1A/M1B. No Jev-derived reasoning is used; this ADR rests on the cited evidence and project requirements._
