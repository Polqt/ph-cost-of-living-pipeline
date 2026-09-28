# ADR-004: PSA CPI dbt materialization strategy

## Status

Proposed

## Context

M2A builds monthly CPI / calculated YoY and PSA annual-average CPI marts from the current version
of `raw.psa_cpi_observation_version`. The currently approved PSA scope is small enough for full
table rebuilds. A source revision can affect any historical period, and the raw tables do not
provide a dbt watermark that would make a partial rebuild safe by default.

## Options Considered

1. **Table materialization with a full rebuild** — simple, naturally propagates any accepted raw
   revision on the next build, and has low operational overhead at the current scale.
2. **Incremental models** — may reduce build time at larger scale, but require reliable revision
   detection and careful recomputation of affected YoY rows and annual observations.

## Decision

Use full table rebuilds for the monthly CPI and annual-average marts. Keep staging as views. A dbt
build after an ingest or replay refreshes the marts from the accepted current raw versions.

## Consequences

- Any accepted raw revision appears in the next full dbt build without a separate watermark or
  backfill mechanism.
- Build work grows with the full model row count; this is acceptable for the current PSA scope.
- dbt must run after ingest/replay when users need marts to reflect the latest raw state.
- No incremental strategy, snapshot, or additional historical model is introduced by M2A.

## Revisit When

Measure build duration and resource use, then revisit if full rebuilds become operationally slow or
the included dataset scope materially grows. Any incremental proposal must also define how changed
prior-year CPI recomputes dependent YoY observations and prove revision correctness.
