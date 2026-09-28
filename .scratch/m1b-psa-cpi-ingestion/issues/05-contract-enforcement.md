# 05 — Source contract enforcement

Parent spec: `../spec.md` (M1B), section "Validation and normalization boundary"; contract table in the PSA source doc.

**What to build:** Any structural break in what PSA returns fails the run loudly, loads nothing, and leaves a failed run with class `contract_violation` and a message that names what broke (rule id plus offending labels or variables). Harmless changes do not break ingestion: a reordering of positional codes, or new out-of-scope labels such as a new province, loads correctly or produces only a warning.

**Blocked by:** 03 — Tracer bullet: happy-path ingest.

**Status:** ready-for-agent

- [ ] Metadata checks: the variable set is exactly the four expected variables (missing, renamed, or **additional** → fail); the title contains `2018=100`; every in-scope geography name and commodity code is present; commodity labels parse and codes are unique; geography names are unique; years are 4-digit; periods ∈ `Jan…Dec, Ave`.
- [ ] Data checks: BOM-tolerant JSON; four dimension columns plus exactly one contents column; **row count equals the planned cell count** (catches PSA's 200-with-empty-data); keys unique and within the plan; each value is `..` or numeric.
- [ ] A 200 response with an HTML or otherwise non-JSON body is a contract violation, not a success.
- [ ] Out-of-scope new labels log a `contract_warning` and the run succeeds.
- [ ] Unit tests on real fixtures (mutated copies built in-test, never new hand-written "real" files) cover each rule.
- [ ] Integration tests: empty data, malformed JSON, and an extra variable each end in a failed run with nothing loaded. **Reordered positional codes** in metadata load exactly the same versions as the original ordering.
