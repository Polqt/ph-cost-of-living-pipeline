import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from phcol.core.errors import ContractViolation, SourceRejected

log = logging.getLogger(__name__)

BASE_URL = "https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/"
TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=10.0, pool=10.0)
USER_AGENT = "ph-cost-of-living-pipeline/0.1 (batch data-engineering client; paced, sequential)"
MIN_INTERVAL_S = 1.0  # polite pacing; PSA advertises 30 calls / 10 s
KEPT_HEADERS = ("content-type", "date", "cf-ray")


def new_http_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        base_url=BASE_URL, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, transport=transport
    )


@dataclass(frozen=True)
class Fetched:
    body: bytes
    status: int
    headers: dict[str, str]
    fetched_at: datetime
    elapsed_s: float


class OpenStatClient:
    """Sequential, paced requests. Non-200 or non-JSON fails the run (retries: ticket 06)."""

    def __init__(
        self,
        http: httpx.Client,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http, self._sleep, self._clock = http, sleep, clock
        self._last_start: float | None = None
        self.requests_made = 0

    def get(self, path: str) -> Fetched:
        return self._send("GET", path, None)

    def post(self, path: str, body: bytes) -> Fetched:
        return self._send("POST", path, body)

    def _send(self, method: str, path: str, body: bytes | None) -> Fetched:
        if self._last_start is not None:
            wait = MIN_INTERVAL_S - (self._clock() - self._last_start)
            if wait > 0:
                self._sleep(wait)
        self._last_start = self._clock()
        fetched_at = datetime.now(UTC)
        headers = {"Content-Type": "application/json"} if body is not None else None
        log.info("request_sent", extra={"method": method, "path": path})
        response = self._http.request(method, path, content=body, headers=headers)
        self.requests_made += 1
        if response.status_code != 200:
            raise SourceRejected(f"{method} {path}: HTTP {response.status_code}")
        content_type = response.headers.get("content-type", "")
        if "json" not in content_type:
            raise ContractViolation(
                "content_type", f"{method} {path}: expected JSON, got {content_type!r}"
            )
        if not response.content:
            raise ContractViolation("empty_body", f"{method} {path}: HTTP 200 with empty body")
        return Fetched(
            body=response.content,
            status=response.status_code,
            headers={k: response.headers[k] for k in KEPT_HEADERS if k in response.headers},
            fetched_at=fetched_at,
            elapsed_s=self._clock() - self._last_start,
        )
