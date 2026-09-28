# 10 — Runbooks, live verification, doc sync

Parent spec: `../spec.md` (M1B), sections "Runbooks", "Acceptance Criteria" (1, 10, 11), "Further Notes".

**What to build:** M1B is proven against the real PSA source and documented well enough for a newcomer to operate it. A live full-scope ingest and an immediate rerun succeed, with the rerun creating zero new versions. Two runbooks exist and have each been followed once. The project docs reflect what implementation actually decided.

**Blocked by:** 01, 02, 03, 04, 05, 06, 07, 08, 09.

**Status:** ready-for-agent

- [ ] Local development runbook: prerequisites → `.env` → start Postgres → migrate → ingest → verification SQL (version counts, one current per key, run status) → run tests → where landed files live. Followed once from a clean checkout.
- [ ] Source schema change runbook: symptom (`contract_violation` run) → find the run's landing folder → compare its metadata with the fixture → update the PSA source doc, scope, and contract → add the new payload as a fixture → bump the contract version → rerun. It also covers `source_blocked` (Cloudflare) and "run stuck in running".
- [ ] An opt-in live smoke test (marker `live`) hits real PSA with a tiny selection, and is excluded from CI.
- [ ] Live verification: full-scope ingest succeeds; a rerun creates 0 new versions; request count and duration are recorded in the runbook.
- [ ] Docs updated only where implementation refined decisions: PSA source doc (contract version; any newly observed behavior), idempotency, data-flow metadata fields, roadmap M1 status. No churn.
- [ ] Final review of the whole diff against the M1B spec's acceptance criteria. Any gaps are listed explicitly.
