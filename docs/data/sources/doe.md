# Source: Department of Energy (DOE)

**Milestone:** M4 · **Dataset:** NCR retail pump price reports · **Investigation slice:** M4A / M4B

This document records only the behavior observed in the two official NCR PDF fixtures below.
It does not establish a production ingestion contract for other report vintages or DOE regions.
DOE lists the report family on its [NCR pump prices archive](https://doe.gov.ph/data-and-prices/liquid-fuels/retail-pump-prices/ncr-pump-prices).

## VERIFIED

| Finding | Evidence |
|---|---|
| DOE publishes NCR retail fuel-price tables as PDFs. | Official 2020 and 2026 reports in [`tests/fixtures/doe/README.md`](../../../tests/fixtures/doe/README.md). |
| The 2020 report is an “as of” report dated 2020-12-03; it separately states monitoring dates 2020-12-01 to 2020-12-02 and effectivity 2020-12-01. | 2020 fixture. |
| The 2026 report covers the week 2026-07-28 through 2026-08-03 and states monitoring dates 2026-07-28 through 2026-07-31. | 2026 fixture. |
| Both reports include NCR locality/product rows and a `COMMON PRICE` column. | 2020 and 2026 fixtures. |
| The NCR archive links dated reports hosted on `prod-cms.doe.gov.ph` and, for recent reports, the exact hostname `d24qbtp4vooyzi.cloudfront.net`; its date labels include reports spanning month boundaries. | Byte-exact official listing captured 2026-10-01 in [`tests/fixtures/doe/ncr-archive-2026-10-01.html`](../../../tests/fixtures/doe/ncr-archive-2026-10-01.html). |
| The captured archive snapshot contains 482 report-link rows spanning 2017-01-03 through 2026-09-28, with 479 distinct URLs. Three URLs have conflicting date labels in the same snapshot; bounded selections containing those conflicts fail closed. | Parsed from the byte-exact 2026-10-01 archive fixture; this is a page snapshot, not proof of complete coverage or availability. |
| Observed products are RON 100, RON 97, RON 95, RON 91, DIESEL, DIESEL PLUS, and KEROSENE. | 2020 and 2026 fixtures. |
| The 2020 fixture uses the `Cities` section heading and locality labels including `Manila`; the 2026 report uses `AREA` and labels including `Manila City` and the source abbreviation `Taguig Cty`. | 2020 and 2026 fixtures. |
| `#N/A` appears in `COMMON PRICE`. The 2026 fixture also has visibly blank `COMMON PRICE` cells. | Both fixtures; blank examples are Navotas City RON 100 and RON 97 in the 2026 fixture. |
| DOE documentation identifies Metro Manila retail price and common pump price values in Philippine pesos per liter (`P/liter`). | [DOE Oil Monitor, 13 January 2014](https://legacy.doe.gov.ph/oil-monitor-13-january-2014) labels Metro Manila `Price Range` and `Common Price` columns followed by `P/liter`; the [DOE FY2023 Year-end Comprehensive Report](https://legacy.doe.gov.ph/sites/default/files/pdf/downstream_oil/year-end-comprehensive-report-FY2023.pdf) states a common pump price in pesos per liter. |
| The sampled PDFs are text based and can be read deterministically with positional PDF text extraction. | Fixture backed parser tests in `tests/unit/test_doe_ncr_parser.py`. |

## DOCUMENTED

The DOE website labels this report family as NCR retail pump-price monitoring. The sampled 2020
and 2026 PDFs do not print a unit beside their tables; other official DOE material for Metro
Manila/Common Pump Price documents `P/liter`. This supports the parser/loader unit `PHP/liter`.
The sampled PDFs and cited unit evidence do not define how DOE selects or calculates `COMMON PRICE`.

## INFERRED

- A row's observed business grain in these samples is report period × locality label × product/grade.
- A blank cell or `#N/A` in `COMMON PRICE` represents an unavailable value in these reports. The
  parser preserves both as `value_status=not_available` and `value=NULL`. Empty cells are accepted
  only for the two verified 2026 Navotas rows; unapproved blanks fail closed.
- `COMMON PRICE` must remain the source's measure name. It must not be called an arithmetic average
  or assigned a derived calculation without authoritative DOE documentation.

## UNKNOWN

- **`COMMON PRICE` calculation/selection method:** UNKNOWN. No cited DOE material establishes that
  it is an arithmetic average or specifies how it is selected. Store DOE's published value as the
  named measure; do not recompute or reinterpret it.
- Whether blank `COMMON PRICE` cells always mean unavailable across other report vintages.
- Whether old reports can revise, be withdrawn, or be replaced after publication.
- History depth, publication cadence, and completeness outside the two samples.
- Stable area identifiers, geography scope outside the sampled NCR localities, and long-term label
  stability.
- Official terms for automated retrieval, request limits, and source schema/layout guarantees.

## Supported parser slice

`src/phcol/doe/ncr_pdf.py` parses only the sampled 2020 as-of and 2026 weekly NCR report forms. It
validates dates, expected product order, locality labels, and `COMMON PRICE` values. Parser
observations retain normalized lookup labels and original extracted DOE locality/product labels
and trimmed value-cell token. Exact `#N/A` and the two verified blank 2026 Navotas cells become
`value_status=not_available` and `common_price=NULL`; the source token remains `#N/A` or empty,
respectively. Positive numeric tokens are parsed as `Decimal`; non-positive values, duplicate
locality/product keys, unapproved blank cells, and structural drift fail closed. This supported
slice returns **GO** for M4B numeric observation development using
`PHP/liter` and DOE's `COMMON PRICE` measure, without calculation-method interpretation. The parser
does not fetch reports or persist records.

## Versioned observation model

`raw.doe_ncr_observation_version` has grain report period × extracted DOE locality label × extracted
DOE fuel product/grade label × extracted DOE measure label. Its business key is
`(report_period_start, report_period_end, area_label_raw, product_label_raw, measure_label_raw)`;
run IDs, report URLs, row order, and PDF hashes do not define observation identity. The supported
measure label is `COMMON PRICE`, and the documented unit is `PHP/liter`.

Each row stores the parsed decimal value or `NULL`, `value_status`, the trimmed source cell token,
and first-seen, last-seen, and superseding run IDs. `#N/A` and approved empty tokens are valid
`not_available` observations. If DOE changes a previously available cell to an approved unavailable
marker, the loader supersedes the old version and stores the unavailable state as a new current
version; the old value remains queryable in history. This is a valid source state transition, not a
quarantine event. Equal numeric values with different decimal formatting remain unchanged. Changed
values or status create a new version, including A→B→A. PostgreSQL enforces one current version per
business key and one version per key per first-seen run.

Ticket 02 implements the DOE-specific migration and transactional loader. Ticket 03 connects both
bounded ingestion and offline replay to that loader; validated payload metadata, observation
versions, and successful run status commit in one transaction.

Any new PDF vintage must be captured as an unmodified fixture and pass an explicit contract review
before it is considered supported. Do not add OCR or browser automation to work around layout drift.

## Implemented M4B ingestion and replay boundary

The operator-triggered `doe_ncr_retail_pump_prices` path captures one month or an inclusive bounded
month range from the official NCR archive. It retains the exact archive response and selected report
PDFs in the existing manifest-last raw landing, validates the archive-selected periods against the
parsed PDF periods, and loads the verified reports into the versioned observation table. Archive gaps
are recorded from the actual report-period intervals; the pipeline does not synthesize reports or
observations. Duplicate URLs anywhere in the archive snapshot fail before range selection. The
2026-10-01 captured fixture contains three repeated URLs with conflicting labels, so that snapshot
cannot be ingested for any range. Historical PDF layout coverage has not been verified across every
listed vintage.

PDF payload filenames use a stable 64-bit SHA-256 prefix of the archive URL, distinct from the full
payload SHA-256 of the downloaded bytes. This permits report-document hash comparison across
overlapping runs without treating bytes as business identity. Each manifest and successful capture
summary records report count, report bytes, sequential request duration, and ETag/Last-Modified
availability. This is a per-run measurement; repeated observations are still needed before choosing a
routine reconciliation cadence or validator strategy. HTTP behavior is tested with
`httpx.MockTransport`.

Requests use HTTPS only and accept `doe.gov.ph` subdomains plus the one CloudFront hostname observed
on the DOE archive page. Redirects are revalidated before they are followed.

The ingestion and replay paths validate the manifest, archive links, PDFs, hashes, and report periods
without contacting DOE during replay. PostgreSQL stores capture metadata and versioned DOE numeric
observations. Raw document byte changes can be compared by stable archive-link filename, while the
observation business key determines whether parsed values changed. Replaying an older landing after a
newer successful DOE load is rejected to avoid rewinding current observations; restore runs oldest
first. Preserve the `COMMON PRICE` label and value without claiming or computing its selection method.

M4B supports only the fixture-reviewed NCR report layouts described above. The default non-live CI
suite exercises parser fixtures, mocked HTTP, PostgreSQL versioning, and filesystem replay without
calling DOE or AWS. Real S3-compatible replay against AIStor runs in a separate licensed service job
only when its CI license secret is available; the job is shown as skipped otherwise. See [DOE operating and verification steps](../../runbooks/operations.md#doe-ncr-ingestion-and-replay)
and the [backfill/replay runbook](../../runbooks/backfill.md#doe-ncr-offline-replay).

## M4C analytical models

dbt exposes `raw.doe_ncr_observation_version` through the `stg_doe_ncr__observations` view, which
selects rows where `superseded_by_run_id IS NULL`. The `fct_doe_ncr_reported_prices` mart is a
full-rebuild table with grain report-period start/end × DOE locality label × DOE product/grade label
× measure label. It includes both singleton as-of periods and multi-day intervals. Labels, unit,
availability status, source token, observation version ID, and first/last-seen run lineage are
preserved. `COMMON PRICE` remains non-additive with an unknown selection/calculation method;
unavailable rows remain present with a NULL price. Missing reports are not synthesized and prices
are not carried forward. A successful full dbt build picks up accepted raw revisions.

Run `uv run --env-file .env dbt build --project-dir dbt --profiles-dir dbt --target dev` to build
the models locally, then inspect `commands/heidisql/16-doe-reported-price-fact.sql` in HeidiSQL.
Do not interpret this report-period model as a monthly series or join it to PSA geography or CPI.
