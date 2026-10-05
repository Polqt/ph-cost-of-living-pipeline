# Source Documentation

One file per source: [psa.md](psa.md), [bsp.md](bsp.md), [doe.md](doe.md).
These files are the project's memory of how each source actually behaves. Code must not assume
anything about a source that isn't written here.

## Evidence rules

Every fact carries one tag:

| Tag | Meaning | Allowed to drive implementation? |
|---|---|---|
| **VERIFIED** | Directly observed source behavior/data with evidence: URL, date checked, fixture, or captured response | Yes, for the observed contract |
| **DOCUMENTED** | Explicitly stated by the source in an official publication; cite it and record when checked | Yes, for the source's stated definition or policy |
| **INFERRED** | A conclusion drawn from evidence, not guaranteed by the source | No, not as a source contract; validate or obtain approval before using it |
| **ANALYTICAL DECISION** | A project-selected interpretation or modeling policy | Only when approved in the relevant milestone spec or ADR |
| **ASSUMED** | Believed from memory, secondary sources, or common patterns | Only behind validation that would catch it being wrong |
| **UNKNOWN** | Not known | No |
| **NEEDS INVESTIGATION** | Unknown and blocking a milestone | No, investigate first |

Every source fact or analytical statement needs one tag. VERIFIED or DOCUMENTED findings need a
date and a citation. Sources change, so re-verify when a contract breaks. Use INFERRED for analysis,
not as a substitute for a source guarantee; use ANALYTICAL DECISION to keep modeling policy separate
from facts about the source.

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
