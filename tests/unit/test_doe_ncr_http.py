import httpx
import pytest

from phcol.core.errors import ContractViolation, SourceBlocked, SourceRejected, SourceUnavailable
from phcol.doe.ncr_client import DoeNcrClient

ARCHIVE_URL = "https://doe.gov.ph/data-and-prices/liquid-fuels/retail-pump-prices/ncr-pump-prices"


def test_fetch_accepts_archive_html_and_records_response_metadata() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            headers={"Content-Type": "text/html; charset=utf-8", "ETag": '"archive-v1"'},
            content=b"<!doctype html><html></html>",
        )
    )

    with httpx.Client(transport=transport) as http:
        client = DoeNcrClient(http, sleep=lambda _seconds: None)
        fetched = client.get(ARCHIVE_URL, expected="html")

    assert fetched.body == b"<!doctype html><html></html>"
    assert fetched.headers["etag"] == '"archive-v1"'
    assert fetched.status == 200
    assert client.requests_made == 1


def test_fetch_rejects_wrong_content_type_and_html_challenges() -> None:
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200, headers={"Content-Type": "application/pdf"}, content=b"%PDF-1.7"
            )
        )
    ) as http:
        client = DoeNcrClient(http, sleep=lambda _seconds: None)
        with pytest.raises(ContractViolation, match="expected HTML"):
            client.get(ARCHIVE_URL, expected="html")

    with (
        httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(200))) as http,
        pytest.raises(ContractViolation, match="empty body"),
    ):
        DoeNcrClient(http, sleep=lambda _seconds: None).get(ARCHIVE_URL, expected="html")

    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                403, headers={"Content-Type": "text/html"}, content=b"<html>challenge</html>"
            )
        )
    ) as http:
        client = DoeNcrClient(http, sleep=lambda _seconds: None)
        with pytest.raises(SourceBlocked):
            client.get(ARCHIVE_URL, expected="html")


def test_fetch_rejects_redirect_outside_approved_hosts() -> None:
    requested: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(302, headers={"Location": "https://attacker.example/fuel.pdf"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = DoeNcrClient(http, sleep=lambda _seconds: None)
        with pytest.raises(ContractViolation, match="unapproved report URL"):
            client.get(ARCHIVE_URL, expected="html")

    assert requested == [ARCHIVE_URL]


def test_fetch_retries_transient_statuses_then_returns_pdf() -> None:
    replies = [
        httpx.Response(503),
        httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=b"%PDF-1.7 test"),
    ]

    class FakeTime:
        def __init__(self) -> None:
            self.now = 0.0
            self.sleeps: list[float] = []

        def sleep(self, seconds: float) -> None:
            self.sleeps.append(seconds)
            self.now += seconds

    fake_time = FakeTime()

    def respond(_request: httpx.Request) -> httpx.Response:
        return replies.pop(0)

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = DoeNcrClient(
            http,
            sleep=fake_time.sleep,
            clock=lambda: fake_time.now,
            jitter=lambda _attempt: 0,
        )
        fetched = client.get(
            "https://prod-cms.doe.gov.ph/documents/d/guest/report-pdf", expected="pdf"
        )

    assert fetched.body == b"%PDF-1.7 test"
    assert client.requests_made == 2
    assert fake_time.sleeps == [0, 1.0]
    assert fetched.elapsed_s == 1.0


def test_fetch_rejects_non_pdf_signature_and_permanent_http_failure() -> None:
    with (
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _request: httpx.Response(
                    200, headers={"Content-Type": "application/pdf"}, content=b"not really a pdf"
                )
            )
        ) as http,
        pytest.raises(ContractViolation, match="PDF signature"),
    ):
        DoeNcrClient(http, sleep=lambda _seconds: None).get(
            "https://prod-cms.doe.gov.ph/documents/d/guest/report-pdf", expected="pdf"
        )

    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(404))) as http:
        client = DoeNcrClient(http, sleep=lambda _seconds: None)
        with pytest.raises(SourceRejected, match="HTTP 404"):
            client.get("https://prod-cms.doe.gov.ph/documents/d/guest/report-pdf", expected="pdf")
        assert client.requests_made == 1


def test_http_error_messages_do_not_include_url_query_values() -> None:
    url = "https://prod-cms.doe.gov.ph/documents/d/guest/report-pdf?token=do-not-log"
    with (
        httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(404))) as http,
        pytest.raises(SourceRejected) as error,
    ):
        DoeNcrClient(http, sleep=lambda _seconds: None).get(url, expected="pdf")

    assert "do-not-log" not in str(error.value)
    assert "?token=" not in str(error.value)


def test_fetch_stops_after_bounded_retries_for_transient_http_failures() -> None:
    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(503))) as http:
        client = DoeNcrClient(http, sleep=lambda _seconds: None, jitter=lambda _attempt: 0)
        with pytest.raises(SourceUnavailable, match="after 4 attempts"):
            client.get("https://prod-cms.doe.gov.ph/documents/d/guest/report-pdf", expected="pdf")

    assert client.requests_made == 4
