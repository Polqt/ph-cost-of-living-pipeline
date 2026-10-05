# Source: Philippine Statistics Authority (PSA)

**Milestone:** M1 · **Selected dataset:** CPI for All Income Households, 2018=100, new geographic code
(OpenSTAT table `0012M4ACP22`). Template and tags: [README](README.md).

Evidence was gathered 2026-09-27/28 by direct API requests (saved in
[`tests/fixtures/psa/`](../../../tests/fixtures/psa/README.md)) and the official PSA CPI FAQ page.
"Observed" means seen in a real response. Behavior can change, so re-verify when a contract check fails.

---

## VERIFIED

### Access

| Fact | Evidence |
|---|---|
| OpenSTAT exposes a **PXWeb API v1** at `https://openstat.psa.gov.ph/PXWeb/api/v1/{lang}/` | `GET …/api/v1/en/` → `[{"dbid":"DB","text":"DB"}]`; rechecked by the live smoke/full-scope ingest on 2026-09-28 |
| Navigation: `GET …/en/DB/{folder}/…` lists children (`id`, `type` = `l` folder / `t` table, `text`, `updated` for tables) | Observed |
| CPI path: `DB/2M/PI/CPI/{2012 \| 2018 \| 2018NEW}/` (Prices → Price Indices → CPI All Income Households) | Observed |
| **Table metadata:** `GET …/{table}.px` → JSON `{title, variables[]}`, each variable having `code`, `text`, `values[]`, `valueTexts[]`, and `time` on Year | Fixture `0012M4ACP22_metadata.json` |
| **Data:** `POST …/{table}.px` with body `{"query":[{"code":…,"selection":{"filter":"item"\|"all","values":[…]}}],"response":{"format":…}}` | Fixtures |
| Formats that work: `json`, `csv` (wide, Windows-1252), `px` (ISO-8859-15). **`json-stat2` is broken**: HTTP 200 with one bogus value | Fixtures |
| API advertises `{"maxValues":1000,"maxCalls":30,"timeWindow":10}` at `GET …/api/v1/en/?config` | Observed |
| `maxValues` was **not enforced**: a 13,806-cell request returned all 13,806 rows | Observed once |
| No pagination: one response holds the whole selection | Observed |
| No `ETag` / `Last-Modified` headers; `Cache-Control: private` | Observed |
| Site is behind Cloudflare. `robots.txt` and `psa.gov.ph` documents return a **403 JS challenge** to non-browsers; the API does not (today) | Observed |

### Selected table `0012M4ACP22`

Title (it **changes monthly**, so never use it as an identifier):
"Consumer Price Index for All Income Households by Commodity Group (2018=100): January 2018 - August 2026".

| Variable `code` | Values | Representation |
|---|---|---|
| `Geolocation` | 120 | Positional codes `"0"`…`"119"`. Label = name, indented by `..` per level: `PHILIPPINES` (0) → 19 region-level entries incl. `NCR`, `AONCR` aggregate, `NIR` (1) → 100 provinces and selected cities (2). **No PSGC or other geographic code.** |
| `Commodity Description` | 354 | Positional codes. Label = `"<code> - <name>"`, e.g. `"01.1.1.12 - Rice"`. Code depth 0–3; `0 - ALL ITEMS` plus 13 divisions `01`…`13`. Some labels end with `(ND)`, `(D)`, `(SD)`, `(S)` |
| `Year` | 9 (`2018`…`2026`) | Positional codes `"0"`=2018…; `time: true` |
| `Period` | 13 | `Jan`…`Dec` **and `Ave`** (annual average, not a month) |

- **Measure:** one per table (CPI index). There is no measure/contents variable. In `json` format the value column's `code` is the full table title.
- **Base year:** a property of the table (title `2018=100`; folder `2018NEW`). It is not a dimension.
- **Values** are decimal strings padded to 13 decimals (`"128.4000000000000"`); published precision is 1 decimal for monthly values. Annual `Ave` carries repeating decimals (`"128.1916666666670"`).
- **Missing marker:** `".."`, documented in table notes as "`[..]` Data not available". Used for future months, for the current year's `Ave`, and for real gaps (192 of 8,496 published 2026 cells across national/NCR/AONCR × all commodities).
- **Table metadata (PX format only):** `LAST-UPDATED="20260904 09:00"`, `NEXT-UPDATE="20261007 09:00"`, `UPDATE-FREQUENCY="Monthly"`, `CREATION-DATE`, `DECIMALS=13`, `NOTEX` (definition, `..` meaning, region compositions), `CONTACT`. `UNITS="Percent"` is **wrong** for an index: a source metadata quirk, so don't trust `UNITS`.
- **Coverage:** Jan 2018 – Aug 2026 (latest published at time of check). NIR has values from Jan 2018, meaning PSA recompiled history under the new geography.
- Json-format rows are `{"key":[geo,commodity,year,period],"values":["…"]}` (positional codes). The body starts with a UTF-8 BOM.

### Geography codes (PSGC)

**VERIFIED (PSA OpenSTAT metadata fixture captured 2026-09-27/28):** the CPI table does **not** carry
PSGC; geography appears as indented names. In this captured table NCR has no city-level child
geographies.

**DOCUMENTED (PSA PSGC pages checked 2026-10-05):** PSA maintains the **Philippine Standard
Geographic Code (PSGC)**. Its [official PSGC page](https://psa.gov.ph/classification/psgc) provides
dated publications, including a downloadable masterlist; the official [summary](https://psa.gov.ph/classification/psgc/summary)
identifies NCR as 16 cities and one municipality. These publications establish canonical
administrative names/codes, not a crosswalk from DOE report labels into the CPI table's geography
dimension.

**UNKNOWN:** a validated DOE-label-to-PSGC mapping and any mapping of those localities to city-level
CPI rows in table `0012M4ACP22`.

**ANALYTICAL DECISION:** PSGC mapping is a separate, dated classification task; raw keeps the source
geography name as identity. Aggregates without a PSGC (such as AONCR) remain explicit aggregate
members rather than being assigned a municipal code.

### Fuel-category comparability (M5A Ticket 03)

**VERIFIED (PSA OpenSTAT metadata fixture captured 2026-09-27/28):** the captured `0012M4ACP22`
metadata includes the CPI labels `07.2.2.1 - Diesel (ND)`,
`07.2.2.2 - Gasoline (ND)`, `07.2.2.3 - Other fuels for personal transport equipment (ND)`, and
`04.5.3.0 - Liquid fuels (ND)`.

**DOCUMENTED (PSA PCOICOP pages checked 2026-10-05):** PSA's official [PCOICOP class list](https://psa.gov.ph/classification/pcoicop/class)
describes `07.2.2 Fuel and lubricants for personal transport equipment` as including petrol, diesel,
LPG, alcohol, and two-stroke mixtures. Its [item list](https://psa.gov.ph/classification/pcoicop/item)
separately lists diesel fuel (`07.2.211`), gasoline (`07.2.213`), and kerosene (`04.5.310`). Those
official classification descriptions help identify candidate categories; they do not establish an
exact mapping from every DOE product/grade or prove equivalence between CPI and DOE measures. In
particular, the identifiers and aggregation levels in the captured CPI table are not identical to
the detailed PCOICOP item codes.

**ANALYTICAL DECISION:** These are candidate category relationships only, not product equivalences.

| DOE label in sampled reports | Candidate in `0012M4ACP22` | Limit |
|---|---|---|
| `RON 91`, `RON 95`, `RON 97`, `RON 100` | `07.2.2.2 - Gasoline (ND)` | PSA publishes no RON-grade split or grade-to-basket mapping. |
| `DIESEL` | `07.2.2.1 - Diesel (ND)` | Same product wording does not make a weighted CPI index equivalent to DOE `COMMON PRICE` in PHP/liter. |
| `DIESEL PLUS` | Broad `07.2.2.1 - Diesel (ND)` only as a candidate | No distinct CPI row establishes that diesel plus is included or how it is weighted. |
| `KEROSENE` | Broad `04.5.3.0 - Liquid fuels (ND)` only as a candidate | No dedicated kerosene CPI row or exact correspondence to the broader liquid-fuels index was found. |

**M5A Ticket 03 finding:** The CPI and DOE labels support candidate product relationships for investigation,
not an equivalence or a direct join. Keep PSA CPI index values and DOE source-native report values at
their own measures and grains; see the DOE source findings for DOE locality and `COMMON PRICE` semantics.

### Identity hazards (all observed)

1. **Positional codes are not identifiers.** Between the old- and new-geo tables, 61 of 118 shared geography labels have different codes. NIR is code `115`, appended at the end rather than in hierarchy order.
2. **Year codes are per table.** In the YoY table `0012M4ACP23` (starts 2019), code `"7"` = 2026; in `0012M4ACP22`, `"7"` = 2025.
3. **Invalid selections fail silently.** An unknown value code returns HTTP 200 with `"data": []`; Year labels passed as codes returned HTTP 200 with a zero-size dimension.
4. **Malformed query or unknown variable → HTTP 404 HTML**, not 400.
5. **The same label means different things across geo-code vintages.** Region VI, Jan 2023 CPI = 124.1 (old table `0012M4ACP09`) vs 120.3 (new table), because NIR was carved out. National values are numerically identical across the two tables.
6. **Formatting drifts between tables:** old table pads to 12 decimals, new to 13. The numbers are the same.
7. **Labels drift:** one commodity label changed only in case between tables (`01.1.1.20 - FLOUR, …` → `Flour, …`); `AONCR` was relabelled.

### Related tables (same folder)

| Table | Content |
|---|---|
| `0012M4ACP23` | **Published YoY inflation (%)** by commodity group, Jan 2019 – latest; same geography/commodity lists as ACP22 |
| `0012M4ACP24` / `25` | Purchasing power of peso / CPI weights |
| `0012M4ACP26`–`29` | 2018=100 **backcast** series (1957–1993 all items; 1994–2017 by commodity group; regional YoY 1995–2018) |
| `0012M4ACP30`–`34` | Core CPI and its YoY, weights, backcasts |
| `2018/0012M4ACP09…21` | Same series under the **old geographic code**, frozen at Dec 2025 |
| `2012/0012M4ACPI1…8` | 2012=100 series. **Different commodity classification**: 148 items with no code prefix in labels |

### Published vs computed inflation

For national all items, 2025–2026 (20 months), published YoY = `round((CPI_t / CPI_{t-12} − 1) × 100, 1)` matched in every case.

### Official FAQ ([psa.gov.ph/price-indices/cpi-ir/faqs](https://psa.gov.ph/price-indices/cpi-ir/faqs), fetched 2026-09-28)

- Inflation is released on the **5th day after the reference month** (consistent with `NEXT-UPDATE` 2026-10-07 for Sep data).
- CPI is **rebased every six years**.
- PSA website content is **CC BY 4.0** unless otherwise stated.
- The FAQ says nothing about revisions.

---

## ASSUMED

| Claim | Basis | Risk if wrong |
|---|---|---|
| Previously released CPI can be revised in the next release, to include late price data | Web-search snippet of the 2018-based CPI Technical Notes (PDF behind a Cloudflare challenge, not read) | Low. The design treats revisions as possible either way |
| Table ids (`0012M4ACP22`) are stable across monthly updates | Title changed while id stayed across old/new-geo tables | High. The table id is in the business key; checked by the contract on every run |
| Geography and commodity labels are stable **within** a table across updates | Needed for label-based identity; drift has only been observed **across** tables | High. Mitigated by the contract failing on unknown labels |
| A rebase to a newer base year will arrive as new tables in a new folder, as 2012 → 2018 did | Pattern observed once | Medium |
| `maxCalls` 30 per 10 s is enforced | Advertised, not tested (deliberately) | Low if we stay far below it |
| The commodity classification is COICOP-2018-like | Division names and numbering | None for M1 |

## UNKNOWN

- How often revisions actually happen, and to which periods. No per-cell revision timestamp or version exists, and there is no release identifier in the payload. Only table-level `LAST-UPDATED` (PX) / `updated` (folder listing) is available.
- Meaning of the `(ND)`, `(D)`, `(SD)`, `(S)` suffixes. Probably non-durable / durable / semi-durable / services; not verified.
- Whether the API itself will be put behind the Cloudflare challenge in the future.
- The response when rate limits are exceeded.
- Whether `maxValues` enforcement may be switched on.
- When the next rebase (base year 2024?) will appear.

## NEEDS INVESTIGATION (non-blocking for M1B)

1. Read the Technical Notes PDF in a browser; record the revision policy text verbatim.
2. Observe `LAST-UPDATED` over two monthly releases, and diff the snapshots to measure real revisions.

---

## Dataset: CPI 2018=100, new geographic code (M1 scope)

| Field | Value | Tag |
|---|---|---|
| Owner | PSA Price Statistics Division | VERIFIED (PX `CONTACT`) |
| Official location | OpenSTAT `DB/2M/PI/CPI/2018NEW/0012M4ACP22.px` | VERIFIED |
| Access method | PXWeb API v1: GET metadata, POST query | VERIFIED |
| Format | `json` (data), JSON (metadata), `px` (release metadata) | VERIFIED |
| Grain | one value per table × geography × commodity × year × period (`Jan`–`Dec`, `Ave`) | VERIFIED |
| Business key | see [Grain and identity](#grain-and-identity) | Proposed |
| Historical availability | 2018-01 → latest in this table; earlier years only as separate backcast tables | VERIFIED |
| Update frequency | Monthly, ~5th day after the reference month | VERIFIED |
| Timezone | Asia/Manila (`+08:00` in API timestamps) | VERIFIED |
| Pagination | None | VERIFIED |
| Rate limits | 30 calls / 10 s; 1,000 cells advertised (not enforced) | VERIFIED advertised |
| Revisions | Possible, undocumented in API; table-level update timestamp only | ASSUMED |
| Null behavior | `".."` | VERIFIED |
| Source reliability | Cloudflare in front; json-stat2 broken; silent 200 on bad selections | VERIFIED |
| Incremental strategy | Scoped full snapshot + diff ([incremental-loading](../../pipelines/incremental-loading.md#psa-cpi)) | Proposed |
| Backfill strategy | Year-range selection within the table ([backfills](../../pipelines/backfills.md#psa-cpi)) | Proposed |
| Schema evolution risk | **High** for labels/positional codes; **certain** at next rebase | VERIFIED + ASSUMED |
| Terms of use | CC BY 4.0 (PSA site); attribute PSA | VERIFIED (FAQ) |

### M1 scope selection (recommended option C)

- **Geography:** `PHILIPPINES` + the 19 region-level entries (NCR, AONCR aggregate, 16 regions + BARMM, NIR).
- **Commodity:** `0 - ALL ITEMS` + the 13 divisions (`01`…`13`).
- **Time:** **2026 onward only** (owner decision, M1B, 2026-09-28), all 13 periods. Earlier years
  are out of scope, and a `start` before 2026 is rejected.
  Consequence: computing 2026 YoY inflation needs 2025 CPI, so the planned published-vs-computed
  reconciliation (M2) cannot cover 2026 months unless 2025 is brought back into scope.
  Published YoY (table `0012M4ACP23`) is unaffected.
- **Volume:** 20 × 14 × 13 = 3,640 cells per year (live-verified for 2026).

Why not national only (A): same code path, since geography is just a filter. National only would hide the hardest real problem (NIR, label-based geography identity) and give up a stated use case.
Why not everything (B+): provinces/cities and 340 sub-divisions multiply volume ~25× and increase `..` gaps without introducing a new engineering concept. They can be added by widening the selection.
The YoY table `0012M4ACP23` is deferred to M2 as the reconciliation dataset.

### Grain and identity

Four different things, never conflated:

| Concept | Identified by | Example |
|---|---|---|
| **Business identity** of an observation | `source_table_id, geography_name, commodity_code, ref_year, ref_period` | `0012M4ACP22, Region VI (Western Visayas), 01, 2023, Jan` |
| **Source record version** | business identity + the run in which a changed value was first observed | value 120.3 first seen in run X |
| **Ingestion event** | `run_id` | one execution of `ingest(dataset, start, end)` |
| **Raw payload identity** | SHA-256 of response bytes (plus request body) | one POST response |

Key components and why:

- `source_table_id`: base year, measure, and geography-code vintage are table-level. Hazard 5 shows the same label means different geography in another table.
- `geography_name`: the label with the `.` indentation stripped. There is no stable code (hazard 1). It is exact-match against the contract's accepted list.
- `commodity_code`: the prefix before `" - "`. It is unique within the table and survived the observed case change (hazard 7). The name is an attribute, not identity.
- `ref_year`, `ref_period`: the `Year` / `Period` **labels**, never codes (hazard 2). `Ave` stays a distinct period. Staging splits it into `ref_month` vs annual average.
- **Excluded:** positional codes (unstable; kept only for diagnostics), base year and measure (functionally dependent on the table id; stored as checked attributes), title (changes monthly).

### Source contract (proposed, from observed responses)

Checked in this order on every run. Any failure **fails the run** unless marked otherwise.

| # | Check | On failure |
|---|---|---|
| 1 | Metadata GET: HTTP 200, JSON, variables exactly `{Geolocation, Commodity Description, Year, Period}` | FAIL. A missing, renamed, or **additional** variable is breaking, because an extra variable changes the grain |
| 2 | Title contains `2018=100` | FAIL (rebase/table change) |
| 3 | Every in-scope geography name and commodity code is present in metadata; resolve positional codes **from labels on every run** | FAIL, naming missing labels |
| 4 | Commodity labels parse as `^(\d+(\.\d+)*) - (.+)$`; codes unique; geography names unique | FAIL |
| 5 | Year labels are 4-digit; Period labels ∈ `{Jan…Dec, Ave}` | FAIL |
| 6 | Data POST: HTTP 200, `application/json`, BOM-tolerant JSON with `columns`, `data` | 404/HTML → FAIL (query or table problem) |
| 7 | `columns` = the 4 dimensions + exactly 1 contents column | FAIL |
| 8 | **Row count = product of selection sizes**, and every key tuple is unique and within the selection | FAIL (catches silent empty and partial responses) |
| 9 | Each value is `".."` or matches `^-?\d+(\.\d+)?$` | QUARANTINE the cell; FAIL if > threshold (start 1%) |
| 10 | Numeric CPI > 0 | QUARANTINE |
| 11 | A previously numeric value is now `".."` | QUARANTINE (flag as suspicious, not a revision) |
| — | Out-of-scope labels appearing in metadata (new province, new commodity) | WARN only; the scope is explicit |
| — | Empty response for a non-empty selection | Covered by #8 → FAIL |

**Implemented (M1B):** `phcol.psa.cpi`, `CONTRACT_VERSION = 1`, recorded in every run's manifest.
The out-of-scope baseline for check "—" (warn only) is `src/phcol/psa/cpi_known_labels.json`
(120 geography names, 354 commodity codes, from the verified M1A metadata). Update it together with
`CONTRACT_VERSION` after reviewing a PSA change. Structural rule ids appear in
`ContractViolation` messages (`variables`, `title`, `unique_labels`, `year_labels`, `period_labels`,
`scope_labels`, `columns`, `row_count`, `malformed_json`, …). Isolated malformed and non-positive
values are quarantined as `invalid_value` and `non_positive_value`; available-to-`..` regressions
are quarantined as `value_disappeared`. A run rolls back when quarantined cells exceed 1%.

Types: value parsed as `Decimal` and compared **numerically** (`Decimal("97.200000000000") == Decimal("97.2")`), so padding drift (hazard 6) is never a revision (see [idempotency](../../pipelines/idempotency.md)). `".."` → `NULL` value with `value_status = 'not_available'`. It is never a zero.
