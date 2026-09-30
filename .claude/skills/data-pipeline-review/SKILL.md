---
name: data-pipeline-review
description: "Review data-pipeline designs and changes end to end. Use for ingestion, orchestration, replay, backfills, retries, lineage, or pipeline failure and recovery reviews."
---

# Data pipeline review

Review changes across the full data path. This skill is read-only: report findings; do not edit files.

## Review

1. Read `AGENTS.md`, project and architecture overviews, and the relevant source, ingestion, idempotency, quality, observability, and testing docs.
2. Trace the changed path from source request through landing, validation, database transaction, and downstream models or consumers. Inspect the real entry point, schema, configuration, tests, and failure handling.
3. Check:
   - Source facts and identifiers are evidenced; assumptions are labeled.
   - Requests are bounded, polite, and classified; permanent failures are not retried.
   - Raw evidence is preserved before transformation and can reproduce the load.
   - Contracts prove completeness and reject structural breaks.
   - Invalid rows fail or quarantine with their source evidence; none disappear silently.
   - Loads are atomic, idempotent, concurrency-safe, and handle revisions correctly.
   - Replay and rerun recovery work after partial or ambiguous failures.
   - Logs expose run identity and useful counts without secrets.
4. Report only actionable findings, highest risk first. For each, give severity, file and line, observed behavior, consequence, and the smallest correction. Separate verified defects from assumptions.

## Done

Every changed path and relevant failure mode has been traced, and each reported finding points to repository evidence. If none remain, say so. Do not add speculative redesigns or generic framework recommendations.
