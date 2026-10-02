from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from phcol.doe.ncr_pdf import (
    NcrParseError,
    PdfTextFragment,
    parse_ncr_observations,
    parse_ncr_period,
    parse_ncr_report,
    validate_ncr_headers,
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "doe"


@pytest.mark.parametrize(
    ("filename", "expected_start", "expected_end", "expected_rows"),
    [
        ("ncr-2020-12-03.pdf", date(2020, 12, 3), date(2020, 12, 3), 56),
        ("ncr-2026-07-28.pdf", date(2026, 7, 28), date(2026, 8, 3), 84),
    ],
)
def test_official_fixture_has_deterministic_ncr_contract(
    filename: str,
    expected_start: date,
    expected_end: date,
    expected_rows: int,
) -> None:
    report = parse_ncr_report((FIXTURES / filename).read_bytes())

    assert report.period_start == expected_start
    assert report.period_end == expected_end
    assert len(report.observations) == expected_rows
    assert {row.product for row in report.observations} == {
        "RON 100",
        "RON 97",
        "RON 95",
        "RON 91",
        "DIESEL",
        "DIESEL PLUS",
        "KEROSENE",
    }
    assert any(row.common_price is None for row in report.observations)
    assert "Parañaque City" in {row.area for row in report.observations}
    if filename == "ncr-2020-12-03.pdf":
        assert next(
            row.common_price
            for row in report.observations
            if row.area == "Caloocan City" and row.product == "RON 95"
        ) == Decimal("52.53")
        assert (
            next(
                row.common_price_token
                for row in report.observations
                if row.area == "Caloocan City" and row.product == "RON 95"
            )
            == "52.53"
        )
        assert (
            next(
                row.source_area_label
                for row in report.observations
                if row.area == "Parañaque City" and row.product == "RON 95"
            )
            == "Para\u00f1aque City"
        )
        assert (
            next(
                row.source_product_label
                for row in report.observations
                if row.area == "Caloocan City" and row.product == "RON 95"
            )
            == "RON 95"
        )
    else:
        navotas_unavailable = [
            row
            for row in report.observations
            if row.area == "Navotas City" and row.product in {"RON 100", "RON 97"}
        ]
        assert len(navotas_unavailable) == 2
        assert all(row.common_price is None for row in navotas_unavailable)
        assert {row.common_price_token for row in navotas_unavailable} == {""}
        assert {row.source_area_label for row in navotas_unavailable} == {"Navotas City"}
        assert {row.source_product_label for row in navotas_unavailable} == {"RON 100", "RON 97"}
        assert next(
            row.common_price
            for row in report.observations
            if row.area == "Caloocan City" and row.product == "RON 91"
        ) == Decimal("85.60")
        assert (
            next(
                row.common_price_token
                for row in report.observations
                if row.area == "Caloocan City" and row.product == "RON 91"
            )
            == "85.60"
        )


def test_period_parser_supports_as_of_and_weekly_report_titles() -> None:
    assert parse_ncr_period("NCR Prevailing Retail Pump Price as of December 03, 2020") == (
        date(2020, 12, 3),
        date(2020, 12, 3),
    )
    assert parse_ncr_period("For the week of July 28 - August 3, 2026") == (
        date(2026, 7, 28),
        date(2026, 8, 3),
    )


def test_period_parser_rejects_ambiguous_periods() -> None:
    with pytest.raises(NcrParseError, match="ambiguous"):
        parse_ncr_period("as of December 03, 2020; for the week of July 28 - August 3, 2026")


def test_header_validation_rejects_missing_contract_fields() -> None:
    with pytest.raises(NcrParseError, match="COMMON"):
        validate_ncr_headers("AREA PRODUCT OVERALL RANGE")


def test_parse_ncr_observations_preserves_numeric_and_unavailable_common_price() -> None:
    rows = parse_ncr_observations(_one_area_fragments("Manila City"))

    assert len(rows) == 7
    assert rows[0].common_price == Decimal("91.25")
    assert rows[0].common_price_token == "91.25"
    assert rows[0].source_area_label == "Manila City"
    assert rows[0].source_product_label == "RON 100"
    assert rows[0].source_measure_label == "COMMON PRICE"
    assert rows[-1].common_price is None
    assert rows[-1].value_status == "not_available"
    assert rows[-1].common_price_token == "#N/A"


def test_parse_ncr_observations_fails_on_duplicate_business_key() -> None:
    fragments = _one_area_fragments("Manila City")
    fragments.extend(_one_area_fragments("Manila City", y_offset=-100))

    with pytest.raises(NcrParseError, match="duplicate"):
        parse_ncr_observations(fragments)


def test_parse_ncr_observations_rejects_unsupported_common_price_token() -> None:
    fragments = _one_area_fragments("Manila City")
    fragments.append(PdfTextFragment(x=653, y=100, text="TBD"))

    with pytest.raises(NcrParseError, match="unsupported common price token"):
        parse_ncr_observations(fragments)


def test_parse_ncr_observations_rejects_non_positive_common_price() -> None:
    fragments = _one_area_fragments("Manila City")
    price_index = next(
        index for index, item in enumerate(fragments) if item.text == "91.25" and item.y == 100
    )
    fragments[price_index] = PdfTextFragment(x=652, y=100, text="0.00")

    with pytest.raises(NcrParseError, match="invalid DOE common price"):
        parse_ncr_observations(fragments)


def test_parse_ncr_observations_rejects_unapproved_missing_token_casing() -> None:
    fragments = _one_area_fragments("Manila City")
    missing_index = next(index for index, item in enumerate(fragments) if item.text == "#N/A")
    fragments[missing_index] = PdfTextFragment(x=652, y=40, text="#n/a")

    with pytest.raises(NcrParseError, match="unsupported common price token"):
        parse_ncr_observations(fragments)


def test_parse_ncr_observations_rejects_changed_measure_heading() -> None:
    fragments = _one_area_fragments("Manila City")
    header_index = next(index for index, item in enumerate(fragments) if item.text == "COMMON")
    fragments[header_index] = PdfTextFragment(x=645, y=130, text="UNCOMMON")

    with pytest.raises(NcrParseError, match="COMMON PRICE column"):
        parse_ncr_observations(fragments)


def test_parse_ncr_observations_fails_on_empty_extraction() -> None:
    with pytest.raises(NcrParseError, match="empty"):
        parse_ncr_observations([])


def test_parse_ncr_observations_fails_when_expected_product_is_missing() -> None:
    fragments = [
        fragment
        for fragment in _one_area_fragments("Manila City")
        if fragment.text != "DIESEL PLUS"
    ]

    with pytest.raises(NcrParseError, match="complete expected product groups"):
        parse_ncr_observations(fragments)


def test_parse_ncr_observations_rejects_unapproved_blank_common_price() -> None:
    fragments = [
        fragment
        for fragment in _one_area_fragments("Manila City")
        if not (fragment.text == "91.25" and fragment.x > 645 and fragment.y == 100)
    ]

    with pytest.raises(NcrParseError, match="common price cell is missing"):
        parse_ncr_observations(fragments)


def test_parse_ncr_observations_treats_approved_blank_common_price_as_unavailable() -> None:
    fragments = [
        fragment
        for fragment in _one_area_fragments("Manila City")
        if not (fragment.text == "91.25" and fragment.x > 645 and fragment.y == 100)
    ]

    rows = parse_ncr_observations(
        fragments, blank_common_price_keys=frozenset({("Manila City", "RON 100")})
    )

    assert rows[0].common_price is None
    assert rows[0].value_status == "not_available"


def test_parse_ncr_observations_fails_on_unexpected_product_layout() -> None:
    fragments = _one_area_fragments("Manila City")
    product_index = next(index for index, item in enumerate(fragments) if item.text == "RON 95")
    fragments[product_index] = PdfTextFragment(x=90, y=80, text="RON 96")

    with pytest.raises(NcrParseError, match="expected product"):
        parse_ncr_observations(fragments)


def test_parse_ncr_report_rejects_non_pdf_payload() -> None:
    with pytest.raises(NcrParseError, match="PDF"):
        parse_ncr_report(b"not a PDF")


def _one_area_fragments(area: str, y_offset: float = 0) -> list[PdfTextFragment]:
    products = (
        "RON 100",
        "RON 97",
        "RON 95",
        "RON 91",
        "DIESEL",
        "DIESEL PLUS",
        "KEROSENE",
    )
    fragments = [
        PdfTextFragment(x=45, y=70 + y_offset, text=area),
        PdfTextFragment(x=645, y=130 + y_offset, text="COMMON"),
        PdfTextFragment(x=649, y=122 + y_offset, text="PRICE"),
    ]
    for index, product in enumerate(products):
        row_y = 100 - index * 10 + y_offset
        fragments.append(PdfTextFragment(x=90, y=row_y, text=product))
        value = "#N/A" if product == "KEROSENE" else "91.25"
        fragments.append(PdfTextFragment(x=652, y=row_y, text=value))
    return fragments
