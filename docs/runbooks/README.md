# Runbooks

A runbook answers one question: **"What does an engineer actually do when this happens?"**
It has numbered steps, exact commands, how to verify each step worked, and when to escalate or stop.

**There are no runbooks yet.** Nothing runs in M0, and a procedure for infrastructure that doesn't
exist would be fiction. Each runbook is written in the milestone that creates the thing it operates,
and tested by following it once.

## Planned

| Runbook | Written in | Covers |
|---|---|---|
| `local-development.md` | M1 | Set up env, start Postgres, run an ingestion, run tests |
| `source-schema-change.md` | M1 | Contract failed: inspect preserved payload, update source doc + contract, add fixture, rerun (see [contracts](../data/contracts.md#change-handling)) |
| `backfill.md` | M1 (CLI), extended in M3 (Airflow) | Run a range safely; verify counts; rebuild dbt |
| `pipeline-failure.md` | M3 | Triage by error class using run metadata and logs |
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
