# Incremental Loading

**Assume no public dataset is immutable.** Official statistics get revised, rebased, and republished.

## Per-dataset strategy (fill in for every dataset)

| Item | Question |
|---|---|
| Full refresh | Can we fetch all history in one request, or in chunks? How long does it take? |
| Incremental | Which periods does a routine run request? |
| Watermark | Which column or period, stored where? |
| Late-arriving data | Can a period appear later than expected? |
| Corrections/revisions | Which past periods can change, and for how long? |
| Replay | Can we rebuild from preserved payloads alone? |

## Default strategy: watermark + lookback

Because revisions are assumed possible:

```text
start = watermark - lookback_window     # re-fetch recent periods to catch revisions
end   = latest period expected to be published
```

- **Watermark** = latest period successfully loaded, derived from `raw` (e.g. `max(period)`), not from a separate state file that can drift.
- **Lookback window** per dataset. Start generous (e.g. several months for CPI) and tighten once revision behavior is VERIFIED.
- Re-fetched periods whose values are unchanged produce no new versions (see [idempotency](idempotency.md)). The payload checksum can short-circuit the whole load.

## When full refresh is simpler

If a dataset's full history is small and fetchable in one request, **full refresh every run
is a valid incremental strategy.** It catches all revisions for free. Choose it deliberately
and document it. Do not build watermark logic for data that doesn't need it.

## PSA CPI

Evidence: [psa.md](../data/sources/psa.md). There is no per-cell update time, and no server-side
"changed since" filter. The table-level `LAST-UPDATED` is the only change signal, and it doesn't
say which cells changed. The M1 scope is ~33k cells.

| Strategy | Verdict |
|---|---|
| Latest period only | ✗ Misses revisions and recompiled history (NIR was back-filled to 2018) |
| Period range + lookback window | ✗ Workable, but the lookback length is a guess (revision behavior UNKNOWN) and it still needs diffing |
| Periodic historical reconciliation on top of lookback | ✗ Two code paths for a problem one path solves |
| **Full scoped snapshot + diff against current versions** | ✓ **Recommended.** ~33 requests at 1,000 cells, under a minute at 1 req/s. Catches every revision at any depth with one code path |
| Full metadata refresh | ✓ Required every run anyway: positional codes must be resolved from labels each time |
| Skip the run when `LAST-UPDATED` is unchanged | Optional optimization, and only a hint. Never trusted for correctness |

- **Watermark:** not needed to choose what to extract. `max(ref_year, ref_period)` of non-`..` current versions is still derived from `raw` for freshness.
- **Scheduling hint:** PX `NEXT-UPDATE` gives the next release date (~5th of the month).
- Revisit if the scope grows ~30× (provinces × all items): a year-range lookback could then replace the full snapshot.

## Rebasing is not a revision

A CPI base-year change produces a whole new series. It is loaded as new data with its own
`base_year` in the business key. It never overwrites old-base values. See [contracts](../data/contracts.md#change-handling).
