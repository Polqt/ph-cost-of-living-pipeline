# Source Documentation

One file per source: [psa.md](psa.md), [bsp.md](bsp.md), [doe.md](doe.md).
These files are the project's memory of how each source actually behaves. Code must not assume
anything about a source that isn't written here.

## Evidence rules

Every fact carries one tag:

| Tag | Meaning | Allowed to drive implementation? |
|---|---|---|
| **VERIFIED** | Observed directly, with evidence: URL, date checked, sample file in tests/fixtures or a quoted doc | Yes |
| **ASSUMED** | Believed from memory, secondary sources, or common patterns | Only behind validation that would catch it being wrong |
| **UNKNOWN** | Not known | No |
| **NEEDS INVESTIGATION** | Unknown and blocking a milestone | No, investigate first |

A VERIFIED fact needs a date. Sources change, so re-verify when a contract breaks.

## Template

Copy this for each **dataset** (a source can have several).

```markdown
### Dataset: <name>

| Field | Value | Tag | Evidence |
|---|---|---|---|
| Owner | agency / office | | |
| Dataset | what it measures | | |
| Official location | URL of landing page (not guessed endpoints) | | |
| Access method | API / file download / HTML / PDF | | |
| Format | JSON / CSV / XLSX / PX / PDF | | |
| Expected schema | fields + types, or link to contract | | |
| Grain | one row = … | | |
| Business key | columns | | |
| Historical availability | earliest period | | |
| Update frequency | and typical release lag | | |
| Timezone | of timestamps/dates | | |
| Pagination | | | |
| Rate limits | documented or observed | | |
| Revisions/corrections | does it revise? how signalled? | | |
| Null behavior | how missing values appear (blank, "..", "-", 0?) | | |
| Source reliability | uptime, blocking, format drift observed | | |
| Known limitations | | | |
| Incremental strategy | see pipelines/incremental-loading.md | | |
| Backfill strategy | see pipelines/backfills.md | | |
| Schema evolution risk | low/med/high + why | | |
| Terms of use | licence / attribution / scraping policy | | |
```

"Terms of use" is added to the requested field list because it can block a source entirely.
