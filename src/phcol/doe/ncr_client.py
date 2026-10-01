"""Polite, bounded HTTP access for DOE's official NCR archive and reports."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from phcol.core.errors import ContractViolation, SourceBlocked, SourceRejected, SourceUnavailable
from phcol.doe.ncr_archive import validate_doe_url

log = logging.getLogger(__name__)
TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=10.0, pool=10.0)
USER_AGENT = "ph-cost-of-living-pipeline/0.1 (DOE NCR raw capture; sequential client)"
MIN_INTERVAL_S = 1.0
MAX_ATTEMPTS = 4
MAX_REDIRECTS = 5
MAX_BACKOFF_S = 30.0
TRANSIENT_STATUS = frozenset({429, 500, 502, 503, 504})
TRANSIENT_ERRORS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)
KEPT_HEADERS = ("content-type", "date", "etag", "last-modified", "content-length")


def new_http_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        timeout=TIMEOUT,
        headers={"User-Agent": USER_AGENT},
        transport=transport,
        follow_redirects=False,
    )


def _backoff(attempt: int) -> float:
    return random.uniform(0, min(MAX_BACKOFF_S, 2 ** (attempt - 1)))  # noqa: S311 - retry jitter


@dataclass(frozen=True)
class DoeFetched:
    body: bytes
    status: int
    headers: dict[str, str]
    fetched_at: datetime
    elapsed_s: float
    requested_url: str
    final_url: str


class DoeNcrClient:
    """Fetch DOE archive pages and PDF reports with host checks and bounded retries."""

    def __init__(
        self,
        http: httpx.Client,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[int], float] = _backoff,
    ) -> None:
        self._http = http
        self._sleep = sleep
        self._clock = clock
        self._jitter = jitter
        self._last_start: float | None = None
        self.requests_made = 0

    def get(self, url: str, *, expected: Literal["html", "pdf"]) -> DoeFetched:
        validate_doe_url(url)
        attempt = 1
        while True:
            started = self._clock()
            try:
                response, final_url = self._request_redirects(url)
            except TRANSIENT_ERRORS as error:
                cause = type(error).__name__
                if attempt == MAX_ATTEMPTS:
                    raise SourceUnavailable(
                        f"DOE GET {_safe_url(url)}: {cause} after {attempt} attempts"
                    ) from None
                self._retry(attempt, url, cause)
                attempt += 1
                continue

            if response.headers.get("cf-mitigated", "").casefold() == "challenge":
                raise SourceBlocked(f"DOE GET {_safe_url(url)}: automated request was challenged")
            if response.status_code in TRANSIENT_STATUS:
                if attempt == MAX_ATTEMPTS:
                    raise SourceUnavailable(
                        f"DOE GET {_safe_url(url)}: HTTP {response.status_code} "
                        f"after {attempt} attempts"
                    )
                self._retry(attempt, url, f"HTTP {response.status_code}")
                attempt += 1
                continue
            if response.status_code == 403 and _looks_like_challenge(response):
                raise SourceBlocked(f"DOE GET {_safe_url(url)}: HTTP 403 returned a challenge page")
            if response.status_code != 200:
                raise SourceRejected(f"DOE GET {_safe_url(url)}: HTTP {response.status_code}")
            _validate_response(response, expected, _safe_url(url))
            return DoeFetched(
                body=response.content,
                status=response.status_code,
                headers={
                    key: response.headers[key] for key in KEPT_HEADERS if key in response.headers
                },
                fetched_at=datetime.now(UTC),
                elapsed_s=self._clock() - started,
                requested_url=url,
                final_url=final_url,
            )

    def _request_redirects(self, url: str) -> tuple[httpx.Response, str]:
        current = url
        for redirect_count in range(MAX_REDIRECTS + 1):
            validate_doe_url(current)
            self._pace()
            response = self._http.get(current, follow_redirects=False)
            self.requests_made += 1
            if response.status_code not in {301, 302, 303, 307, 308}:
                return response, current
            location = response.headers.get("location")
            if not location:
                raise SourceRejected(f"DOE GET {_safe_url(current)}: redirect is missing Location")
            if redirect_count == MAX_REDIRECTS:
                raise SourceRejected(
                    f"DOE GET {_safe_url(url)}: exceeded {MAX_REDIRECTS} redirects"
                )
            current = urljoin(current, location)
        raise AssertionError("redirect loop exhausted without returning")

    def _pace(self) -> None:
        if self._last_start is not None:
            wait = MIN_INTERVAL_S - (self._clock() - self._last_start)
            if wait > 0:
                self._sleep(wait)
        self._last_start = self._clock()

    def _retry(self, attempt: int, url: str, cause: str) -> None:
        backoff = self._jitter(attempt)
        log.warning(
            "doe_request_retry",
            extra={"url": _safe_url(url), "attempt": attempt, "cause": cause, "backoff_s": backoff},
        )
        self._sleep(backoff)


def _validate_response(
    response: httpx.Response, expected: Literal["html", "pdf"], url: str
) -> None:
    content_type = (
        response.headers.get("content-type", "").split(";", maxsplit=1)[0].strip().casefold()
    )
    if not response.content:
        raise ContractViolation("empty_body", f"DOE GET {url}: HTTP 200 with an empty body")
    if expected == "html":
        if content_type != "text/html" or b"<html" not in response.content[:4096].lower():
            raise ContractViolation(
                "archive_content_type", f"DOE GET {url}: expected HTML, got {content_type!r}"
            )
    elif content_type != "application/pdf":
        raise ContractViolation(
            "report_content_type", f"DOE GET {url}: expected PDF, got {content_type!r}"
        )
    elif not response.content.startswith(b"%PDF-"):
        raise ContractViolation("pdf_signature", f"DOE GET {url}: response has no PDF signature")


def _looks_like_challenge(response: httpx.Response) -> bool:
    content_type = response.headers.get("content-type", "").casefold()
    return "html" in content_type and any(
        marker in response.content[:8192].lower()
        for marker in (b"challenge", b"captcha", b"just a moment", b"access denied")
    )


def _safe_url(url: str) -> str:
    parsed = urlsplit(url)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
