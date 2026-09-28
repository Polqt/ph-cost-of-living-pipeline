# PSA contract failure or source block

Use this when an ingest fails with `contract_violation` or `source_blocked`, or when a run remains
`running` because PostgreSQL was unavailable while its failure was being recorded.

## Inspect a failed contract run

1. Find the run and its failure details:

   ```sql
   SELECT run_id, status, error_class, error_message, started_at, requested_start, requested_end
   FROM raw.ingestion_run
   WHERE dataset = 'psa_cpi_2018_newgeo'
   ORDER BY started_at DESC
   LIMIT 10;
   ```

2. Find its landing folder using the run UUID. Failed extracts may have only some files and no
   manifest; do not delete or load that folder:

   ```powershell
   $runId = "<run-uuid>"
   Get-ChildItem data/landing -Directory -Recurse |
     Where-Object { $_.Name -like "*${runId}*" }
   ```

   Complete ingests store the folder URI in `raw.ingestion_run.landing_uri`. Failed runs can have
   `landing_uri = NULL` because payload rows and that field commit only after a successful load.

3. Inspect the exact files as received. Compare `metadata.json` with
   `tests/fixtures/psa/0012M4ACP22_metadata.json`; compare a data response and its paired
   `.request.json` if the failure concerns rows or values. The landing manifest lists each file's
   SHA-256 and size. Never edit the landed evidence.

4. If PSA changed the contract, update `docs/data/sources/psa.md` from observed evidence first.
   Then update the matching scope/contract code and known-label baseline. Bump
   `cpi.CONTRACT_VERSION` when the enforced contract or known-label baseline changes. Add the
   original changed response as a byte-exact fixture and a focused regression test.

5. Run local checks and retry ingestion only after the code, source notes, and fixture agree:

   ```powershell
   uv run ruff check .
   uv run mypy src tests
   uv run pytest -m "not live"
   uv run phcol ingest --dataset psa_cpi_2018_newgeo
   ```

   Use the same `--start` and `--end` values as the failed request when it was a backfill.

## Cloudflare `source_blocked`

Stop and do not loop retries. Check the logged request path, User-Agent configuration, and request
pacing; the client already sends requests sequentially with at least one second between starts.
Retry later after confirming the source is reachable. Do not work around the challenge or substitute
an unofficial source.

## Run stuck as `running`

The failure update may have failed because PostgreSQL was down; the result is **unknown**. Restore
the database, inspect whether the run has committed payload/version rows, and check whether its
landing has a complete manifest. Do not manually change the run status or delete files. Rerun the
same ingest range: T1 is atomic and version loading is idempotent. If the original run actually
committed, the rerun creates no duplicate versions.
