# Glossary

Terms as used in this project. Use these words in code, docs, issues, and model names.
Avoid the synonyms listed.

| Term | Meaning here | Avoid |
|---|---|---|
| **Source** | An external publisher of data (PSA, BSP, DOE). | provider, vendor |
| **Dataset** | One logical series from a source, e.g. PSA national CPI. The unit of ingestion, contracts, and backfills. | feed, table (for source data) |
| **Ingestion** | Extracting a dataset from a source, preserving the raw payload, validating it, and loading it into the warehouse `raw` schema. | import, sync |
| **Run** | One execution of ingestion for one dataset and period. Identified by a `run_id`. | job (reserved for the orchestrator) |
| **Raw payload** | The exact bytes returned by the source, stored unmodified. | dump |
| **Landing zone** | Where raw payloads are stored: local filesystem (M1), MinIO (M3), S3 (M6). | bucket (only when object storage is meant) |
| **Raw (layer)** | Warehouse tables holding source records with source fidelity plus ingestion metadata. See [layers](../architecture/layers.md). | bronze |
| **Staging** | dbt models that rename, cast, and standardize raw data, one-to-one with source datasets. No business logic. | silver, clean |
| **Intermediate** | dbt models with reusable joins, enrichment, and calculations. Not for direct consumption. | |
| **Mart** | Consumption-oriented dbt models (facts, dimensions, wide tables) for analysis and BI. | gold, report |
| **Grain** | What exactly one row represents, e.g. "one CPI value per commodity group, per geography, per month, per base year". | level |
| **Business key** | The source-meaningful columns that identify a record at its grain. Uniqueness is enforced on it. | natural key (acceptable synonym) |
| **Surrogate key** | A warehouse-generated key for a dimension or fact row. Never exposed as a source identifier. | id (ambiguous) |
| **Watermark** | The latest period or timestamp successfully loaded for a dataset. It drives incremental runs. | cursor (acceptable in code) |
| **Incremental load** | A run covering only periods after or near the watermark. | delta load |
| **Full refresh** | A run covering the dataset's entire available history. | reload |
| **Backfill** | A run over an explicit historical period (`start`, `end`), using the same code as incremental loads. | historical load |
| **Revision** | The source changing a previously published value for the same business key. | correction (acceptable) |
| **Rebasing** | Changing a CPI base year (e.g. 2012=100 → 2018=100). This changes the meaning of every value. It is not a revision. | |
| **Idempotency** | Running the same logical load again leaves the warehouse in the same state. | |
| **Quarantine** | Storing invalid records with a rejection reason instead of loading or dropping them. | reject bin |
| **Data contract** | The documented and enforced expectations of a dataset's structure and values. See [contracts](../data/contracts.md). | schema (narrower) |
| **Source freshness** | How recently a dataset was successfully loaded, compared with how often the source publishes. | |
