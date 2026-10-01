from datetime import date
from pathlib import Path

import pytest

from phcol.core.errors import ContractViolation
from phcol.doe.ncr_archive import reports_for_month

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
