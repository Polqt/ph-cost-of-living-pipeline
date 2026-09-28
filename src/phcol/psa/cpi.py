import itertools
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from phcol.core.errors import ContractViolation, InvalidRequest

DATASET = "psa_cpi_2018_newgeo"
SOURCE_TABLE_ID = "0012M4ACP22"
FOLDER = "2M/PI/CPI/2018NEW"
TABLE_FILE = f"{SOURCE_TABLE_ID}.px"
TITLE_MARK = "2018=100"

GEO, COMMODITY, YEAR, PERIOD = "Geolocation", "Commodity Description", "Year", "Period"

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


def split_commodity(label: str) -> tuple[str, str]:
    """'01.1.1.12 - Rice' -> ('01.1.1.12', 'Rice')."""
    code, sep, name = label.partition(" - ")
    if not sep or not code:
        raise ContractViolation("commodity_label", f"cannot parse commodity label {label!r}")
    return code, name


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


def decode_json(payload: bytes, what: str) -> Any:
    try:
        return json.loads(payload.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ContractViolation("malformed_json", f"{what}: {e}") from None


def resolve_metadata(payload: bytes) -> ResolvedTable:
    meta = decode_json(payload, "table metadata")
    try:
        variables = {
            v["code"]: dict(zip(v["values"], v["valueTexts"], strict=True))
            for v in meta["variables"]
        }
        title = str(meta["title"])
    except (KeyError, TypeError, ValueError) as e:
        raise ContractViolation("metadata_shape", f"unexpected metadata structure: {e}") from None
    for code in (GEO, COMMODITY, YEAR, PERIOD):
        if code not in variables:
            raise ContractViolation(
                "variables", f"variable {code!r} missing; got {sorted(variables)}"
            )

    by_name = {geography_name(label): pos for pos, label in variables[GEO].items()}
    by_commodity = {split_commodity(label)[0]: pos for pos, label in variables[COMMODITY].items()}
    missing = [g for g in GEOGRAPHIES if g not in by_name] + [
        c for c in COMMODITY_CODES if c not in by_commodity
    ]
    if missing:
        raise ContractViolation("scope_labels", f"in-scope labels missing from metadata: {missing}")

    return ResolvedTable(
        title=title,
        geography_codes={g: by_name[g] for g in GEOGRAPHIES},
        commodity_codes={c: by_commodity[c] for c in COMMODITY_CODES},
        years=list(variables[YEAR].values()),
        year_codes={label: pos for pos, label in variables[YEAR].items()},
        period_codes={label: pos for pos, label in variables[PERIOD].items()},
        labels=variables,
    )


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

    @property
    def value_status(self) -> str:
        return "not_available" if self.value is None else "available"


def parse_part(payload: bytes, plan: QueryPlan, table: ResolvedTable) -> list[Observation]:
    """Validate one data response against its plan and normalize every cell."""
    doc = decode_json(payload, "data response")
    try:
        rows = [(r["key"], r["values"]) for r in doc["data"]]
    except (KeyError, TypeError) as e:
        raise ContractViolation("data_shape", f"unexpected data structure: {e}") from None
    if len(rows) != len(plan.cells):
        # PXWeb answers invalid selections with 200 + empty/partial data (psa.md hazard 3).
        raise ContractViolation("row_count", f"expected {len(plan.cells)} cells, got {len(rows)}")

    observations = []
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
        if raw_value == NOT_AVAILABLE:
            value = None
        elif NUMERIC.fullmatch(raw_value):
            value = Decimal(raw_value)
        else:
            raise ContractViolation("value", f"{cell}: non-numeric value {raw_value!r}")
        observations.append(Observation(cell, value, raw_value, geo_label, commodity_label, name))

    if len({o.cell for o in observations}) != len(observations):
        raise ContractViolation("data_key", "duplicate cells in response")
    return observations


def table_updated(listing: bytes) -> str:
    """The table's `updated` stamp from its OpenSTAT folder listing (release correlation only)."""
    for entry in decode_json(listing, "folder listing"):
        if entry.get("id") == TABLE_FILE:
            return str(entry["updated"])
    raise ContractViolation("listing", f"{TABLE_FILE} not found in folder listing")


def years_in_scope(available: list[str], start: str | None, end: str | None) -> list[str]:
    """Whole years (PXWeb selects Year x Period) within [start, end] and >= FIRST_YEAR."""
    first = int(start[:4]) if start else FIRST_YEAR
    if first < FIRST_YEAR:
        raise InvalidRequest(f"start {start} is before the dataset scope ({FIRST_YEAR} onward)")
    last = int(end[:4]) if end else None
    return [y for y in available if int(y) >= first and (last is None or int(y) <= last)]
