# 04 — Revision tracking (A→B, A→B→A, concurrency)

Parent spec: `../spec.md` (M1B), sections "Revision algorithm", "Idempotency behavior"; ADR-003.

**What to build:** When PSA changes a published value, the next run records a new current version and supersedes the old one, stamped with the run that first observed each value. When PSA later returns to an earlier value, that is recorded as a third version rather than lost. Formatting-only changes never count as revisions. The database itself guarantees at most one current version per business key, even under concurrent runs.

**Blocked by:** 03 — Tracer bullet: happy-path ingest.

**Status:** done

- [x] Changed keys are compared with the current version only, using value status plus numeric equality. Within the load transaction, the current version is superseded before the new one is inserted.
- [x] `..` → value (a late publication) is recorded as an ordinary new version.
- [x] Keys present in the database but outside the requested snapshot are untouched.
- [x] Run counts `versions_inserted` / `versions_superseded` / `observations_unchanged` are correct and persisted.
- [x] Integration test **A→B**: 2 versions, exactly one current (B); the old version's `superseded_by_run_id` = run 2.
- [x] Integration test **A→B→A**: 3 versions; the current one is A with `first_seen_run_id` = run 3.
- [x] Integration test **padding only** (same number, different decimal padding): no new version.
- [x] Integration test: a direct insert of a second current version for an existing key is rejected by the database.
- [x] Integration test: two concurrent identical ingests both succeed, and the invariant holds (serialized by the advisory lock).

## Implementation notes

- T1 statement order is supersede → bump unchanged → insert. Bumping before inserting keeps new
  rows out of `observations_unchanged` (spec text corrected).
- The concurrency test holds the dataset advisory lock until both runs are blocked on it, which forces
  the overlap. A mutation check (lock removed) fails it.
- "Keys outside the snapshot untouched" is guaranteed by the SQL joining only the snapshot. It isn't
  testable until ticket 07 allows more than one in-scope year range.
- Available → `..` is still treated as a revision until ticket 08 quarantines it.
