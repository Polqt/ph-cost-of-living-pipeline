"""Strict parser for the DOE NCR retail fuel price PDF reports."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PdfReadError

PRODUCTS = (
    "RON 100",
    "RON 97",
    "RON 95",
    "RON 91",
    "DIESEL",
    "DIESEL PLUS",
    "KEROSENE",
)
_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
_PRODUCT_SET = frozenset(PRODUCTS)
_PERIOD = re.compile(
    r"(?:as of\s+(?P<as_month>[A-Za-z]+)\s+(?P<as_day>\d{1,2}),\s*(?P<as_year>\d{4})"
    r"|week of\s+(?P<start_month>[A-Za-z]+)\s+(?P<start_day>\d{1,2})\s*[-\u2013]\s*"
    r"(?:(?P<end_month>[A-Za-z]+)\s+)?(?P<end_day>\d{1,2}),\s*(?P<year>\d{4}))",
    re.IGNORECASE,
)
_AREA_NAME = re.compile(r"^(?:Manila|[A-Za-zÀ-ÿ .'-]+\s+(?:City|Cty))$", re.IGNORECASE)
_PDF_PREFIX = b"%PDF-"
_KNOWN_BLANK_COMMON_PRICE_CELLS = {
    (date(2026, 7, 28), date(2026, 8, 3)): frozenset(
        {("Navotas City", "RON 100"), ("Navotas City", "RON 97")}
    )
}


class NcrParseError(ValueError):
    """Raised when the official PDF does not satisfy the supported contract."""


@dataclass(frozen=True)
class PdfTextFragment:
    """A text fragment with its PDF-page position, used by the pure row parser."""

    x: float
    y: float
    text: str
    page_number: int = 0


@dataclass(frozen=True)
class NcrObservation:
    area: str
    source_area_label: str
    product: str
    source_product_label: str
    source_measure_label: str
    common_price_token: str
    common_price: Decimal | None
    value_status: str


@dataclass(frozen=True)
class NcrReport:
    period_start: date
    period_end: date
    observations: tuple[NcrObservation, ...]


def parse_ncr_period(text: str) -> tuple[date, date]:
    """Parse the report's `as of` date or explicit weekly date range."""
    matches = list(_PERIOD.finditer(text))
    if not matches:
        raise NcrParseError("NCR report period is missing or ambiguous")

    periods: set[tuple[date, date]] = set()
    for match in matches:
        groups = match.groupdict()
        try:
            if groups["as_month"]:
                period = date(
                    int(groups["as_year"]),
                    _month_number(groups["as_month"]),
                    int(groups["as_day"]),
                )
                periods.add((period, period))
            else:
                start_month = _month_number(groups["start_month"] or "")
                end_month = _month_number(groups["end_month"] or groups["start_month"] or "")
                start = date(int(groups["year"]), start_month, int(groups["start_day"]))
                end = date(int(groups["year"]), end_month, int(groups["end_day"]))
                if end < start:
                    raise NcrParseError("NCR report period is ambiguous")
                periods.add((start, end))
        except (TypeError, ValueError) as error:
            if isinstance(error, NcrParseError):
                raise
            raise NcrParseError("NCR report period contains an invalid date") from error
    if len(periods) != 1:
        raise NcrParseError("NCR report period is missing or ambiguous")
    return next(iter(periods))


def validate_ncr_headers(text: str) -> None:
    """Fail closed when a report does not expose the expected table columns."""
    upper_text = text.upper()
    required = ("PRODUCT", "COMMON", "PRICE", "OVERALL RANGE")
    missing = [field for field in required if field not in upper_text]
    if missing:
        raise NcrParseError(f"DOE NCR PDF is missing expected table fields: {', '.join(missing)}")


def parse_ncr_observations(
    fragments: list[PdfTextFragment],
    *,
    blank_common_price_keys: frozenset[tuple[str, str]] = frozenset(),
) -> tuple[NcrObservation, ...]:
    """Parse each locality/product row and its final `COMMON PRICE` cell."""
    if not fragments:
        raise NcrParseError("NCR table extraction is empty")

    observations: list[NcrObservation] = []
    seen_keys: set[tuple[str, str]] = set()
    seen_areas: set[str] = set()
    for page_number in sorted({fragment.page_number for fragment in fragments}):
        page_fragments = [item for item in fragments if item.page_number == page_number]
        page_rows = _page_rows(page_fragments)
        if not page_rows:
            raise NcrParseError("NCR table page has no product rows")
        common_price_x = _common_price_column_x(page_fragments)
        common_price_label = _common_price_label(page_fragments, common_price_x)

        area_fragments = [
            item
            for item in page_fragments
            if item.x < 80 and _is_area_name(_normalize_area(item.text))
        ]
        area_groups = _groups_for_page(page_rows, area_fragments, page_number, seen_areas)
        for area, source_area_label, rows in area_groups:
            seen_areas.add(area)
            for product, row_y, source_product_label in rows:
                price_cell = [
                    item
                    for item in page_fragments
                    if abs(item.x - common_price_x) <= 15 and abs(item.y - row_y) <= 2.5
                ]
                unsupported = [
                    item.text.strip() for item in price_cell if not _is_price_token(item.text)
                ]
                if unsupported:
                    tokens = ", ".join(repr(token) for token in unsupported)
                    raise NcrParseError(
                        f"NCR common price cell contains unsupported common price token "
                        f"for {area} / {product}: {tokens}"
                    )
                prices = [item for item in price_cell if _is_price_token(item.text)]
                if len(prices) > 1:
                    raise NcrParseError(
                        f"NCR common price cell is ambiguous for {area} / {product}"
                    )
                if not prices and (area, product) not in blank_common_price_keys:
                    raise NcrParseError(f"NCR common price cell is missing for {area} / {product}")
                if not prices and any(
                    abs(item.y - row_y) <= 2.5 and _is_price_token(item.text)
                    for item in page_fragments
                ):
                    raise NcrParseError(
                        f"NCR populated row has a misaligned common price for {area} / {product}"
                    )
                # `#N/A` and the two explicitly verified blank cells mean not available.
                price_token = prices[0].text.strip() if prices else ""
                price_text = price_token.upper() if price_token else "#N/A"
                price = _parse_price(price_text, area, product)
                key = (area, product)
                if key in seen_keys:
                    raise NcrParseError(f"duplicate NCR business key: {area} / {product}")
                seen_keys.add(key)
                observations.append(
                    NcrObservation(
                        area=area,
                        source_area_label=source_area_label,
                        product=product,
                        source_product_label=source_product_label,
                        source_measure_label=common_price_label,
                        common_price_token=price_token,
                        common_price=price,
                        value_status="not_available" if price is None else "available",
                    )
                )
    if not observations:
        raise NcrParseError("NCR table extraction is empty")
    return tuple(observations)


def parse_ncr_report(payload: bytes) -> NcrReport:
    """Extract and validate the supported contract from a source-native DOE PDF."""
    if not payload.startswith(_PDF_PREFIX):
        raise NcrParseError("DOE NCR payload is not a PDF")
    try:
        reader = PdfReader(BytesIO(payload), strict=True)
        if reader.is_encrypted:
            raise NcrParseError("encrypted DOE NCR PDFs are unsupported")
        if not reader.pages:
            raise NcrParseError("DOE NCR PDF has no pages")
        page_texts: list[str] = []
        fragments: list[PdfTextFragment] = []
        for page_number, page in enumerate(reader.pages):
            page_texts.append(page.extract_text() or "")

            def capture(
                text: str,
                _cm: list[float],
                tm: list[float],
                _font: object,
                _size: float,
                current_page: int = page_number,
            ) -> None:
                if text.strip():
                    fragments.append(
                        PdfTextFragment(
                            x=float(tm[4]),
                            y=float(tm[5]),
                            text=text.strip(),
                            page_number=current_page,
                        )
                    )

            page.extract_text(visitor_text=capture)
    except NcrParseError:
        raise
    except (PdfReadError, ValueError, IndexError) as error:
        raise NcrParseError("DOE NCR PDF cannot be read") from error

    document_text = "\n".join(page_texts)
    validate_ncr_headers(document_text)
    period_start, period_end = parse_ncr_period(document_text)
    blank_price_keys = _KNOWN_BLANK_COMMON_PRICE_CELLS.get((period_start, period_end), frozenset())
    observations = parse_ncr_observations(fragments, blank_common_price_keys=blank_price_keys)
    return NcrReport(period_start, period_end, observations)


def _page_rows(fragments: list[PdfTextFragment]) -> list[tuple[str, float, str]]:
    rows: list[tuple[str, float, str]] = []
    for item in fragments:
        product = " ".join(item.text.upper().split())
        if 80 <= item.x <= 125 and product in _PRODUCT_SET:
            if any(abs(item.y - row_y) < 1 for _, row_y, _ in rows):
                raise NcrParseError("duplicate or overlapping DOE product rows")
            rows.append((product, item.y, item.text.strip()))
    rows.sort(key=lambda row: row[1], reverse=True)
    if len(rows) % len(PRODUCTS) != 0:
        raise NcrParseError("NCR product rows do not form complete expected product groups")
    for start in range(0, len(rows), len(PRODUCTS)):
        group = rows[start : start + len(PRODUCTS)]
        if tuple(product for product, _, _ in group) != PRODUCTS:
            raise NcrParseError("NCR product order or expected products changed")
    return rows


def _common_price_column_x(fragments: list[PdfTextFragment]) -> float:
    common_headers = [
        item for item in fragments if item.x > 100 and item.text.strip().upper() == "COMMON"
    ]
    price_headers = [
        item for item in fragments if item.x > 100 and item.text.strip().upper() == "PRICE"
    ]
    positions = {
        round(price.x, 1)
        for price in price_headers
        if any(abs(common.y - price.y) <= 15 for common in common_headers)
    }
    if len(positions) != 1:
        raise NcrParseError("NCR COMMON PRICE column is missing or ambiguous")
    return next(iter(positions))


def _common_price_label(fragments: list[PdfTextFragment], column_x: float) -> str:
    common_headers = [
        item for item in fragments if item.x > 100 and item.text.strip().upper() == "COMMON"
    ]
    price_headers = [
        item for item in fragments if item.x > 100 and item.text.strip().upper() == "PRICE"
    ]
    labels = {
        f"{common.text.strip()} {price.text.strip()}"
        for common in common_headers
        for price in price_headers
        if abs(price.x - column_x) <= 0.5 and abs(common.y - price.y) <= 15
    }
    if len(labels) != 1:
        raise NcrParseError("NCR COMMON PRICE label is missing or ambiguous")
    return next(iter(labels))


def _groups_for_page(
    rows: list[tuple[str, float, str]],
    area_fragments: list[PdfTextFragment],
    page_number: int,
    previous_page_names: set[str],
) -> list[tuple[str, str, list[tuple[str, float, str]]]]:
    groups: list[tuple[str, str, list[tuple[str, float, str]]]] = []
    for start in range(0, len(rows), len(PRODUCTS)):
        group = rows[start : start + len(PRODUCTS)]
        top_y, bottom_y = group[0][1], group[-1][1]
        labels = [item for item in area_fragments if bottom_y - 3.5 <= item.y <= top_y + 3.5]
        if len(labels) > 1:
            # DOE repeats the last locality in the next-page header. Keep the new row label
            # only when exactly one co-located label was already assigned on an earlier page.
            repeated = [
                item for item in labels if _normalize_area(item.text) in previous_page_names
            ]
            if len(repeated) == 1 and len(labels) == 2:
                labels = [item for item in labels if item is not repeated[0]]
            else:
                raise NcrParseError(
                    f"ambiguous DOE area label for page {page_number} product group"
                )
        if len(labels) != 1:
            raise NcrParseError(
                f"missing DOE area label for page {page_number} product group near y={top_y:.1f}"
            )
        area = _normalize_area(labels[0].text)
        groups.append((area, labels[0].text.strip(), group))
    return groups


def _parse_price(text: str, area: str, product: str) -> Decimal | None:
    if text == "#N/A":
        return None
    try:
        value = Decimal(text)
    except InvalidOperation as error:
        raise NcrParseError(f"invalid DOE common price for {area} / {product}: {text}") from error
    if not value.is_finite() or value <= 0:
        raise NcrParseError(f"invalid DOE common price for {area} / {product}: {text}")
    return value


def _normalize_area(text: str) -> str:
    # The captured PDF text layer emits U+FFFD for this one locality label.
    normalized = " ".join(text.split()).replace("Para�aque", "Parañaque")
    return normalized


def _is_area_name(text: str) -> bool:
    return bool(_AREA_NAME.fullmatch(text))


def _is_price_token(text: str) -> bool:
    return text.strip() == "#N/A" or bool(re.fullmatch(r"\d+(?:\.\d{1,2})?", text.strip()))


def _month_number(month: str) -> int:
    try:
        return _MONTHS[month.casefold()]
    except KeyError as error:
        raise ValueError("unknown month") from error
