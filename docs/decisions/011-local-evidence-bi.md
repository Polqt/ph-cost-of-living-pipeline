# ADR-011: Local Evidence Core BI over read-only marts

## Status

Accepted (2026-10-05).

## Context

The project has trusted PSA CPI and DOE NCR dbt marts and needs a reproducible local way to explore them. The two sources have different grains, measures, and units; M4 cross-source modeling remains incomplete. BI therefore must keep the source pages separate and read only trusted marts.

The service is for local owner use. It must not expose raw operational metadata, write to PostgreSQL, or be reachable from a LAN or public network.

## Options Considered

1. **Evidence Core.** SQL-and-Markdown pages are stored with the project and run in the optional Docker Compose profile. It is lightweight for the current use and keeps queries reviewable. Its self-host access controls are limited, so local binding and Basic Auth are required.
2. **Metabase.** Provides a no-code dashboard editor and official container. Reproducible dashboard serialization is limited to paid tiers, while saved dashboards otherwise reside in a separate application database.
3. **Apache Superset.** Offers a broad BI feature set but adds a larger local service stack that is not justified for the current marts and owner-only use.

## Decision

Use the pinned Evidence Core self-host image in an optional local Docker Compose profile. Connect through a dedicated PostgreSQL role that can select only from the configured dbt marts schema. Bind the UI to `127.0.0.1` and require HTTP Basic Auth.

Keep PSA monthly CPI, PSA annual-average CPI, and DOE NCR report-period prices in separate pages with source-appropriate filters and labels. Display latest represented periods only as mart coverage context. Do not add PSA–DOE joins, combined metrics, shared geography filters, or operational freshness displays.

Validate the project and render the pages in CI against deterministic fixtures in real PostgreSQL. CI and local smoke tests make no live source calls.

## Consequences

- Page SQL and descriptions are version-controlled and reviewed with dbt metric definitions.
- Local users can inspect the existing marts without BI access to raw or staging data.
- Dashboard availability does not imply ingestion freshness or publication completeness.
- The service is not approved for LAN, public, or multi-user access.
- M4 remains in progress until its conformed dimensions and cross-source marts meet their own exit criteria.

## Revisit When

Revisit if the service needs LAN/public or multi-user access, if no-code dashboard authoring becomes a requirement, or if the project adopts a verified cross-source mart. Any such change requires a separate review of authentication, authorization, and data semantics.
