# PSA OpenSTAT test fixtures

**TEST FIXTURES, not production raw data.** These files were captured manually during M1A source
verification (2026-09-27/28, PH time) and are used only by contract and parsing tests. The production raw
layer is written by the pipeline to the landing zone (see `docs/pipelines/ingestion.md`), never here.

Every file is **byte-identical** to the HTTP response body received (including the UTF-8 BOM on
data responses). Do not reformat them; the formatting is part of what tests must handle.

Source: Philippine Statistics Authority, OpenSTAT (https://openstat.psa.gov.ph). PSA site content is
licensed CC BY 4.0 per the PSA CPI FAQ page. Attribution: "Source: Philippine Statistics Authority (PSA)".

Base URL: `https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/2M/PI/CPI/2018NEW/`

| File | Request | What it shows |
|---|---|---|
| `0012M4ACP22_metadata.json` | `GET 0012M4ACP22.px` | Table variables: positional value codes + labels (120 geographies, 354 commodities, years 2018–2026, 13 periods incl. `Ave`) |
| `0012M4ACP22_data_sample.json` | `POST 0012M4ACP22.px` with `…data_sample.request.json` | `format: json`; 2 geos × 2 commodities × 2025–2026 × 13 periods = 104 rows; `..` for unpublished months and 2026 `Ave` |
| `0012M4ACP22_data_sample.px` | `POST` with `…data_sample_px.request.json` | Same selection in PX format; carries `LAST-UPDATED`, `NEXT-UPDATE`, `UPDATE-FREQUENCY`, `NOTEX` |
| `0012M4ACP22_jsonstat2_broken.json` | Same selection, `format: json-stat2`, but Year codes sent as `"2025","2026"` | HTTP 200 with a zero-size Year dimension and a single bogus value. Shows the silent-failure mode. (With valid codes json-stat2 still returned one value; json-stat2 is unusable on this server.) |
| `0012M4ACP22_invalid_value_code.json` | `POST` with `…invalid_value_code.request.json` (Geolocation `"999"`) | HTTP 200 with `"data": []`. Invalid selections are **not** rejected |
| `2018NEW_listing.json` | `GET DB/2M/PI/CPI/2018NEW` (captured 2026-09-28, M1B) | Folder listing: table ids, titles, `updated` stamps (`0012M4ACP22` → `2026-09-04T09:26:28`). No BOM. Served by the fake PXWeb in tests |
| `0012M4ACP23_metadata.json` | `GET 2018NEW/0012M4ACP23.px` | Published YoY inflation table. Same dimensions, but **Year codes start at 2019**, so code `"7"` means a different year than in ACP22 |
| `0012M4ACP23_data_sample.json` | `POST` with `…ACP23_data_sample.request.json` | National all-items YoY 2025–2026 |
