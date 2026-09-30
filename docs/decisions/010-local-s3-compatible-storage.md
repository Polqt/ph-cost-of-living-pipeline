# ADR-010: Local S3-compatible storage for development and CI

## Status

Accepted (2026-09-30). Owner decision: keep AIStor Free; do not adopt a MinIO build.

## Context

ADR-002 keeps raw landings write-once behind a storage boundary, with a filesystem backend and an
S3 backend. The S3 backend stands in for AWS S3 (M6) and depends on one server feature:
conditional put (`If-None-Match: *` answered with `412`), which makes landings write-once.

M3A adopted AIStor Free (`quay.io/minio/aistor/minio`, pinned release tags) without an ADR. This
ADR records that choice and the alternatives reviewed on 2026-09-30:

- MinIO community edition is no longer maintained. Official binaries and images stopped in
  October 2025, the repository was archived in February 2026, and `minio/minio` was removed from
  Docker Hub on 2026-09-11.
- `cgr.dev/chainguard/minio`, a free rebuild from MinIO source, was verified locally: it enforced
  conditional put and passed `tests/integration/test_s3_storage_service.py`. It only starts as root.
- Garage does not enforce conditional writes, so it cannot back write-once landings.

## Options Considered

1. **AIStor Free.** A maintained vendor build. It needs a license file, so it cannot run on a fresh
   clone or on fork PRs, which have no secrets.
2. **Chainguard MinIO image.** No license, verified working. It is a third-party rebuild of an
   unmaintained upstream, and its digest needs deliberate bumps.
3. **`pgsty/silo` (community MinIO fork).** Not tried.
4. **Filesystem only until M6 on AWS.** The S3 adapter would go untested until M6.

## Decision

Keep AIStor Free as the local and CI S3-compatible server. Do not adopt a MinIO build or fork.

## Consequences

- Running the S3 backend, and the real-service S3 tests, needs an AIStor license file (locally) or
  the `AISTOR_LICENSE_B64` secret (CI).
- Fork PRs and clones without a license cannot exercise the S3 backend. The filesystem backend and
  the non-S3 test suite need no license.
- Images stay pinned to AIStor release tags and are bumped deliberately.

## Revisit when

M6 moves raw landings to AWS S3, the AIStor Free license terms change, or fork-PR coverage of the
S3 adapter becomes necessary (option 2 is the verified fallback).
