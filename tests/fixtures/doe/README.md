# DOE PDF fixtures

These are byte-exact copies of official DOE NCR reports downloaded on 2026-10-01 UTC. They are
captured source payloads for deterministic parser tests, not normalized or trimmed.

| Fixture | Official source URL | Report period | Bytes | SHA-256 |
|---|---|---:|---:|---|
| `ncr-2020-12-03.pdf` | <https://prod-cms.doe.gov.ph/documents/d/oimb/petro_ncr_2020_dec_03-pdf> | 2020-12-03 (as of) | 217,582 | `fb2d6608b6fe8fa9ff37bc381cc8ff3b0ce1b6453cda49d3df8382a6bfb57581` |
| `ncr-2026-07-28.pdf` | <https://prod-cms.doe.gov.ph/documents/d/guest/ncr-price-monitoring-07282026-pdf> | 2026-07-28 through 2026-08-03 | 132,649 | `3f77f1517cd98882b3d668b59347ecbd879cef443c00486361c503d7a205b54f` |

The reports expose RON 100, RON 97, RON 95, RON 91, DIESEL, DIESEL PLUS, and KEROSENE. Both
contain `COMMON PRICE` and `#N/A`; the 2026 PDF also has visibly blank `COMMON PRICE` cells.
Observed 2020 area labels: Caloocan City, Quezon City, Manila, Pasig City, Taguig Cty, Makati City,
Parañaque City, and Muntinlupa City. Observed 2026 labels add Pasay City, Marikina City,
Valenzuela City, and Navotas City; the source spells Taguig as `Taguig Cty` in both samples.
The unit is not printed beside the sampled tables, so their numeric values are not approved for
warehouse loading yet. See [DOE source findings](../../../docs/data/sources/doe.md).
