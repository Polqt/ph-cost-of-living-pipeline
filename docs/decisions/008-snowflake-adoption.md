# ADR-008: Snowflake adoption gate

## Status

Proposed — NO-GO for replacing PostgreSQL raw storage until the owner accepts the single-writer integrity trade-off and a real development-account smoke test verifies the selected identity and account limits.

## Context

The current PostgreSQL database stores ingestion runs, payload pointers, quarantine, and versioned PSA/DOE observations in addition to dbt inputs. PostgreSQL enforces one current row per business key with partial unique indexes and serializes overlapping loads with an advisory transaction lock. The raw schema therefore has correctness responsibilities, not only analytical storage.

The M7A goal is to use AWS S3 for immutable source payloads and Snowflake for versioned records and dbt marts, while preserving the source-specific application boundaries, replay, revision history, and local PostgreSQL workflow. M5A's NO-GO remains binding: PSA and DOE stay analytically separate.

The active approved cloud specification names this work M7A. The roadmap and technology inventory still label AWS/Snowflake as M6 and the Spark lab as M7; milestone-label reconciliation remains separate follow-up work.

The current project pins dbt-core 1.10.23 and dbt-postgres 1.10.2; it has no dbt-snowflake dependency or Snowflake account configuration. A credential-name check found no Snowflake account/user/password or AWS access-key/profile/role environment variables configured for this session. No live Snowflake account query or resource creation was performed. The owner's actual Snowflake account region, edition, remaining trial balance, and expiry are therefore unknown.

## Evidence

### Verified in this repository

- The PostgreSQL raw loader and ADR-003 use a per-dataset advisory transaction lock, partial unique current-version index, and unique per-key/per-run constraint.
- Version behavior must preserve A→A, A→B, and A→B→A; unchanged rows still update `last_seen_run_id`.
- The local idempotency integration suite overlaps two loads to verify lock serialization.
- The project currently pins dbt-core 1.10.23 and dbt-postgres 1.10.2; no Snowflake adapter is selected or locked.
- No cloud account credentials were present in the process environment. No account-specific facts were verified.

### Verified in official product documentation and upstream adapter source

- Snowflake standard tables do not enforce primary-key, unique, or foreign-key constraints. `NOT NULL` and `CHECK` are enforced. Snowflake hybrid tables enforce their primary keys and other declared constraints. [Snowflake constraints](https://docs.snowflake.com/en/sql-reference/constraints)
- Snowflake provides atomic transactions for DML. Atomicity does not by itself restore uniqueness enforcement or serialize two competing business-key writers. [Snowflake transactions](https://docs.snowflake.com/en/sql-reference/transactions)
- Snowflake Workload Identity Federation supports AWS IAM and custom OIDC providers; its Python connector can authenticate using a runtime AWS identity. [Snowflake workload identity federation](https://docs.snowflake.com/en/user-guide/workload-identity-federation)
- Upstream `dbt-snowflake` added WIF support in the 1.11 release line. Its profile accepts `authenticator: workload_identity` and `workload_identity_provider: AWS` (also OIDC, Azure, and GCP). [Upstream WIF change](https://github.com/dbt-labs/dbt-adapters/pull/1316), [upstream adapter source](https://github.com/dbt-labs/dbt-adapters/blob/main/dbt-snowflake/src/dbt/adapters/snowflake/connections.py)
- `dbt-snowflake` 1.12.1 is a published stable candidate whose package metadata allows `dbt-core>=1.10.0rc0,<2.0`; therefore dbt-core 1.10.23 is within its declared range. It requires Snowflake Connector for Python >=4.2.0. This is metadata compatibility only; the project has not installed or tested the adapter. [dbt-snowflake 1.12.1 package metadata](https://pypi.org/pypi/dbt-snowflake/1.12.1/json)
- For direct GitHub OIDC to Snowflake, dbt-snowflake passes a caller-supplied token; it does not currently mint a fresh token when each connection opens. GitHub-issued tokens are short-lived, so that path is not recommended for longer dbt jobs. [Upstream WIF token-lifetime issue](https://github.com/dbt-labs/dbt-adapters/issues/2030)
- A viable candidate flow is GitHub Actions OIDC → short-lived AWS role credentials → Snowflake WIF using `workload_identity_provider: AWS`. That avoids passing one short-lived GitHub token through a multi-connection dbt run. The connector-level route is documented; it has not been tested against this owner's account.
- Snowflake trial accounts last 30 days or until free usage is depleted, whichever is earlier; remaining balance expires at trial end if the account is not upgraded. The current owner's balance and expiry were not inspected. [Snowflake trial accounts](https://docs.snowflake.com/en/user-guide/admin-trial-account)

### Unknown pending account access

- Account region and edition, trial or paid status, remaining credits, trial expiry, and whether the chosen region/account supports all proposed resources.
- Successful end-to-end AWS-role WIF login using the owner's actual Snowflake service user and `dbt-snowflake` adapter.
- Actual cost of a minimal account smoke and account-level availability of requested budget controls.
- Owner acceptance that all cloud ingestion writes are serialized through one workflow/service identity because Snowflake standard tables do not enforce the key constraints currently enforced by PostgreSQL.

## Options Considered

1. **Snowflake standard raw tables with a strict single-writer path.** Fewest cloud components and supported by the current Python/dbt connector direction. However, correctness depends on keeping every raw write behind one serialized workflow and role, plus application checks and dbt integrity tests. It is weaker than PostgreSQL when concurrent independent writers are possible.
2. **Snowflake hybrid tables for operational raw state.** Enforced keys better match the current schema invariants. This introduces a distinct table capability and its availability, limits, edition/pricing, and dbt-loader behavior need account-specific verification. Snowflake documents that Hybrid Tables are not supported in trial accounts. [Hybrid table limitations](https://docs.snowflake.com/en/user-guide/tables-hybrid-limitations)
3. **Keep PostgreSQL as raw/control plane and move only dbt marts to Snowflake.** Preserves enforced raw keys and advisory locks. It requires a reachable managed PostgreSQL service or other deliberate connectivity/replication arrangement, so it adds another always-available data system and migration path.

## Decision

**Do not start Ticket 03 (Snowflake PSA ingestion) or dependent warehouse replacement work yet.** The evidence supports a technically plausible path, but it does not justify treating Snowflake standard tables as equivalent to the current PostgreSQL invariants.

The recommended path is a conditional GO for Snowflake standard tables only if the owner explicitly accepts the single-writer guarantee and a bounded development-account proof succeeds. The proof must use a dedicated least-privilege service user, the proposed AWS-role WIF route, a candidate dbt adapter version pinned for the proof, and a small cost-capped warehouse. The proof must verify that only the protected serialized workflow can write raw tables. No source data or production schema is needed.

If either the owner requires database-enforced uniqueness under independent/concurrent writers, or the account/authentication/cost proof fails, use option 2 or 3 as a revised architecture decision; do not quietly weaken the raw-layer guarantee. No cloud account resources were created as part of this gate.

## Consequences

- Ticket 01 has a **NO-GO for downstream Snowflake implementation at this time**, pending the owner decision and account smoke described above. AWS S3 work in Ticket 02 remains independent.
- If the conditional GO is accepted, cloud writes must be inaccessible to local or ad hoc users, serialized by the cloud workflow, and tested for duplicate-current-version state. PostgreSQL local development and its concurrency tests remain unchanged.
- dbt-core 1.10.23 is metadata-compatible with the candidate adapter, but an actual locked install, profile parse, and Snowflake `dbt debug` remain required in the later dbt ticket.
- The ticket's short-lived-auth requirement should use AWS-role WIF for the dbt job, not a pre-minted GitHub token reused over the whole run.
- No new runtime dependency, schema, AWS/Snowflake resource, or analytical transformation is introduced by this gate.

## Revisit When

- The owner confirms single-writer semantics are acceptable or selects an enforced-key alternative.
- A dedicated Snowflake dev account is available with its region/edition/trial or budget state known.
- A credential-free local profile parse and real service identity smoke pass with pinned adapter/connector versions.
