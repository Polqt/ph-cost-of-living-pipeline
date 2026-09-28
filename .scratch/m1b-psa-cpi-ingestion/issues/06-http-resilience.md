# 06 — HTTP resilience and error classification

Parent spec: `../spec.md` (M1B), sections "HTTP boundary", "Error taxonomy".

**What to build:** Transient PSA problems heal themselves within bounds, and permanent problems fail fast with a message that says what happened. Transient problems are timeouts, connection resets, 429, and 500/502/503/504. Permanent problems are 4xx, PXWeb's 404-HTML for malformed queries, and Cloudflare challenges. A run that ultimately fails records the right error class, so an operator (and later a scheduler) knows whether to wait, fix the query, or investigate a block.

**Blocked by:** 03 — Tracer bullet: happy-path ingest.

**Status:** ready-for-agent

- [ ] Retries only for the transient classes. Max 4 attempts per request; exponential backoff capped at 30 s with full jitter; `Retry-After` honored up to 60 s. Each retry is logged at WARNING with attempt number and cause.
- [ ] Exhausted retries → `source_unavailable`. 4xx and 404 → `source_rejected`, with the message noting that PXWeb returns 404 for malformed queries. A 403 with a Cloudflare challenge marker or an HTML body → `source_blocked`. None of these are retried.
- [ ] The sleeping and clock used by pacing and backoff can be substituted in tests, so no test actually waits.
- [ ] Tests via the HTTP transport: timeout then success; 503, 503, 200 (3 attempts); 503 exhausted (4 attempts, failed run, no manifest, nothing loaded); 404-HTML (1 attempt); Cloudflare 403 (1 attempt); 429 with `Retry-After` (waits the stated time, then succeeds).
- [ ] The failed-run row carries the correct `error_class` for each case.
