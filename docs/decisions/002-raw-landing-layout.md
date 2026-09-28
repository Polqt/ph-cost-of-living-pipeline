# ADR-002: Raw landing layout (source-native, run-addressed, manifest last)

## Status

Proposed (2026-09-28). The owner accepts it on review.

## Context

Requirements: preserve the original source payload for every extraction, and be able to rebuild
`raw` without calling the source ([requirements](../project/requirements.md)). Storage moves from the
local filesystem (M1) to MinIO (M3) to S3 (M6), and that move must not change the logical layout.

M1A evidence ([psa.md](../data/sources/psa.md)) that shapes it:

- PXWeb data requests are **POSTs**. Reproducing or diagnosing a response needs the exact request body.
- Payloads carry quirks that must survive byte-exact: a UTF-8 BOM, 12/13-decimal padding, and `..`.
  Git line-ending conversion once corrupted two fixtures, which is why `.gitattributes` exists.
- The source can return 200 with empty or partial data, so completeness must be provable later.
- Development runs on Windows, so keys can't contain `:`.

## Options Considered

1. **Run-addressed folders, write-once files, manifest written last.** Works identically on filesystem
   and object stores, since no atomic directory rename is needed. Each run is self-contained evidence.
2. **Content-addressed store** (key = sha256). Deduplicates identical payloads, but loses the run
   grouping and needs a separate index to know what a run fetched.
3. **Convert to Parquet on landing.** Rejected: conversion is a transformation, it loses source
   fidelity, and nothing reads Parquet yet ([technology](../architecture/technology.md#parquet)).
4. **Store payloads in PostgreSQL** (`bytea`). Couples raw evidence to the warehouse and bloats
   backups. The object-store migration would then be a redesign.

## Decision

Option 1:

```text
<root>/source=<source>/dataset=<dataset>/extract_date=YYYY-MM-DD/run=<YYYYMMDDTHHMMSSZ>_<run_id>/
    listing.json  metadata.json  part-NNNN.request.json  part-NNNN.json  ...  manifest.json
```

- **Run folders are exclusive:** a run's folder is created exclusively (it must not already exist),
  and each file is created exclusively and fsynced. Nothing is ever overwritten.
- **The manifest is written last** and lists every file with its sha256, size, HTTP status, selected
  headers and timings, plus the run parameters. A folder without a manifest is an *incomplete run*:
  it is kept as evidence and never loaded.
- **Loading reads from the landing, never from memory,** and verifies every sha256 first. Every run
  therefore proves the landing is sufficient to rebuild `raw`, and replay uses the same code path.
- `raw.source_payload` records one row per landed file (raw payload identity = sha256 + location).

## Consequences

- Identical responses are stored again on every run. At this volume that is accepted, and it counts
  as evidence of each fetch.
- A crash can leave a partial file in an incomplete folder. That is harmless, because the manifest is absent.
- Moving to MinIO/S3 changes only the root and the write primitive (put-if-absent), not the keys.
- Test fixtures (`tests/fixtures/`) are never landing data, and the pipeline never reads them.

## Revisit When

- M3 introduces MinIO. Confirm put-if-absent semantics there.
- Landing volume or retention becomes a cost (add lifecycle rules by `extract_date`).

_Decision support: Jev was unavailable during M1A/M1B. No Jev-derived reasoning is used; this ADR rests on the cited evidence and project requirements._
