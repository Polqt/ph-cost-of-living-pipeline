# 09 — Failure recovery and replay

Parent spec: `../spec.md` (M1B), sections "Transaction boundaries", "Raw landing", "Idempotency behavior"; ADR-002.

**What to build:** Whatever goes wrong, a run leaves the database exactly as it was, and simply rerunning converges to the same state as a clean run. Failures covered: a crash mid-fetch, a PostgreSQL failure mid-load, or corrupted landed files. `phcol replay` rebuilds an empty or restored database from a previously landed run without calling PSA, which proves the raw layer alone is sufficient.

**Blocked by:** 04 — Revision tracking.

**Status:** ready-for-agent

- [ ] Loading refuses any run folder without a manifest, or with a checksum mismatch → `landing_failed`. Incomplete folders are kept as evidence, never deleted.
- [ ] `phcol replay --run-dir <path>` creates a new run (mode `replay`, referencing the original run) and goes through the exact same load path. Its help text says replay is for rebuilding, not rewinding.
- [ ] If recording the failure itself fails (database down), the process logs at ERROR and exits 1. The run row stays `running`, and that is documented as "outcome unknown — rerun".
- [ ] Integration test **interrupted fetch**: the transport raises after N data parts → no manifest; no versions, payload, or quarantine rows; run failed.
- [ ] Integration test **PostgreSQL failure mid-load**: the test installs a trigger that raises on the Nth version insert → full rollback of T1; run `failed` with `database_failed`.
- [ ] Integration test **rerun after each failure above** → the final version table equals that of a clean single run.
- [ ] Integration test **tampered landing file** → replay fails with `landing_failed`.
- [ ] Integration test **replay into an empty database** → the same version set as the original ingest, with zero HTTP requests.
