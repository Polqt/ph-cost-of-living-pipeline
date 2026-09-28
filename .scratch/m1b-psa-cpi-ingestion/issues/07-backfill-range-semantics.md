# 07 — Backfill range semantics

Parent spec: `../spec.md` (M1B), section "Backfill behavior"; `docs/pipelines/backfills.md`.

**What to build:** Scheduled runs and historical backfills are the same `ingest` call with different `--start`/`--end`, and range handling is explicit rather than surprising:
- Ranges are widened to whole years (PXWeb selects Year × Period), and the widening is logged and stored on the run.
- Requests outside the table's coverage are rejected (too early) or clamped (too late) with clear messages.
- Bad arguments are rejected before any network call.

**Blocked by:** 03 — Tracer bullet: happy-path ingest.

**Status:** ready-for-agent

- [ ] `--start`/`--end` accept `YYYY-MM`; omitted bounds mean the table's full coverage. The resolved years are stored on the run.
- [ ] Malformed dates, `start > end`, an unknown dataset, or a `start` before the dataset scope floor (2026, owner decision; see psa.md M1 scope) → exit 2 with a message. The too-early case names the backcast tables as the place for earlier history.
- [ ] Malformed arguments produce **no run row and no HTTP request**. The before-coverage check needs metadata, so it happens after the metadata fetch and records a failed run with `invalid_request`; this is documented in the ticket's PR.
- [ ] An `end` after the latest year is clamped, with a log line.
- [ ] Integration test: overlapping ranges within scope (e.g. 2026, then 2026-onward once 2027 exists in the fake) → no duplicate versions; overlap unchanged.
- [ ] CLI tests cover each exit-2 case.
