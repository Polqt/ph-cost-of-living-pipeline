import logging

import httpx
import pytest

from phcol.core.errors import SourceBlocked, SourceRejected, SourceUnavailable
from phcol.psa import client

Reply = httpx.Response | Exception


def ok() -> httpx.Response:
    return httpx.Response(200, json={"ok": True})


def html_404() -> httpx.Response:
    return httpx.Response(404, content=b"<html>404 - File or directory not found.</html>")


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def clock(self) -> float:
        return self.now


class Scripted:
    """Serves the scripted replies in order, one per request."""

    def __init__(self, *replies: Reply) -> None:
        self.replies = list(replies)
        self.attempts = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.attempts += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def fetch(
    *replies: Reply, time: FakeTime | None = None, jitter: float = 1.0
) -> tuple[Scripted, client.Fetched]:
    """GET through a client whose waits are recorded, never slept; jitter picks the backoff cap."""
    script, t = Scripted(*replies), time or FakeTime()
    http = client.new_http_client(transport=httpx.MockTransport(script))
    source = client.OpenStatClient(
        http, sleep=t.sleep, clock=t.clock, jitter=lambda cap: cap * jitter
    )
    try:
        return script, source.get("2M/PI/CPI/2018NEW")
    finally:
        assert source.requests_made == script.attempts


def test_timeout_is_retried_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    script, fetched = fetch(httpx.ReadTimeout("read timed out"), ok())

    assert fetched.status == 200
    assert script.attempts == 2
    retries = [r for r in caplog.records if r.getMessage() == "request_retry"]
    assert [(r.levelno, getattr(r, "attempt", None)) for r in retries] == [(logging.WARNING, 1)]
    assert "ReadTimeout" in str(getattr(retries[0], "cause", ""))


def test_connection_reset_is_retried() -> None:
    script, _ = fetch(httpx.ConnectError("connection reset"), ok())

    assert script.attempts == 2


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_transient_status_is_retried(status: int) -> None:
    script, fetched = fetch(httpx.Response(status), httpx.Response(status), ok())

    assert fetched.status == 200
    assert script.attempts == 3


def test_exhausted_retries_raise_source_unavailable_after_four_attempts() -> None:
    t = FakeTime()
    with pytest.raises(SourceUnavailable, match="4 attempts") as e:
        fetch(*(httpx.Response(503) for _ in range(4)), time=t)

    assert "HTTP 503" in str(e.value)
    assert t.sleeps == [1, 2, 4]  # exponential, full jitter at its upper bound; none after last


def test_backoff_wait_scales_with_jitter_and_pacing_still_holds(
    caplog: pytest.LogCaptureFixture,
) -> None:
    t = FakeTime()
    fetch(httpx.Response(503), httpx.Response(503), ok(), time=t, jitter=0.5)

    retries = [r for r in caplog.records if r.getMessage() == "request_retry"]
    assert [getattr(r, "wait_s", None) for r in retries] == [0.5, 1.0]
    assert t.sleeps == [0.5, 0.5, 1.0]  # 0.5 backoff topped up to the 1 s pacing interval


def test_full_jitter_spans_zero_to_cap() -> None:
    waits = [client.full_jitter(4.0) for _ in range(200)]

    assert all(0 <= w <= 4.0 for w in waits)
    assert len(set(waits)) > 1


def test_exhausted_transport_errors_chain_the_last_cause(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with pytest.raises(SourceUnavailable, match="ConnectError") as e:
        fetch(*(httpx.ConnectError("connection reset") for _ in range(4)))

    assert isinstance(e.value.__cause__, httpx.ConnectError)
    failed = [r for r in caplog.records if r.getMessage() == "request_failed"]
    assert [getattr(r, "attempts", None) for r in failed] == [4]


def test_non_transient_transport_error_is_not_retried() -> None:
    with pytest.raises(httpx.LocalProtocolError):
        fetch(httpx.LocalProtocolError("bad request line"))


def test_retry_after_http_date_falls_back_to_backoff() -> None:
    t = FakeTime()
    fetch(
        httpx.Response(503, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}), ok(), time=t
    )

    assert t.sleeps == [1]


def test_backoff_is_capped_at_30_seconds() -> None:
    assert [client.backoff_cap(n) for n in (1, 2, 3, 6, 10)] == [1, 2, 4, 30, 30]


@pytest.mark.parametrize(("stated", "waited"), [("7", 7), ("600", 60)])
def test_retry_after_is_honored_up_to_60_seconds(stated: str, waited: float) -> None:
    t = FakeTime()
    _, fetched = fetch(httpx.Response(429, headers={"Retry-After": stated}), ok(), time=t)

    assert fetched.status == 200
    assert t.sleeps == [waited]


@pytest.mark.parametrize(
    "reply",
    [html_404(), httpx.Response(400), httpx.Response(401), httpx.Response(403, json={})],
    ids=["404_html", "400", "401", "403_json"],
)
def test_client_errors_are_rejected_without_retry(reply: httpx.Response) -> None:
    with pytest.raises(SourceRejected) as e:
        fetch(reply)

    assert f"HTTP {reply.status_code}" in str(e.value)


def test_404_message_explains_pxweb_malformed_query() -> None:
    with pytest.raises(SourceRejected, match="malformed query"):
        fetch(html_404())


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(403, headers={"cf-mitigated": "challenge"}),
        httpx.Response(403, content=b"<!DOCTYPE html><title>Just a moment...</title>"),
    ],
    ids=["cf_mitigated_header", "html_body"],
)
def test_cloudflare_challenge_is_blocked_without_retry(reply: httpx.Response) -> None:
    with pytest.raises(SourceBlocked, match="challenge"):
        fetch(reply)


def test_challenge_marker_on_a_transient_status_is_not_retried() -> None:
    with pytest.raises(SourceBlocked):
        fetch(httpx.Response(503, headers={"cf-mitigated": "challenge"}))
