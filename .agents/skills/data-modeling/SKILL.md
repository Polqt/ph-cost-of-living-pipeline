---
name: data-modeling
description: "Design, implement, or review analytical data models and dbt projects. Use for model grains, facts, dimensions, staging layers, marts, measures, or revision handling."
---

# Data modeling

Design analytical tables around verified source meaning and an explicit grain.

## Workflow

1. Read `AGENTS.md`, `docs/data/modeling.md`, `docs/architecture/layers.md`, `docs/engineering/sql-dbt.md`, and the relevant source and idempotency docs.
2. Verify the source grain and meaning from source evidence. Keep unverified facts labeled; do not invent identifiers, classifications, units, or update behavior.
3. Write one grain sentence per fact before SQL. Define business key, time basis, geography vintage, units/base, null semantics, revision behavior, and additive behavior.
4. Place transformations in the proper layer: source declarations → staging → intermediate → marts. Use `source()` and `ref()`; do not skip layers when they own shared logic.
5. Add dimensions only when they provide shared conformance or useful attributes. Keep distinct grains (for example monthly and annual-average observations) in separate models.
6. Document grain, keys, measures, dimensions, and update behavior in model YAML. Add uniqueness, not-null, relationship, accepted-value, and business-rule tests appropriate to the model.
7. Prefer views for staging and tables for marts. Use incremental materialization only after measured rebuild cost justifies it.

## Done

Every changed model has a verified source, an explicit grain and key, correct units and time semantics, documented lineage, and tests for its invariants. Run the relevant dbt checks when implementing. For review-only requests, do not edit files; report evidence-backed findings.
