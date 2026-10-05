# Data Flow

How one dataset's data moves from source to analysis, and where it can stop.
Layer responsibilities are in [layers](layers.md). Lifecycle ownership is in [pipelines/overview](../pipelines/overview.md).

## Flow

```mermaid
sequenceDiagram
    participant S as Source
    participant I as Ingestion (Python)
    participant L as Landing zone
    participant W as Warehouse raw
    participant Q as Quarantine
    participant D as dbt
    participant B as BI

    I->>S: request(dataset, period)
    S-->>I: payload bytes
    I->>L: write payload + metadata (checksum, params, run_id)
    I->>I: parse + validate against contract
    alt contract broken (structural)
        I-->>I: FAIL run, nothing loaded
    else record-level invalid
        I->>Q: invalid records + reason
    end
    I->>W: upsert valid records in one transaction
    D->>W: read raw
    D->>D: staging → intermediate → marts + tests
    B->>D: read marts
```

## Data boundaries

| Boundary | Crossing it means | Owner |
|---|---|---|
| Source → ingestion | Bytes received; nothing trusted yet | Python |
| Ingestion → landing zone | Bytes persisted unmodified; replay possible from here | Python |
| Landing → warehouse `raw` | Parsed, contract-valid, typed as in source | Python |
| `raw` → staging | Standardized names, types, units | dbt |
| staging → intermediate → marts | Business meaning added | dbt |
| marts → BI | Read only | Evidence Core (local M6A) |

## Transformation boundaries

- **Before `raw`:** parsing and contract validation only. No renaming for taste, no derived columns, no filtering except quarantine.
- **In dbt:** every semantic transformation. A value's meaning should be traceable through dbt lineage.

## Metadata flow

Each run and each landed file has a separate metadata record. Observation versions point to the run;
landed-file checksums and HTTP metadata live in `raw.source_payload`:

| Field | Set at | Purpose |
|---|---|---|
| `raw.ingestion_run.run_id`, `dataset`, `mode`, `replay_of_run_id` | Run start | Correlate logs and observations; identify replay provenance |
| `requested_start`, `requested_end`, `resolved_years` | Run start / range resolution | Record requested range and whole-year expansion |
| `started_at`, `finished_at`, `status`, `error_class`, `error_message` | Run lifecycle | Outcome, duration, and failure diagnosis |
| `landing_uri`, `source_table_updated`, `requests_made` | Load commit | Link to complete landing and source update stamp |
| `cells_received`, `versions_inserted`, `versions_superseded`, `observations_unchanged`, `cells_quarantined` | Load commit | Record what the run validated and changed |
| `raw.source_payload.run_id`, `file_name`, `kind`, `uri` | Load commit | Locate each manifest-listed landed file |
| `sha256`, `size_bytes`, `http_status`, `fetched_at` | Landing / load commit | Verify bytes and retain response metadata |

The manifest stores the run ID, source/dataset/table identity, contract version, requested bounds,
resolved years, request count, and each file's checksum, size, and HTTP details. Each PXWeb POST
body is preserved as its own `request` file next to its data response. Payload rows are recorded in
PostgreSQL only when the load transaction succeeds; failed or incomplete landing folders remain on
disk as evidence. See [observability](../engineering/observability.md).

## Raw payload layout ([ADR-002](../decisions/002-raw-landing-layout.md))

One logical key scheme for filesystem landings and the S3-compatible AIStor backend (M3A), with AWS
S3 deferred to M6. Only the storage root changes; replay selects the backend from the URI scheme.

```text
<root>/source=psa/dataset=cpi_2018_newgeo/extract_date=2026-09-28/run=<run_id>/
    metadata.json              # GET table metadata, bytes as received
    release.px                 # small PX request, for LAST-UPDATED / NEXT-UPDATE (optional)
    part-0001.request.json     # exact POST body sent
    part-0001.json             # response body, bytes as received
    ...
    manifest.json              # written LAST: run params, per-file sha256/size/HTTP status/headers, timings
```

- **Run-addressed, write-once.** A run never writes into another run's prefix, and nothing is overwritten.
- `manifest.json` last = completeness marker. A prefix without a manifest is an incomplete run: kept as evidence, never loaded. This works on S3, which has no atomic directory rename.
- Keys are ASCII, with no `:` (Windows) and no spaces. `run_id` is a UUIDv7 or a compact UTC timestamp plus a random suffix, so keys sort by time.
- Payload identity = sha256 recorded in the manifest. A duplicate response is still stored (it is evidence of the fetch); dedup happens at the observation level.
- `extract_date` partitioning is for humans and lifecycle rules, not for correctness.

## Failure boundaries

```mermaid
flowchart LR
    E[extract] -->|transient error| R[retry, bounded]
    E -->|permanent error| F1[FAIL: nothing written]
    E --> P[preserve raw]
    P -->|write fails| F2[FAIL: nothing loaded]
    P --> V[validate]
    V -->|structural break| F3[FAIL: payload kept for diagnosis]
    V -->|bad records| Q[quarantine + continue if under threshold]
    V --> T[load in one transaction]
    T -->|db error| F4[FAIL: rollback, rerun safe]
```

The rule: **a failure at any stage leaves the warehouse as it was before the run**, and a rerun is always safe.
The raw payload may remain in the landing zone after a failure. That is intended, because it is the evidence.
