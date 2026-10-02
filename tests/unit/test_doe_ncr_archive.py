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
    # The captured full snapshot has known repeated URLs with conflicting dates.
    # The whole-snapshot contract must reject it even for an unrelated period.
    with pytest.raises(ContractViolation, match="repeats a report link"):
        reports_for_month(ARCHIVE.read_bytes(), "2026-08")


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
    listing = b"""<table><tr><td><strong>2026</strong></td><td>
    <a href='https://prod-cms.doe.gov.ph/fuel.pdf'>December 30, 2025 to January 5, 2026</a>
    </td></tr></table>"""
    reports = reports_for_month(listing, "2026-01")

    assert any(
        report.period_start == date(2025, 12, 30) and report.period_end == date(2026, 1, 5)
        for report in reports
    )


def test_archive_range_selects_each_report_overlapping_the_inclusive_month_bounds() -> None:
    listing = b"""<table><tr><td><strong>2026</strong></td><td>
    <a href='https://prod-cms.doe.gov.ph/a.pdf'>July 28 to August 3</a>
    <a href='https://prod-cms.doe.gov.ph/b.pdf'>September 8 to 14</a>
    <a href='https://prod-cms.doe.gov.ph/c.pdf'>October 1 to 7</a>
    </td></tr></table>"""
    reports = reports_for_range(listing, "2026-08", "2026-09")

    assert [report.period_start for report in reports] == [
        date(2026, 7, 28),
        date(2026, 9, 8),
    ]


def test_archive_range_rejects_reversed_bounds() -> None:
    with pytest.raises(InvalidRequest, match="start must be on or before end"):
        reports_for_range(ARCHIVE.read_bytes(), "2026-09", "2026-08")


def test_archive_range_fails_closed_when_one_url_has_conflicting_period_labels() -> None:
    with pytest.raises(ContractViolation, match="repeats a report link"):
        reports_for_range(ARCHIVE.read_bytes(), "2025-01", "2025-01")


def test_archive_range_rejects_url_conflict_even_when_only_one_label_is_selected() -> None:
    # This official snapshot reuses one URL for Dec 31-Jan 6 and Jan 7-13.
    # A December-only selection includes the first label but not the second.
    with pytest.raises(ContractViolation, match="repeats a report link"):
        reports_for_range(ARCHIVE.read_bytes(), "2024-12", "2024-12")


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
