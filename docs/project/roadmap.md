# Roadmap

No dates. A milestone is done when its exit criteria are met, not when time runs out.
Later milestones stay intentionally vague until earlier ones produce real knowledge.

> **Changes from the original proposal** (see M1–M3 for detail):
> 1. CI (Ruff, mypy, pytest on GitHub Actions) moves from M6 to **M1**. It is cheap and protects every later milestone.
> 2. Raw payload preservation starts in **M1** on the local filesystem, with an object-store-compatible layout. M3 swaps the storage backend and does not introduce the concept.
> 3. The backfill interface (`dataset`, `start`, `end`) starts in **M1**. Airflow in M3 calls it and does not invent it.
> 4. M2 does dbt on PSA data first, then adds BSP. M3 does storage first, then Airflow. Each milestone would otherwise carry two unfamiliar things at once.

---

## M0: Repository and engineering foundation

- **Objective:** agree on how the project is built before building it.
- **Scope:** documentation, standards, agent instructions, roadmap, open questions. No code.
- **Outcome:** a shared vocabulary and a list of source facts to verify.
- **Dependencies:** none.
- **Exit criteria:** docs reviewed and accepted by the owner; M1 scope agreed; git initialized.

## M1: PSA CPI vertical slice

- **Objective:** one dataset, end to end, done properly: PSA → Python → raw preservation → validation → PostgreSQL raw schema.
- **Scope:**
  - **M1A (complete):** verify PSA access method, format, grain, and revision behavior. Findings in [psa.md](../data/sources/psa.md); fixtures in `tests/fixtures/psa/`.
  - **M1B (complete):** implement the CLI, live-verified PSA ingestion, replay, runbooks, and CI checks.
  - Python project (uv, Ruff, mypy, pytest) with one CLI entry point: `dataset`, `start`, `end`.
  - HTTP client with timeout, bounded retries, and error classification.
  - Raw payload landing on the local filesystem, plus a metadata record.
  - Contract validation with a quarantine or fail decision.
  - Idempotent load into a PostgreSQL `raw` schema with a database uniqueness constraint.
  - Docker Compose running PostgreSQL only.
  - GitHub Actions CI.
  - ADRs for the M1 decisions (see [decisions](../decisions/README.md)).
- **Outcome:** real understanding of idempotency, contracts, and raw preservation on one source.
- **Dependencies:** M0; PSA source verification. This is the first task of M1. If PSA has no usable machine-readable access, M1 scope changes.
- **Exit criteria (met):** a live full-scope load and rerun are idempotent; a supported date range backfill works; malformed or changed payloads fail or quarantine clearly; CI passes; both M1 runbooks exist and have been followed.

## M2: dbt modeling, then BSP exchange rates

- **Objective:** turn raw data into tested analytical models, then prove the ingestion pattern generalizes to a second source.
- **Scope:**
  - dbt Core project on PostgreSQL: sources → staging → intermediate → marts for PSA CPI.
  - dbt tests and source freshness.
  - BSP USD/PHP ingestion reusing M1 patterns; verify [bsp.md](../data/sources/bsp.md) first.
  - Dimensional modeling where it pays off (`dim_date` at minimum). See [modeling](../data/modeling.md).
- **Outcome:** layered modeling, testing in SQL, and whether the M1 ingestion design was general enough.
- **Dependencies:** M1.
- **Exit criteria:** CPI and FX marts with documented grain and passing tests; BSP ingestion idempotent and backfillable; dbt runs in CI.

## M3: Object storage, then orchestration

- **Objective:** move raw storage to an S3-compatible store and schedule pipelines.
- **Scope:**
  - **M3A — Object storage:** local AIStor-backed S3-compatible landing for new runs; preserve legacy filesystem replay; verify manifest, checksum, failure, replay and PostgreSQL behavior.
  - **M3B — Orchestration:** optional local Airflow runtime calling existing application/dbt boundaries. PSA CPI is scheduled; BSP orchestration is gated on implementation and review of a real BSP ingestion boundary.
  - Parquet only where a concrete consumer benefits. See [technology](../architecture/technology.md#parquet).
  - Run metadata and freshness surfaced for failures.
- **Outcome:** portable raw landing first, then orchestration without logic leaking into DAGs.
- **Dependencies:** M2.
- **M3A exit criteria:** new ingestion and replay use the S3-compatible backend; legacy `file://` runs remain replayable; real AIStor plus PostgreSQL tests cover success, failure and recovery; CI runs or explicitly reports the licensed service job unavailable.
- **M3B exit criteria:** PSA CPI runs on the documented monthly schedule through the existing ingestion boundary and dbt runs only after successful ingestion; retries, failures, manual range runs, and idempotent reruns are covered by PostgreSQL-backed integration tests and the `pipeline-failure` / `backfill` runbooks. BSP scheduling remains pending until BSP ingestion, its source contract, and recovery behavior exist; do not add a placeholder DAG or claim BSP scheduling complete. The current M3B implementation therefore covers PSA only.
- **M3C — Observability and operational hardening:** provide structured run correlation and storage outcome events, read-only PostgreSQL health/quarantine/evidence queries, tested dbt source-freshness thresholds, and a tracked end-to-end operations runbook. Use existing logs, PostgreSQL, dbt output, and Airflow UI; do not add a monitoring service.
- **M3C exit criteria (met):** operators can distinguish latest successful/failed/stale application runs, inspect quarantine and immutable-storage metadata, identify current/revised observation history, interpret fresh/warn/error outcomes, correlate Airflow tasks to application runs, and follow safe recovery guidance. CI covers PostgreSQL-backed operator SQL and freshness behavior without live PSA/AWS calls. The project does not claim external alerting or PSA release-SLA detection.

## M4: DOE fuel prices and cross-source marts

- **Status:** In progress. **M4A source investigation and M4B NCR ingestion are complete**; conformed dimensions and cross-source marts remain.
- **Objective:** integrate a third, probably messier source and join across sources.
- **Scope:** M4A verified DOE source behavior; M4B implements versioned NCR `COMMON PRICE` ingestion and offline replay. Remaining M4 work is conformed dimensions and cross-source marts at an agreed common grain. See [DOE source evidence and implementation status](../data/sources/doe.md).
- **Outcome:** multi-source integration, grain alignment, and possibly document or PDF extraction.
- **Dependencies:** M3 (or M2 if orchestration slips); DOE access verified as feasible.
- **M4B exit criteria (met):** fixture-supported NCR weekly reports are preserved, parsed into versioned PostgreSQL observations, and replayed offline through filesystem or S3-compatible storage. Parser, mocked HTTP, and PostgreSQL behavior run in CI without DOE/AWS calls; licensed AIStor integration is opt-in and visibly skipped when no license is available.
- **M4 exit criteria:** fuel mart with documented grain; at least one cross-source mart answering an overview question; tests pass.

## M5 / M6A: Local BI

- **Status:** complete for the approved local M6A scope. The original M5 BI work is delivered as M6A using Evidence Core.
- **Objective:** make the trusted marts consumable through a local, reproducible BI service.
- **Scope:** separate PSA CPI and DOE NCR pages over their existing marts; loopback-only Evidence Core with Basic Auth and a dedicated read-only PostgreSQL role.
- **Outcome:** users can explore each source at its own grain and understand represented-period coverage without inferring operational freshness or cross-source equivalence.
- **Dependencies:** M2A marts and M4B DOE marts. The unfinished M4 cross-source mart is not a dependency for these separate source pages.
- **Exit criteria (met):** CI validates the pinned Evidence project and exercises rendered pages with deterministic data in real PostgreSQL; the BI role can read marts and cannot read raw/staging or persist changes.

Completing local BI does not complete M4. Its conformed dimensions and cross-source marts remain in progress.

## M6: Cloud

- **Objective:** run the platform on managed cloud services.
- **Scope:** S3 replaces MinIO; Snowflake evaluated or adopted as warehouse; CD pipeline; cloud credentials handled per [security](../engineering/security.md).
- **Outcome:** cloud storage, warehouse portability, deployment.
- **Dependencies:** M3; an ADR on Snowflake adoption.
- **Exit criteria:** same pipelines run against cloud targets with no code forks, only configuration.

## M7: Spark / Databricks / Delta Lake lab

- **Objective:** learn distributed tooling on real project data. Explicitly a lab, not a production need.
- **Scope:** isolated experiments reading the preserved raw or Parquet data.
- **Outcome:** a documented comparison with the Postgres/dbt approach.
- **Dependencies:** M3 (raw data in object storage).
- **Exit criteria:** lab write-up; production pipeline unchanged.
