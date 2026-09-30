import functools
import itertools
import json
import logging
import re
from dataclasses import dataclass
from decimal import Decimal
from importlib.resources import files
from typing import Any

from phcol.core.errors import ContractViolation, InvalidRequest

DATASET = "psa_cpi_2018_newgeo"
SOURCE_TABLE_ID = "0012M4ACP22"
FOLDER = "2M/PI/CPI/2018NEW"
TABLE_FILE = f"{SOURCE_TABLE_ID}.px"
TITLE_MARK = "2018=100"

GEO, COMMODITY, YEAR, PERIOD = "Geolocation", "Commodity Description", "Year", "Period"
VARIABLES = (GEO, COMMODITY, YEAR, PERIOD)
DIMENSION, TIME, CONTENTS = "d", "t", "c"  # PXWeb json column types
CONTRACT_VERSION = 1  # bump when the contract or cpi_known_labels.json changes

# M1 scope (psa.md "M1 scope selection"): national + region-level, all items + divisions.
GEOGRAPHIES = (
    "PHILIPPINES",
    "National Capital Region (NCR)",
    "Areas Outside National Capital Region (AONCR)",
    "Cordillera Administrative Region (CAR)",
    "Region I (Ilocos Region)",
    "Region II (Cagayan Valley)",
    "Region III (Central Luzon)",
    "Region IV-A (CALABARZON)",
    "MIMAROPA Region",
    "Region V (Bicol Region)",
    "Region VI (Western Visayas)",
    "Region VII (Central Visayas)",
    "Region VIII (Eastern Visayas)",
    "Region IX (Zamboanga Peninsula)",
    "Region X (Northern Mindanao)",
    "Region XI (Davao Region)",
    "Region XII (SOCCSKSARGEN)",
    "Bangsamoro Autonomous Region in Muslim Mindanao (BARMM)",
    "Region XIII (Caraga)",
    "Negros Island Region (NIR)",
)
COMMODITY_CODES = ("0", *(f"{i:02d}" for i in range(1, 14)))
FIRST_YEAR = 2026  # owner decision (M1B): only 2026 onward is ingested; earlier years out of scope
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
PERIODS = (*MONTHS, "Ave")  # "Ave" = annual average, a distinct period, not a month

MAX_CELLS = 1000  # advertised PXWeb maxValues (not enforced when observed; we honor it anyway)
GEOS_PER_QUERY = MAX_CELLS // (len(COMMODITY_CODES) * len(PERIODS))  # 5 -> 910 cells


@dataclass(frozen=True, order=True)
class Cell:
    """Business identity of one observation within this dataset's source table."""

    geography_name: str
    commodity_code: str
    ref_year: int
    ref_period: str


@dataclass(frozen=True)
class QueryPlan:
    body: bytes  # exact POST body; landed next to its response
    cells: frozenset[Cell]  # what the response must contain, in labels


def geography_name(label: str) -> str:
    """'..Region VI (Western Visayas)' -> 'Region VI (Western Visayas)' (dots mark hierarchy)."""
    return label.lstrip(".").strip()


COMMODITY_LABEL = re.compile(r"(?P<code>\d+(?:\.\d+)*) - (?P<name>.+)")


def split_commodity(label: str) -> tuple[str, str]:
    """'01.1.1.12 - Rice' -> ('01.1.1.12', 'Rice')."""
    match = COMMODITY_LABEL.fullmatch(label)
    if not match:
        raise ContractViolation("commodity_label", f"cannot parse commodity label {label!r}")
    return match["code"], match["name"]


@dataclass(frozen=True)
class ResolvedTable:
    """Label <-> positional-code maps for one metadata snapshot. Codes are never identity."""

    title: str
    geography_codes: dict[str, str]  # in-scope name -> positional code
    commodity_codes: dict[str, str]  # in-scope commodity code -> positional code
    years: list[str]  # year labels, table order
    year_codes: dict[str, str]  # year label -> positional code
    period_codes: dict[str, str]  # period label -> positional code
    labels: dict[str, dict[str, str]]  # variable -> positional code -> raw label (all values)
    warnings: tuple[str, ...]  # out-of-scope labels not in the verified contract list (non-fatal)


def decode_json(payload: bytes, what: str) -> Any:
    try:
        return json.loads(payload.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ContractViolation("malformed_json", f"{what}: {e}") from None


def resolve_metadata(payload: bytes) -> ResolvedTable:
    """Enforce the metadata contract (psa.md "Source contract", checks 1-5) and map labels."""
    meta = decode_json(payload, "table metadata")
    try:
        variables = {
            v["code"]: dict(zip(v["values"], v["valueTexts"], strict=True))
            for v in meta["variables"]
        }
        title = str(meta["title"])
        duplicated_codes = [
            v["code"] for v in meta["variables"] if len(set(v["values"])) != len(v["values"])
        ]
    except (KeyError, TypeError, ValueError) as e:
        raise ContractViolation("metadata_shape", f"unexpected metadata structure: {e}") from None
    if duplicated_codes:
        raise ContractViolation(
            "unique_codes", f"duplicate positional codes in variables {duplicated_codes}"
        )
    if set(variables) != set(VARIABLES):
        # Missing, renamed or ADDITIONAL variables all change the grain.
        raise ContractViolation(
            "variables", f"expected variables {list(VARIABLES)}, got {list(variables)}"
        )
    if TITLE_MARK not in title:
        raise ContractViolation("title", f"title lacks {TITLE_MARK!r} (rebase?): {title!r}")

    names = [geography_name(label) for label in variables[GEO].values()]
    codes = [split_commodity(label)[0] for label in variables[COMMODITY].values()]
    duplicates = sorted(
        {x for x in names if names.count(x) > 1} | {x for x in codes if codes.count(x) > 1}
    )
    if duplicates:
        raise ContractViolation(
            "unique_labels", f"duplicate geography/commodity labels: {duplicates}"
        )
    bad_years = [y for y in variables[YEAR].values() if not re.fullmatch(r"\d{4}", y)]
    if bad_years:
        raise ContractViolation("year_labels", f"non 4-digit year labels: {bad_years}")
    if sorted(variables[PERIOD].values()) != sorted(PERIODS):
        raise ContractViolation(
            "period_labels",
            f"expected periods {list(PERIODS)}, got {list(variables[PERIOD].values())}",
        )

    by_name = dict(zip(names, variables[GEO], strict=True))
    by_commodity = dict(zip(codes, variables[COMMODITY], strict=True))
    missing = [g for g in GEOGRAPHIES if g not in by_name] + [
        c for c in COMMODITY_CODES if c not in by_commodity
    ]
    if missing:
        raise ContractViolation("scope_labels", f"in-scope labels missing from metadata: {missing}")

    known = _known_labels()
    warnings = [
        f"new geography label (out of scope): {n!r}"
        for n in names
        if n not in known["geography_names"]
    ]
    warnings += [
        f"new commodity code (out of scope): {c!r}"
        for c in codes
        if c not in known["commodity_codes"]
    ]

    return ResolvedTable(
        title=title,
        geography_codes={g: by_name[g] for g in GEOGRAPHIES},
        commodity_codes={c: by_commodity[c] for c in COMMODITY_CODES},
        years=list(variables[YEAR].values()),
        year_codes={label: pos for pos, label in variables[YEAR].items()},
        period_codes={label: pos for pos, label in variables[PERIOD].items()},
        labels=variables,
        warnings=tuple(warnings),
    )


# Static package data (verified contract baseline), read once per process.
@functools.cache
def _known_labels() -> dict[str, frozenset[str]]:
    data = json.loads(files("phcol.psa").joinpath("cpi_known_labels.json").read_text("utf-8"))
    return {k: frozenset(data[k]) for k in ("geography_names", "commodity_codes")}


def _query_body(
    geo_codes: list[str], commodity_codes: list[str], year_code: str, period_codes: list[str]
) -> bytes:
    def item(code: str, values: list[str]) -> dict[str, Any]:
        return {"code": code, "selection": {"filter": "item", "values": values}}

    query = [
        item(GEO, geo_codes),
        item(COMMODITY, commodity_codes),
        item(YEAR, [year_code]),
        item(PERIOD, period_codes),
    ]
    return json.dumps({"query": query, "response": {"format": "json"}}).encode()


def plan_queries(table: ResolvedTable, years: list[str]) -> list[QueryPlan]:
    """One query per year x group of geographies, each <= MAX_CELLS. Whole years, all periods."""
    missing = [p for p in PERIODS if p not in table.period_codes]
    if missing:
        raise ContractViolation("period_labels", f"period labels missing from metadata: {missing}")
    commodity_codes = [table.commodity_codes[c] for c in COMMODITY_CODES]
    period_codes = [table.period_codes[p] for p in PERIODS]
    plans = []
    for year in years:
        for group in itertools.batched(GEOGRAPHIES, GEOS_PER_QUERY, strict=False):
            body = _query_body(
                [table.geography_codes[g] for g in group],
                commodity_codes,
                table.year_codes[year],
                period_codes,
            )
            plans.append(plan_from_request(body, table))
    return plans


def plan_from_request(body: bytes, table: ResolvedTable) -> QueryPlan:
    """Rebuild the expected cell set from a landed request body (positional codes -> labels)."""
    selection: dict[str, list[str]] = {}
    for q in decode_json(body, "request")["query"]:
        sel = q["selection"]
        all_values = sel["filter"] == "all"
        selection[q["code"]] = list(table.labels[q["code"]]) if all_values else sel["values"]
    try:
        geos = [geography_name(table.labels[GEO][c]) for c in selection[GEO]]
        commodities = [split_commodity(table.labels[COMMODITY][c])[0] for c in selection[COMMODITY]]
        years = [int(table.labels[YEAR][c]) for c in selection[YEAR]]
        periods = [table.labels[PERIOD][c] for c in selection[PERIOD]]
    except (KeyError, ValueError) as e:
        raise ContractViolation("request_codes", f"request code not in metadata: {e}") from None
    cells = frozenset(itertools.starmap(Cell, itertools.product(geos, commodities, years, periods)))
    return QueryPlan(body=body, cells=cells)


NOT_AVAILABLE = ".."  # PSA table notes: "[..] Data not available"
NUMERIC = re.compile(r"-?\d+(\.\d+)?")


@dataclass(frozen=True)
class Observation:
    cell: Cell
    value: Decimal | None  # None <=> ".."
    raw_value: str  # exactly as received, e.g. "128.4000000000000"
    geography_label_raw: str
    commodity_label_raw: str
    commodity_name: str
    source_table_id: str = SOURCE_TABLE_ID
    file_name: str = ""
    raw_record: dict[str, Any] | None = None

    @property
    def value_status(self) -> str:
        return "not_available" if self.value is None else "available"


@dataclass(frozen=True)
class QuarantinedCell:
    rule: str
    reason: str
    record: dict[str, Any]
    cell: Cell | None


def parse_part(
    payload: bytes,
    plan: QueryPlan,
    table: ResolvedTable,
    quarantined: list[QuarantinedCell] | None = None,
    file_name: str = "",
) -> list[Observation]:
    """Validate one data response against its plan and normalize every cell."""
    doc = decode_json(payload, "data response")
    try:
        columns = [(c["code"], c["type"]) for c in doc["columns"]]
        rows = [(r["key"], r["values"]) for r in doc["data"]]
    except (KeyError, TypeError) as e:
        raise ContractViolation("data_shape", f"unexpected data structure: {e}") from None
    dimensions = [code for code, kind in columns if kind in (DIMENSION, TIME)]
    contents = [code for code, kind in columns if kind == CONTENTS]
    if dimensions != list(VARIABLES) or len(contents) != 1:
        raise ContractViolation(
            "columns", f"expected dimensions {list(VARIABLES)} + 1 contents column, got {columns}"
        )
    if len(rows) != len(plan.cells):
        # PXWeb answers invalid selections with 200 + empty/partial data (psa.md hazard 3).
        raise ContractViolation("row_count", f"expected {len(plan.cells)} cells, got {len(rows)}")

    observations = []
    seen: set[Cell] = set()
    for key, values in rows:
        try:
            geo_code, commodity_pos, year_pos, period_pos = key
            (raw_value,) = values
            geo_label = table.labels[GEO][geo_code]
            commodity_label = table.labels[COMMODITY][commodity_pos]
            code, name = split_commodity(commodity_label)
            cell = Cell(
                geography_name(geo_label),
                code,
                int(table.labels[YEAR][year_pos]),
                table.labels[PERIOD][period_pos],
            )
        except (KeyError, ValueError, TypeError) as e:
            raise ContractViolation("data_key", f"cannot decode row {key!r}: {e}") from None
        if cell not in plan.cells:
            raise ContractViolation("data_key", f"row {cell} was not requested")
        if cell in seen:
            raise ContractViolation("data_key", "duplicate cells in response")
        seen.add(cell)
        if raw_value == NOT_AVAILABLE:
            value = None
        elif isinstance(raw_value, str) and NUMERIC.fullmatch(raw_value):
            value = Decimal(raw_value)
            if value <= 0:
                if quarantined is None:
                    raise ContractViolation("non_positive_value", f"{cell}: {raw_value!r}")
                quarantined.append(
                    QuarantinedCell(
                        "non_positive_value",
                        f"CPI must be > 0, got {raw_value!r}",
                        {"key": key, "values": values},
                        cell,
                    )
                )
                continue
        else:
            if quarantined is None:
                raise ContractViolation("invalid_value", f"{cell}: non-numeric value {raw_value!r}")
            quarantined.append(
                QuarantinedCell(
                    "invalid_value",
                    f"non-numeric value {raw_value!r}",
                    {"key": key, "values": values},
                    cell,
                )
            )
            continue
        observations.append(
            Observation(
                cell,
                value,
                raw_value,
                geo_label,
                commodity_label,
                name,
                file_name=file_name,
                raw_record={"key": key, "values": values},
            )
        )

    return observations


def table_updated(listing: bytes) -> str:
    """The table's `updated` stamp from its OpenSTAT folder listing (release correlation only)."""
    for entry in decode_json(listing, "folder listing"):
        if entry.get("id") == TABLE_FILE:
            return str(entry["updated"])
    raise ContractViolation("listing", f"{TABLE_FILE} not found in folder listing")


def years_in_scope(available: list[str], start: str | None, end: str | None) -> list[str]:
    """Whole years (PXWeb selects Year x Period) within [start, end] and >= FIRST_YEAR."""
    validate_range(start, end)
    first = int(start[:4]) if start else FIRST_YEAR
    latest = max(map(int, available))
    last = int(end[:4]) if end else latest
    if last > latest:
        logging.getLogger(__name__).info(
            "range_clamped", extra={"requested_end": end, "latest_year": latest}
        )
        last = latest
    years = [y for y in available if int(y) >= first and int(y) <= last]
    if not years:
        raise InvalidRequest(f"requested range contains no available years (latest: {latest})")
    return years


def validate_range(start: str | None, end: str | None) -> None:
    for name, value in (("start", start), ("end", end)):
        if value is not None and (not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value)):
            raise InvalidRequest(f"{name} must be a valid YYYY-MM date, got {value!r}")
    if start and end and start > end:
        raise InvalidRequest(f"start {start} is after end {end}")
    for name, value in (("start", start), ("end", end)):
        if value is not None and int(value[:4]) < FIRST_YEAR:
            raise InvalidRequest(
                f"{name} {value} is before the dataset scope ({FIRST_YEAR} onward); "
                "earlier history is in the PSA backcast tables"
            )
