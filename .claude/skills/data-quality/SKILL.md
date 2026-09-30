---
name: data-quality
description: "Define, implement, or review data-quality rules and source contracts. Use for validation, completeness, uniqueness, freshness, anomaly thresholds, invalid records, or quarantine behavior."
---

# Data quality

Make quality rules explicit, evidence-based, and enforce them at the earliest layer with enough context.

## Workflow

1. Read `AGENTS.md`, `docs/data/quality.md`, `docs/data/contracts.md`, the relevant source evidence, and the owning ingestion or modeling docs.
2. Classify each rule: completeness, uniqueness, validity, consistency, freshness, or referential integrity. State the business meaning and expected behavior on failure.
3. Derive source contracts only from verified payloads or authoritative documentation. Preserve unknowns as unknowns; do not guess schemas, valid ranges, identifiers, or cadence.
4. Put structural and source-shape checks at ingestion; relational invariants in database constraints; semantic and cross-model checks in dbt. Avoid repeating identical checks at every layer.
5. Choose fail versus quarantine deliberately:
   - Fail when identity, structure, or completeness is unreliable.
   - Quarantine isolated invalid records with the original record, rule, reason, and run identity.
   - Set thresholds from evidence; exceeding a threshold fails atomically.
   - Never silently drop a record or coerce it into a plausible value.
6. Include freshness and revision behavior only when source cadence and semantics are known. Clearly mark assumptions and their operational consequences.
7. When implementing, add a regression test for each new rule and verify both accepted and rejected cases.

## Done

Every rule has a documented meaning, owning layer, and observable failure action. Invalid records remain traceable, and tests prove the threshold and rollback behavior when applicable. For review-only requests, report findings without changing files.
