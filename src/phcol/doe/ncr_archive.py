"""Discovery of NCR report links from DOE's official archive page."""

from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from hashlib import sha256
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from phcol.core.errors import ContractViolation, InvalidRequest

ARCHIVE_URL = "https://doe.gov.ph/data-and-prices/liquid-fuels/retail-pump-prices/ncr-pump-prices"
_ALLOWED_CDN_HOST = "d24qbtp4vooyzi.cloudfront.net"
_DATE_RANGE = re.compile(
    r"^(?P<start_month>[A-Za-z]+)\s+(?P<start_day>\d{1,2})"
    r"(?:,\s*(?P<start_year>\d{4}))?"
    r"\s*(?:to|[-\u2013])\s*"
    r"(?:(?P<end_month>[A-Za-z]+)\s+)?(?P<end_day>\d{1,2})"
    r"(?:,\s*(?P<end_year>\d{4}))?$",
    re.IGNORECASE,
)
_SINGLE_DATE = re.compile(r"^(?P<month>[A-Za-z]+)\s+(?P<day>\d{1,2})$", re.IGNORECASE)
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


@dataclass(frozen=True)
class NcrReportLink:
    label: str
    url: str
    period_start: date
    period_end: date

    @property
    def host(self) -> str:
        return urlsplit(self.url).hostname or ""

    @property
    def object_name(self) -> str:
        """Stable payload name derived from archive URL, not report content or business grain."""
        # 64 bits keeps paths portable on Windows while remaining collision-safe for this archive.
        link_id = sha256(self.url.encode("utf-8")).hexdigest()[:16]
        return f"report-{link_id}.pdf"


def reports_for_month(payload: bytes, month: str) -> tuple[NcrReportLink, ...]:
    """Return DOE archive links whose reported interval overlaps YYYY-MM."""
    return reports_for_range(payload, month, month)


def reports_for_range(
    payload: bytes, start_month: str, end_month: str
) -> tuple[NcrReportLink, ...]:
    """Return DOE archive links overlapping inclusive whole-month bounds."""
    range_start, range_end = validate_month_range(start_month, end_month)
    try:
        html = payload.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ContractViolation("archive_encoding", "DOE NCR archive is not valid UTF-8") from error

    parser = _ArchiveRows()
    parser.feed(html)
    parser.close()
    reports: list[NcrReportLink] = []
    for row_year, links in parser.rows:
        for href, label in links:
            url = urljoin(ARCHIVE_URL, href)
            start, end = _period(label, row_year)
            reports.append(NcrReportLink(label, url, start, end))

    if len({report.url for report in reports}) != len(reports):
        raise ContractViolation(
            "duplicate_report_link",
            "DOE NCR archive repeats a report link with conflicting or duplicate labels",
        )

    selected = [
        report
        for report in reports
        if report.period_start <= range_end and report.period_end >= range_start
    ]
    if not selected:
        raise ContractViolation(
            "no_reports",
            f"DOE NCR archive has no report overlapping {start_month} through {end_month}",
        )
    for report in selected:
        href = urlsplit(report.url).path
        if not _looks_like_report(href):
            raise ContractViolation(
                "unrecognized_report_link",
                f"DOE archive has an unrecognized link for report period {report.label!r}",
            )
        _validate_report_url(report.url)
    return tuple(sorted(selected, key=lambda report: (report.period_start, report.url)))


def validate_month_range(start_month: str, end_month: str) -> tuple[date, date]:
    """Validate inclusive YYYY-MM bounds and return their first/last calendar dates."""
    start = validate_month(start_month)
    end = validate_month(end_month)
    if start > end:
        raise InvalidRequest("start must be on or before end")
    month_end = date(end.year, end.month, monthrange(end.year, end.month)[1])
    return start, month_end


def uncovered_periods(
    start_month: str, end_month: str, reports: tuple[NcrReportLink, ...]
) -> tuple[tuple[date, date], ...]:
    """Return calendar-day ranges not covered by any archived report interval."""
    start, end = validate_month_range(start_month, end_month)
    intervals = sorted(
        (
            max(start, report.period_start),
            min(end, report.period_end),
        )
        for report in reports
        if report.period_start <= end and report.period_end >= start
    )
    gaps: list[tuple[date, date]] = []
    cursor = start
    for interval_start, interval_end in intervals:
        if interval_start > cursor:
            gaps.append((cursor, interval_start - timedelta(days=1)))
        if interval_end >= cursor:
            cursor = interval_end + timedelta(days=1)
    if cursor <= end:
        gaps.append((cursor, end))
    return tuple(gaps)


def validate_month(month: str) -> date:
    """Validate a user-supplied month and return its first calendar day."""
    try:
        year, month_number = (int(part) for part in month.split("-"))
        month_start = date(year, month_number, 1)
    except (AttributeError, TypeError, ValueError) as error:
        raise InvalidRequest(f"invalid month {month!r}; expected YYYY-MM") from error
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise InvalidRequest(f"invalid month {month!r}; expected YYYY-MM")
    return month_start


def validate_doe_url(url: str) -> None:
    """Reject unapproved scheme/host values before making a source request."""
    _validate_report_url(url)


class _ArchiveRows(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[tuple[int, list[tuple[str, str]]]] = []
        self._row_text = ""
        self._links: list[tuple[str, str]] = []
        self._link_href: str | None = None
        self._link_text = ""
        self._in_row = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr" and not self._in_row:
            self._in_row = True
            self._row_text = ""
            self._links = []
        elif tag == "a" and self._in_row:
            self._link_href = dict(attrs).get("href")
            self._link_text = ""

    def handle_data(self, data: str) -> None:
        if not self._in_row:
            return
        if self._link_href is not None:
            self._link_text += data
        else:
            self._row_text += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._link_href is not None:
            if self._link_href:
                self._links.append((self._link_href, " ".join(self._link_text.split())))
            self._link_href = None
            self._link_text = ""
        elif tag == "tr" and self._in_row:
            year_match = re.search(r"(20\d{2})", self._row_text)
            if year_match and self._links:
                self.rows.append((int(year_match.group(1)), self._links))
            self._in_row = False


def _looks_like_report(href: str) -> bool:
    path = urlsplit(href).path.casefold()
    return path.endswith(".pdf") or "/documents/d/" in path or path.endswith("-pdf")


def _validate_report_url(url: str) -> None:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as error:
        raise ContractViolation(
            "unapproved_report_url", "DOE archive contains an invalid URL"
        ) from error
    host = (parsed.hostname or "").casefold()
    allowed = host == _ALLOWED_CDN_HOST or host == "doe.gov.ph" or host.endswith(".doe.gov.ph")
    if (
        parsed.scheme != "https"
        or not allowed
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
    ):
        raise ContractViolation(
            "unapproved_report_url",
            "DOE archive contains an unapproved report URL "
            f"(scheme={parsed.scheme!r}, host={host!r})",
        )


def _period(label: str, row_year: int) -> tuple[date, date]:
    cleaned = " ".join(label.replace("\ufffd", " ").replace("\xa0", " ").split())
    match = _DATE_RANGE.fullmatch(cleaned)
    if match:
        groups = match.groupdict()
        try:
            start_month = _month_number(groups["start_month"])
            start_year = int(groups["start_year"] or row_year)
            end_month = _month_number(groups["end_month"] or groups["start_month"])
            end_year = int(groups["end_year"] or start_year)
            start = date(start_year, start_month, int(groups["start_day"]))
            end_day = int(groups["end_day"])
            if groups["end_month"] is None and end_day < start.day:
                end_month += 1
                if end_month == 13:
                    end_month = 1
                    end_year += 1
            elif groups["end_year"] is None and (end_year, end_month) < (start.year, start.month):
                end_year += 1
            end = date(end_year, end_month, end_day)
        except ValueError as error:
            raise ContractViolation(
                "invalid_report_period", f"DOE archive has invalid period {label!r}"
            ) from error
        if end < start:
            raise ContractViolation(
                "invalid_report_period", f"DOE archive has invalid period {label!r}"
            )
        return start, end
    single = _SINGLE_DATE.fullmatch(cleaned)
    if single:
        try:
            day = date(row_year, _month_number(single.group("month")), int(single.group("day")))
        except ValueError as error:
            raise ContractViolation(
                "invalid_report_period", f"DOE archive has invalid period {label!r}"
            ) from error
        return day, day
    raise ContractViolation(
        "invalid_report_period", f"DOE archive has unrecognized period {label!r}"
    )


def _month_number(month: str) -> int:
    try:
        return _MONTHS[month.casefold()]
    except KeyError as error:
        raise ContractViolation(
            "invalid_report_period", f"DOE archive has unknown month {month!r}"
        ) from error
