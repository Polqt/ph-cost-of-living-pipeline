# Source: Bangko Sentral ng Pilipinas (BSP)

**Milestone:** M2 · **Dataset of interest:** USD/PHP exchange rate.
Template and tags: [README](README.md).

> Nothing here has been verified in this repository yet.

## VERIFIED

_None yet._

## ASSUMED

| Claim | Why believed | Risk if wrong |
|---|---|---|
| BSP publishes USD/PHP rates on its website, possibly as downloadable spreadsheets. | Memory; not checked. | May need HTML scraping or may not be automatable. |
| Rates are published per business day, with no values on weekends and holidays. | Typical for central-bank reference rates. | Gap handling and the calendar dimension are wrong. |
| There may be more than one rate concept (e.g. a reference rate vs a closing or weighted-average rate, daily vs monthly averages). | Common central-bank practice. | Choosing the wrong series; mixing series. |

## UNKNOWN

- Access method, URLs, file structure, field names.
- Which rate series is authoritative for "PHP vs USD" analysis.
- Historical depth.
- Publication time and timezone.
- Whether historical values are ever revised.
- Terms of use for automated retrieval.

## NEEDS INVESTIGATION (blocks BSP part of M2)

1. **Series selection.** List the available USD/PHP series and pick one with an ADR-sized justification. Document the definition exactly as BSP states it.
2. **Access method + sample payload.**
3. **Grain.** Proposed: one row per series × rate date. Confirm.
4. **File layout stability.** If the source is a spreadsheet, is the layout stable (header rows, merged cells, sheet names)? This is the main schema-evolution risk.
5. **Revisions.**

## Open questions for the owner

- CPI is monthly and FX is daily. Cross-source marts need a monthly FX aggregate: average, end-of-period, or both? **Recommendation:** keep daily in staging and compute both monthly measures in intermediate, documenting which one each mart uses.
