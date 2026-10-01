from datetime import date
from pathlib import Path

import pytest

from phcol.core.errors import ContractViolation, InvalidRequest
from phcol.doe.ncr_archive import (
    NcrReportLink,
    reports_for_month,
    reports_for_range,
    uncovered_periods,
)

ARCHIVE = Path(__file__).parents[1] / "fixtures" / "doe" / "ncr-archive-2026-10-01.html"


def test_official_archive_selects_reports_overlapping_a_month() -> None:
    reports = reports_for_month(ARCHIVE.read_bytes(), "2026-08")

    assert [report.period_start for report in reports] == [
        date(2026, 7, 28),
        date(2026, 8, 4),
        date(2026, 8, 11),
        date(2026, 8, 18),
        date(2026, 8, 25),
    ]
    assert all(report.url.startswith("https://") for report in reports)
    assert all(
        report.host in {"prod-cms.doe.gov.ph", "d24qbtp4vooyzi.cloudfront.net"}
        for report in reports
    )


def test_archive_rejects_an_unapproved_host_for_a_selected_report() -> None:
    listing = b"""<table><tr><td><strong>2026</strong></td><td>
    <a href='https://attacker.example/fuel.pdf'>August 4 to 10</a>
    </td></tr></table>"""

    with pytest.raises(ContractViolation, match="unapproved report URL"):
        reports_for_month(listing, "2026-08")


def test_archive_rejects_an_unrecognized_selected_report_link_shape() -> None:
    listing = b"""<table><tr><td><strong>2026</strong></td><td>
    <a href='https://prod-cms.doe.gov.ph/download?id=1'>August 4 to 10</a>
    </td></tr></table>"""

    with pytest.raises(ContractViolation, match="unrecognized link"):
        reports_for_month(listing, "2026-08")


def test_archive_selection_includes_a_report_starting_in_the_previous_month() -> None:
    reports = reports_for_month(ARCHIVE.read_bytes(), "2026-01")

    assert any(
        report.period_start == date(2025, 12, 30) and report.period_end == date(2026, 1, 5)
        for report in reports
    )


def test_archive_range_selects_each_report_overlapping_the_inclusive_month_bounds() -> None:
    reports = reports_for_range(ARCHIVE.read_bytes(), "2026-08", "2026-09")

    assert [report.period_start for report in reports] == [
        date(2026, 7, 28),
        date(2026, 8, 4),
        date(2026, 8, 11),
        date(2026, 8, 18),
        date(2026, 8, 25),
        date(2026, 9, 1),
        date(2026, 9, 8),
        date(2026, 9, 15),
        date(2026, 9, 22),
    ]


def test_archive_range_rejects_reversed_bounds() -> None:
    with pytest.raises(InvalidRequest, match="start must be on or before end"):
        reports_for_range(ARCHIVE.read_bytes(), "2026-09", "2026-08")


def test_archive_range_fails_closed_when_one_url_has_conflicting_period_labels() -> None:
    with pytest.raises(ContractViolation, match="repeats a report link"):
        reports_for_range(ARCHIVE.read_bytes(), "2025-01", "2025-01")


def test_uncovered_periods_reports_real_gaps_without_synthesizing_report_weeks() -> None:
    reports = (
        NcrReportLink(
            "Jan 3 to Jan 5", "https://doe.gov.ph/a.pdf", date(2020, 1, 3), date(2020, 1, 5)
        ),
        NcrReportLink(
            "Jan 8 to Jan 10", "https://doe.gov.ph/b.pdf", date(2020, 1, 8), date(2020, 1, 10)
        ),
    )

    assert uncovered_periods("2020-01", "2020-01", reports) == (
        (date(2020, 1, 1), date(2020, 1, 2)),
        (date(2020, 1, 6), date(2020, 1, 7)),
        (date(2020, 1, 11), date(2020, 1, 31)),
    )
