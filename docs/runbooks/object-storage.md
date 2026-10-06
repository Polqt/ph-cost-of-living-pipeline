# Local object storage

For AWS S3 setup, see the [AWS object storage runbook](aws-object-storage.md). The instructions below
remain for the local licensed AIStor service.

**Symptoms:** ingestion cannot write or replay from an `s3://` landing URI.

**Impact:** object-backed ingestion and replay are unavailable. Existing `file://` landings remain
readable through the filesystem backend.

## Prerequisites

- Docker Compose v2.
- A MinIO AIStor Free license file. Obtain it from MinIO and save it as
  `secrets/aistor.license`; this directory and `*.license` files are ignored by git.
- Non-default local root credentials in `.env`. Use alphanumeric characters so the Compose client
  alias can safely pass them in its endpoint URL.

AIStor is defined in `docker-compose.object-storage.yml`, separate from the default PostgreSQL stack.
PostgreSQL-only commands continue to use `docker-compose.yml` and do not require AIStor credentials or
the license file.

## Start and verify

1. Create local settings from the example if `.env` does not exist. If it already exists, merge
   these new variables into it rather than overwriting your existing credentials:

   ```powershell
   if (-not (Test-Path .env)) { Copy-Item .env.example .env }
   ```

   Set `AISTOR_LICENSE_FILE` to the local license path if it differs from the example. Set
   `PHCOL_OBJECT_STORAGE_ACCESS_KEY_ID` and `PHCOL_OBJECT_STORAGE_SECRET_ACCESS_KEY` to the access
   key and secret of a dedicated AIStor application user; do not use the root account for ingestion.

2. Start PostgreSQL, AIStor, and the readiness probe. The probe uses AIStor's unauthenticated
   `/minio/health/ready` endpoint. The API and Console ports bind to loopback only.

   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.object-storage.yml up -d --wait postgres minio minio-healthcheck
   ```

3. Create the development bucket. This step is idempotent and uses the AIStor root account only for
   bucket administration.

   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.object-storage.yml run --rm minio-bucket-init
   ```

4. Verify readiness and the bucket initializer:

   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.object-storage.yml ps
   docker compose -f docker-compose.yml -f docker-compose.object-storage.yml logs minio-bucket-init
   curl.exe --fail --silent --show-error http://127.0.0.1:9000/minio/health/ready
   ```

   The readiness endpoint should return HTTP 200. The initializer should report that
   `phcol-raw` was created or already exists.

5. Open `http://127.0.0.1:9001`, sign in with the local root credentials, and create a dedicated
   application user with read/write/delete access to `phcol-raw`. Set that user's credentials in the
   two `PHCOL_OBJECT_STORAGE_*` fields in `.env`. Keep those credentials separate from the root
   account. Set `PHCOL_RAW_STORAGE_BACKEND=s3` to use AIStor for new ingestion runs. Replay selects
   the backend from the supplied `file://` or `s3://` URI, so old filesystem runs stay replayable.

6. Start the pipeline's locked environment and run the local checks:

   ```powershell
   uv sync --locked
   uv run ruff check .
   uv run mypy src tests
   uv run pytest -m "not live"
   ```

7. To verify S3 create-only writes, checksum enforcement, identical retries, collisions, and
   ingestion/replay with PostgreSQL against local AIStor, opt in explicitly. Coverage includes the
   DOE NCR path using mocked DOE responses and actual AIStor objects; replay makes no DOE request.
   The tests use settings from `.env`, require `PHCOL_TEST_DATABASE_URL`, and reject non-loopback
   endpoints:

   ```powershell
   $env:PHCOL_TEST_S3 = "1"
   uv run --env-file .env pytest tests/integration/test_s3_storage_service.py -m object_storage -q
   Remove-Item Env:PHCOL_TEST_S3
   ```

   Without `PHCOL_TEST_S3=1`, these real-service tests are skipped and do not contact any endpoint.

The CI `object-storage` job runs the same AIStor plus PostgreSQL tests when the repository has an
`AISTOR_LICENSE_B64` Actions secret containing the base64-encoded license file. Without that secret,
the job reports the licensed-service check as skipped; ordinary CI still runs unit tests and
PostgreSQL/dbt integration tests. Fork pull requests do not receive repository secrets, so they
cannot start the licensed service.

The host-run CLI uses `http://127.0.0.1:9000`. Containers on the Compose network use `http://minio:9000`.
The Console is available at `http://127.0.0.1:9001`. AWS S3 is not configured or contacted by this
local setup.

## Stop and preserve data

```powershell
docker compose -f docker-compose.yml -f docker-compose.object-storage.yml stop minio minio-healthcheck postgres
```

AIStor objects and PostgreSQL data live in named Docker volumes and survive a stop or ordinary
`down` command. With the AIStor stack selected, use:

```powershell
docker compose -f docker-compose.yml -f docker-compose.object-storage.yml down
```

Adding `-v` deletes both volumes and all local PostgreSQL and object-storage development data:

```powershell
docker compose -f docker-compose.yml -f docker-compose.object-storage.yml down -v
```

## Troubleshoot

- If the AIStor container does not start, check its logs for license path, permission, or license
  validity errors. The license file must exist at the configured host path:

  ```powershell
  docker compose -f docker-compose.yml -f docker-compose.object-storage.yml logs minio
  ```

- If the readiness probe stays unhealthy, inspect both `minio-healthcheck` and `minio` logs before
  running the bucket initializer:

  ```powershell
  docker compose -f docker-compose.yml -f docker-compose.object-storage.yml logs minio-healthcheck minio
  ```
- If the initializer reports an access or license error, check the root credentials and AIStor
  license; the application user's credentials are not used by this step.
- If ingestion reports access denied, confirm the application user has read/write access to
  `phcol-raw` and the `.env` application credentials match that user.

This local single-resource setup is for development and testing. It does not provide production
availability or failover.
