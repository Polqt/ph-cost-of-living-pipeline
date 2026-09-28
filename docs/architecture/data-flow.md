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
| marts → BI | Read only | Metabase |

## Transformation boundaries

- **Before `raw`:** parsing and contract validation only. No renaming for taste, no derived columns, no filtering except quarantine.
- **In dbt:** every semantic transformation. A value's meaning should be traceable through dbt lineage.

## Metadata flow

Every run produces a metadata record. Each `raw` row carries enough of it to trace lineage:

| Field | Set at | Purpose |
|---|---|---|
| `run_id` | Run start | Correlate logs, landing object, raw rows |
| `source`, `dataset` | Run start | Identity |
| `requested_start`, `requested_end` | Run start | What period was asked for |
| `extracted_at` | Extraction | When data was fetched (UTC) |
| `payload_uri`, `payload_sha256` | Landing write | Link each row to its exact source bytes; detect unchanged payloads |
| `records_received / loaded / quarantined` | Load | Completeness check |
| `status`, `error` | Run end | Observability, freshness |

| `source_table_id`, `source_last_updated` | Metadata fetch | Source table identity and its update stamp (PSA: PX `LAST-UPDATED`) |
| `request_body` | Extraction | PXWeb data requests are POSTs, so the body is needed to replay or reproduce |

Exact column names are decided in M1. See [observability](../engineering/observability.md).

## Raw payload layout ([ADR-002](../decisions/002-raw-landing-layout.md))

One logical key scheme for the filesystem (M1), MinIO (M3), and S3 (M6). Only the root changes.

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
