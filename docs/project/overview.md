# Project Overview

## Problem

Philippine cost-of-living signals are spread across agencies: CPI and inflation from PSA, exchange
rates from BSP, fuel prices from DOE. Each agency publishes on its own schedule and in its own format,
and may revise past figures. Answering a cross-cutting question ("did the peso's fall show up in fuel
prices before it showed up in CPI?") means collecting, reconciling, and trusting data from all of
them. Doing that by hand is slow and hard to reproduce.

## Purpose

Build a data platform that collects these sources reliably, keeps an auditable raw copy, validates
the data against explicit contracts, and models it for analysis.

It is also a portfolio project. The engineering (correctness, idempotency, backfills, data quality,
observability) matters more than the number of tools used.

## Goals

- Ingest PSA CPI/inflation, BSP USD/PHP, and later DOE fuel prices from official sources.
- Preserve raw source payloads so any load can be replayed or audited.
- Detect bad or changed source data instead of loading it silently.
- Model the data into documented, tested analytical tables with explicit grain.
- Make historical backfills and reruns routine and safe.
- Keep the system small enough for one person to understand and operate.

## Non-goals

- Real-time or streaming data. The sources publish daily at the fastest (unverified).
- Forecasting or econometric modeling. The platform provides clean data; analysis sits on top.
- Scraping unofficial or third-party aggregators as a primary source.
- Multi-tenant, high-availability, or large-scale infrastructure.
- A polished public product. BI comes late and is lightweight.

## Target users

- **The project owner**, as engineer and analyst.
- **Reviewers of the portfolio**, who should be able to read the docs and code and follow the decisions.
- **Analysts** who want trustworthy, queryable Philippine price data (hypothetical, but they shape the marts).

## Analytical use cases

| Use case | Needs |
|---|---|
| National CPI and inflation trend | PSA CPI time series |
| Regional inflation comparison | PSA CPI by region (availability unverified) |
| PHP vs USD performance | BSP USD/PHP series |
| Fuel price trends | DOE pump prices (M4) |
| Cross-source movement (FX vs fuel vs CPI) | Common time grain and conformed date dimension |

## Success criteria

- A reviewer can clone the repo, start it locally, and load real data with documented commands.
- Rerunning any ingestion for the same period produces no duplicate business records.
- A backfill for any supported dataset and date range runs without code changes.
- Source schema breakage fails loudly with a clear message. It never silently corrupts marts.
- Every mart has a documented grain and passing tests.
- Every significant architecture choice has an ADR.
