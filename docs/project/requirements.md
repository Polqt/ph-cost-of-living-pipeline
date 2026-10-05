# Requirements

These are engineering requirements for a portfolio data platform. There is no external business
customer, so none of these are business SLAs. Scope comes from [overview](overview.md) and
timing from the [roadmap](roadmap.md).

## Functional

**MUST**
- Ingest PSA CPI data (M1) and BSP USD/PHP rates (M2) from official sources.
- Support running ingestion for an explicit dataset and period (`dataset`, `start`, `end`). See [backfills](../pipelines/backfills.md).
- Produce analytical tables for CPI/inflation and exchange rates (M2).

**SHOULD**
- Ingest DOE fuel prices (M4).
- Provide cross-source marts at a common time grain (M4).
- Expose the separate PSA CPI and DOE NCR marts through a local BI tool with a read-only database role (M6A). Cross-source dashboards require a verified M4 model and are not part of this requirement's current implementation.

**COULD**
- Ingest PSA retail/commodity prices, if an accessible source is verified.
- Provide derived measures: month-over-month change, year-over-year change, rolling averages.

## Data

**MUST**
- Preserve the original source payload (unmodified bytes) for every successful extraction.
- Record ingestion metadata for every load: source, dataset, run id, extraction time, request parameters, payload checksum.
- Define grain and business key for every dataset before loading it. See [idempotency](../pipelines/idempotency.md).
- Never silently drop invalid records: either fail or quarantine them with a reason. See [quality](../data/quality.md).
- Handle source revisions without losing the previously loaded values.

**SHOULD**
- Keep the CPI base year explicit on every CPI value. Values from different base years must never be mixed without explicit rebasing.
- Track source freshness per dataset.

## Reliability

**MUST**
- Make ingestion idempotent: rerunning the same logical load creates no duplicate business records.
- Load each run atomically. A failed load leaves no partial batch visible downstream.
- Use explicit timeouts and bounded retries for external calls. See [ingestion](../pipelines/ingestion.md).

**SHOULD**
- Alert on or clearly surface failed and stale runs once orchestration exists (M3).

## Maintainability

**MUST**
- Follow the [engineering standards](../engineering/standards.md). Ruff, mypy, and pytest all pass in CI.
- Record significant decisions as [ADRs](../decisions/README.md).

**SHOULD**
- Make adding a new dataset from an existing source mostly configuration plus a contract, with no new pipeline framework.

## Reproducibility

**MUST**
- Pin dependencies (uv lockfile).
- Start local infrastructure with one Docker Compose command.
- Make it possible to rebuild the warehouse from preserved raw payloads without calling the source again.

## Operational

**MUST**
- Give every run a run id and structured logs with row counts. See [observability](../engineering/observability.md).
- Keep secrets out of the repository. See [security](../engineering/security.md).

**SHOULD**
- Add a [runbook](../runbooks/README.md) for each real failure mode once it exists.

**COULD**
- Deploy to cloud (M6).
