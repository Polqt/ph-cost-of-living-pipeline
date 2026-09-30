# Runbooks

A runbook answers one question: **"What does an engineer actually do when this happens?"**
It has numbered steps, exact commands, how to verify each step worked, and when to escalate or stop.

Runbooks are written with the milestone that creates the thing they operate and are followed once
before that milestone closes.

## Available

| Runbook | Written in | Covers |
|---|---|---|
| [local-development.md](local-development.md) | M1 | Set up env, start Postgres, migrate, ingest, verify counts, replay, run tests |
| [object-storage.md](object-storage.md) | M3A | Start local AIStor, initialize the bucket, verify health and credentials |
| [source-schema-change.md](source-schema-change.md) | M1 | Contract failure, Cloudflare block, incomplete landing, or unknown run outcome |
| [backfill.md](backfill.md) | M3B | Trigger a PSA CPI date range through Airflow, verify the load, or replay existing bytes |
| [pipeline-failure.md](pipeline-failure.md) | M3B | Diagnose Airflow/ingestion/dbt failures and recover safely |
| [operations.md](operations.md) | M3C | Check end-to-end health, inspect quarantine/storage evidence, interpret dbt freshness, and route recovery |

## Planned

| Runbook | Written in | Covers |
|---|---|---|
| `database-recovery.md` | When data exists worth recovering | Rebuild `raw` from landing-zone payloads; restore from backup |

## Format

```markdown
# <Situation>

**Symptoms:** how you know this is happening
**Impact:** what is broken or stale

## Steps
1. … (command)
   Verify: …

## Escalate / stop if
…
```
