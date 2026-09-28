import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from phcol.core.errors import ContractViolation, SourceBlocked, SourceRejected, SourceUnavailable

log = logging.getLogger(__name__)

BASE_URL = "https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/"
TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=10.0, pool=10.0)
USER_AGENT = "ph-cost-of-living-pipeline/0.1 (batch data-engineering client; paced, sequential)"
MIN_INTERVAL_S = 1.0  # polite pacing; PSA advertises 30 calls / 10 s
KEPT_HEADERS = ("content-type", "date", "cf-ray")
MAX_ATTEMPTS = 4
MAX_BACKOFF_S = 30.0
MAX_RETRY_AFTER_S = 60.0
TRANSIENT_STATUS = frozenset({429, 500, 502, 503, 504})
TRANSIENT_ERRORS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)


def new_http_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        base_url=BASE_URL, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, transport=transport
    )


def backoff_cap(attempt: int) -> float:
    return min(MAX_BACKOFF_S, 2.0 ** (attempt - 1))


def full_jitter(cap: float) -> float:
    return random.uniform(0, cap)  # noqa: S311 - retry jitter, not cryptography


@dataclass(frozen=True)
class Fetched:
    body: bytes
    status: int
    headers: dict[str, str]
    fetched_at: datetime
    elapsed_s: float


class OpenStatClient:
    """Sequential, paced requests with bounded retries for transient failures only."""

    def __init__(
        self,
        http: httpx.Client,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[float], float] = full_jitter,
    ) -> None:
        self._http, self._sleep, self._clock, self._jitter = http, sleep, clock, jitter
        self._last_start: float | None = None
        self.requests_made = 0

    def get(self, path: str) -> Fetched:
        return self._send("GET", path, None)

    def post(self, path: str, body: bytes) -> Fetched:
        return self._send("POST", path, body)

    def _send(self, method: str, path: str, body: bytes | None) -> Fetched:
        request = f"{method} {path}"
        attempt = 1
        while True:
            started = self._pace()
            fetched_at = datetime.now(UTC)
            headers = {"Content-Type": "application/json"} if body is not None else None
            log.info("request_sent", extra={"method": method, "path": path, "attempt": attempt})
            self.requests_made += 1
            wait: float | None = None
            error: Exception | None = None
            try:
                response = self._http.request(method, path, content=body, headers=headers)
            except TRANSIENT_ERRORS as e:
                cause, error = f"{type(e).__name__}: {e}", e
            else:
                if response.headers.get("cf-mitigated") == "challenge":
                    raise self._failed(request, attempt, _blocked(request, response))
                if response.status_code not in TRANSIENT_STATUS:
                    try:
                        return self._accept(request, response, fetched_at, started)
                    except (SourceBlocked, SourceRejected) as e:
                        raise self._failed(request, attempt, e) from None
                cause, wait = f"HTTP {response.status_code}", _retry_after(response)
            if attempt == MAX_ATTEMPTS:
                exhausted = SourceUnavailable(f"{request}: {cause} after {attempt} attempts")
                raise self._failed(request, attempt, exhausted) from error
            wait = self._jitter(backoff_cap(attempt)) if wait is None else wait
            log.warning(
                "request_retry",
                extra={
                    "method": method,
                    "path": path,
                    "attempt": attempt,
                    "cause": cause,
                    "wait_s": wait,
                },
            )
            self._sleep(wait)
            attempt += 1

    def _pace(self) -> float:
        if self._last_start is not None:
            wait = MIN_INTERVAL_S - (self._clock() - self._last_start)
            if wait > 0:
                self._sleep(wait)
        self._last_start = self._clock()
        return self._last_start

    @staticmethod
    def _failed(request: str, attempt: int, error: Exception) -> Exception:
        log.warning(
            "request_failed",
            extra={"request": request, "attempts": attempt, "error": type(error).__name__},
        )
        return error

    def _accept(
        self, request: str, response: httpx.Response, fetched_at: datetime, started: float
    ) -> Fetched:
        status = response.status_code
        if status == 403 and _looks_like_challenge(response):
            raise _blocked(request, response)
        if status == 404:
            raise SourceRejected(
                f"{request}: HTTP 404; PXWeb returns 404 for a malformed query,"
                " an unknown variable or a missing table"
            )
        if status != 200:
            raise SourceRejected(f"{request}: HTTP {status}")
        content_type = response.headers.get("content-type", "")
        if "json" not in content_type:
            raise ContractViolation(
                "content_type", f"{request}: expected JSON, got {content_type!r}"
            )
        if not response.content:
            raise ContractViolation("empty_body", f"{request}: HTTP 200 with empty body")
        return Fetched(
            body=response.content,
            status=status,
            headers={k: response.headers[k] for k in KEPT_HEADERS if k in response.headers},
            fetched_at=fetched_at,
            elapsed_s=self._clock() - started,
        )


def _blocked(request: str, response: httpx.Response) -> SourceBlocked:
    return SourceBlocked(
        f"{request}: HTTP {response.status_code}, likely a Cloudflare bot challenge; an automated"
        " client cannot pass it, so check the User-Agent and request rate before rerunning"
    )


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after", "").strip()
    # ponytail: seconds form only; an HTTP-date falls back to backoff
    return min(float(value), MAX_RETRY_AFTER_S) if value.isdigit() else None


def _looks_like_challenge(response: httpx.Response) -> bool:
    # ponytail: any HTML 403 counts, so a plain IIS 403 is labelled blocked too; neither is retried
    return (
        "html" in response.headers.get("content-type", "") or response.content.lstrip()[:1] == b"<"
    )
