# Source: Department of Energy (DOE)

**Milestone:** M4 (later source) · **Datasets of interest:** gasoline, diesel, kerosene pump prices.
Template and tags: [README](README.md).

> Later source. Do not design implementation around it yet. This file only records what must be
> learned before M4 is scoped.

## VERIFIED

_None yet._

## ASSUMED

| Claim | Why believed | Risk if wrong |
|---|---|---|
| DOE publishes retail pump price monitoring, possibly weekly. | Memory; not checked. | Grain and schedule wrong. |
| Publications may be documents (e.g. PDF) rather than structured data. | Memory; not checked. | Needs document extraction, a much harder and more fragile pipeline. |
| Prices may be reported as ranges (min/max) or by area/brand, with better coverage for Metro Manila than elsewhere. | Memory; not checked. | Measure definition and geography dimension. |

## UNKNOWN

Everything in the [template](README.md#template): access, format, grain, geography, history, revisions, terms.

## NEEDS INVESTIGATION (before M4 scoping)

1. **Feasibility.** Is there any structured or reliably parseable publication? If it is PDF-only with a varying layout, write an ADR on whether M4 is worth it or needs an alternative source.
2. **Grain and measures.** Per product × area × brand × week? Min/max/common price?
3. **Geography.** Does it align with PSA geography codes?
4. **History depth.**
5. **Terms of use.**
