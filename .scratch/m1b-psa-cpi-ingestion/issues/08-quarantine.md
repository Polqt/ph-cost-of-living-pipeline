# 08 — Quarantine

Parent spec: `../spec.md` (M1B), sections "Validation and normalization boundary", "Revision algorithm"; `docs/data/quality.md`.

**What to build:** Isolated bad cells never block good data, and are never silently dropped. They are stored in `raw.quarantine` with the run, file, rule, reason, whatever business key could be derived, and the raw record, while the rest of the snapshot loads. Three kinds of cell are quarantined:
- a non-numeric value
- a CPI value ≤ 0
- a previously available value that turns into `..` (a suspicious regression; the current version is left intact)

If too many cells are rejected, the whole run fails and nothing is loaded, because that usually means a structural problem in disguise.

**Blocked by:** 04 — Revision tracking; 05 — Source contract enforcement.

**Status:** ready-for-agent

- [ ] Rules `invalid_value`, `non_positive_value`, and `value_disappeared` are implemented. The first two are decided in pure parsing; the regression is detected inside the load transaction against the current versions.
- [ ] Quarantine rows are written in the same transaction as the versions. `cells_quarantined` is persisted on the run.
- [ ] Threshold: quarantined cells > 1% of cells received → failure `quarantine_threshold`, with everything rolled back. The failure message includes counts per rule and a small sample of offending keys.
- [ ] Integration test: a few bad cells → run succeeds; quarantine rows carry the correct rules; all other cells are loaded.
- [ ] Integration test: bad cells above the threshold → failed run; no versions, payload rows, or quarantine rows.
- [ ] Integration test: available → `..` across two runs → a `value_disappeared` quarantine row; the current version still holds the old value.
