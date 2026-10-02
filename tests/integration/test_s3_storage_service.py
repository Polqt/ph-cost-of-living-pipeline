from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
import pytest
from botocore.exceptions import ClientError  # type: ignore[import-untyped]

from phcol.core.errors import ImmutableObjectCollision, LandingError
from phcol.core.settings import SettingsError, load_settings
from phcol.db.migrate import migrate
from phcol.doe import DATASET as DOE_DATASET
from phcol.doe.ncr_archive import ARCHIVE_URL as DOE_ARCHIVE_URL
from phcol.doe.ncr_client import DoeNcrClient
from phcol.pipeline.doe import ingest as ingest_doe
from phcol.pipeline.doe import replay as replay_doe
from phcol.pipeline.ingest import replay
from phcol.pipeline.landing import read_landed
from phcol.pipeline.storage import S3RawStorage, parse_s3_uri, run_key, s3_uri
from tests.support.fake_pxweb import FakePxWeb
from tests.support.pipeline import SCOPE_2026, run_ingest, scalar

_OBJECT_NAMES = ("payload.bin", "invalid-checksum.bin")
pytestmark = pytest.mark.object_storage


@pytest.fixture
def local_s3_run() -> Iterator[tuple[S3RawStorage, str]]:
    if os.environ.get("PHCOL_TEST_S3") != "1":
        pytest.skip("set PHCOL_TEST_S3=1 to opt in to the local AIStor integration test")

    try:
        settings = load_settings()
    except SettingsError as e:
        pytest.fail(f"S3 integration test requires valid local project settings: {e}")
    if (
        settings.object_storage_endpoint_url is None
        or settings.object_storage_access_key_id is None
        or settings.object_storage_secret_access_key is None
    ):
        pytest.fail(
            "configure PHCOL_OBJECT_STORAGE_ENDPOINT_URL and the application access/secret keys"
        )

    endpoint = str(settings.object_storage_endpoint_url)
    parsed_endpoint = urlsplit(endpoint)
    if parsed_endpoint.scheme != "http" or parsed_endpoint.hostname not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        pytest.fail("S3 integration tests only allow an HTTP loopback endpoint; AWS is not allowed")

    storage = S3RawStorage.from_config(
        bucket=settings.object_storage_bucket,
        endpoint_url=endpoint,
        region=settings.object_storage_region,
        access_key_id=settings.object_storage_access_key_id.get_secret_value(),
        secret_access_key=settings.object_storage_secret_access_key.get_secret_value(),
        connect_timeout=2,
        read_timeout=5,
        request_max_attempts=1,
    )
    run_uri = s3_uri(
        settings.object_storage_bucket,
        run_key("test", "s3_adapter", uuid4(), datetime.now(UTC)),
    )
    try:
        yield storage, run_uri
    finally:
        bucket, prefix = parse_s3_uri(run_uri)
        for name in _OBJECT_NAMES:
            storage.client.delete_object(Bucket=bucket, Key=f"{prefix}/{name}")


def test_aistor_round_trips_checksums_and_accepts_matching_retry(
    local_s3_run: tuple[S3RawStorage, str],
) -> None:
    storage, run_uri = local_s3_run
    bucket = storage.bucket
    _, prefix = parse_s3_uri(run_uri)
    key = f"{prefix}/payload.bin"
    payload = b"\xef\xbb\xbfraw\x00PSA bytes"
    expected_checksum = base64.b64encode(hashlib.sha256(payload).digest()).decode("ascii")

    storage.put(run_uri, "payload.bin", payload)

    assert storage.read(run_uri, "payload.bin") == payload
    assert storage.object_uri(run_uri, "payload.bin") == s3_uri(bucket, key)

    # The endpoint's response proves it accepted and retained the full-object checksum.
    response = storage.client.get_object(Bucket=bucket, Key=key, ChecksumMode="ENABLED")
    try:
        assert response.get("ChecksumSHA256") == expected_checksum
        assert bytes(response["Body"].read()) == payload
    finally:
        response["Body"].close()

    # A retry is accepted only after the adapter reads and verifies the existing bytes.
    storage.put(run_uri, "payload.bin", payload)
    assert storage.read(run_uri, "payload.bin") == payload


def test_aistor_rejects_bad_checksum_and_preserves_immutable_bytes(
    local_s3_run: tuple[S3RawStorage, str],
) -> None:
    storage, run_uri = local_s3_run
    bucket = storage.bucket
    _, prefix = parse_s3_uri(run_uri)
    payload = b"first immutable value"

    storage.put(run_uri, "payload.bin", payload)

    with pytest.raises(ImmutableObjectCollision):
        storage.put(run_uri, "payload.bin", b"replacement value")
    assert storage.read(run_uri, "payload.bin") == payload

    bad_payload = b"checksum must not match this body"
    incorrect_checksum = base64.b64encode(hashlib.sha256(b"different bytes").digest()).decode(
        "ascii"
    )
    with pytest.raises(ClientError) as error:
        storage.client.put_object(
            Bucket=bucket,
            Key=f"{prefix}/invalid-checksum.bin",
            Body=bad_payload,
            IfNoneMatch="*",
            ChecksumSHA256=incorrect_checksum,
        )

    assert error.value.response["ResponseMetadata"]["HTTPStatusCode"] == 400
    assert error.value.response["Error"]["Code"] in {
        "BadDigest",
        "XAmzContentSHA256Mismatch",
        "XAmzContentChecksumMismatch",
    }
    with pytest.raises(FileNotFoundError):
        storage.read(run_uri, "invalid-checksum.bin")


def test_aistor_ingest_and_replay_round_trip_with_postgres(
    local_s3_run: tuple[S3RawStorage, str],
    migrated_db: str,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    storage, _ = local_s3_run
    fake = FakePxWeb()
    result = run_ingest(fake, migrated_db, tmp_path, storage=storage)
    assert result.landing_uri.startswith(f"s3://{storage.bucket}/source=psa/")
    storage_event = next(
        record
        for record in caplog.records
        if record.getMessage() == "raw_storage_completed"
        and record.__dict__["run_id"] == str(result.run_id)
    )
    assert storage_event.__dict__["backend"] == "s3"
    assert storage_event.__dict__["stage"] == "landing"
    assert storage_event.__dict__["object_count"] > 1
    assert storage_event.__dict__["bytes_written"] > 0
    assert (
        scalar(
            migrated_db,
            "SELECT landing_uri FROM raw.ingestion_run WHERE run_id = %s",
            (result.run_id,),
        )
        == result.landing_uri
    )
    payload_count = scalar(
        migrated_db,
        "SELECT count(*) FROM raw.source_payload WHERE run_id = %s AND uri LIKE %s",
        (result.run_id, f"s3://{storage.bucket}/%"),
    )
    assert isinstance(payload_count, int) and payload_count > 0
    assert (
        scalar(
            migrated_db,
            "SELECT count(*) FROM raw.psa_cpi_observation_version "
            "WHERE superseded_by_run_id IS NULL",
        )
        == SCOPE_2026
    )

    request_count = len(fake.requests)
    with psycopg.connect(migrated_db, autocommit=True) as conn:
        conn.execute("DROP SCHEMA raw CASCADE")
    migrate(migrated_db)

    try:
        replayed = replay(result.landing_uri, database_url=migrated_db, storage=storage)
        assert len(fake.requests) == request_count
        assert (
            scalar(migrated_db, "SELECT count(*) FROM raw.psa_cpi_observation_version")
            == SCOPE_2026
        )
        assert (
            scalar(
                migrated_db,
                "SELECT replay_of_run_id FROM raw.ingestion_run WHERE run_id = %s",
                (replayed.run_id,),
            )
            == result.run_id
        )
        replay_payload_count = scalar(
            migrated_db,
            "SELECT count(*) FROM raw.source_payload WHERE run_id = %s AND uri LIKE %s",
            (replayed.run_id, f"s3://{storage.bucket}/%"),
        )
        assert isinstance(replay_payload_count, int) and replay_payload_count > 0
    finally:
        manifest = json.loads(storage.read(result.landing_uri, "manifest.json"))
        _, prefix = parse_s3_uri(result.landing_uri)
        for entry in [*manifest["files"], {"name": "manifest.json"}]:
            storage.client.delete_object(
                Bucket=storage.bucket,
                Key=f"{prefix}/{entry['name']}",
            )


def test_aistor_doe_ingest_and_replay_round_trip_with_postgres(
    local_s3_run: tuple[S3RawStorage, str],
    migrated_db: str,
) -> None:
    storage, _unused_run_uri = local_s3_run
    report_url = (
        "https://prod-cms.doe.gov.ph/documents/d/guest/"
        "ncr-price-monitoring-07282026-pdf"
    )
    archive = (
        "<html><table><tr><td><strong>2026</strong></td><td>August"
        f"<a href='{report_url}'>July 28 to August 3</a>"
        "</td></tr></table></html>"
    ).encode()
    report = (
        Path(__file__).parents[1] / "fixtures" / "doe" / "ncr-2026-07-28.pdf"
    ).read_bytes()
    requests: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if str(request.url) == DOE_ARCHIVE_URL:
            return httpx.Response(200, headers={"Content-Type": "text/html"}, content=archive)
        assert str(request.url) == report_url
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=report)

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        captured = ingest_doe(
            month="2026-08",
            database_url=migrated_db,
            storage=storage,
            http=DoeNcrClient(http, sleep=lambda _seconds: None),
        )
    assert captured.landing_uri.startswith(f"s3://{storage.bucket}/source=doe/")

    try:
        replayed = replay_doe(captured.landing_uri, database_url=migrated_db, storage=storage)
        assert replayed.status == "succeeded"
        assert replayed.landing_uri == captured.landing_uri
        assert requests == [DOE_ARCHIVE_URL, report_url]

        with psycopg.connect(migrated_db) as conn:
            run_rows = conn.execute(
                "SELECT mode, status, replay_of_run_id"
                " FROM raw.ingestion_run WHERE dataset = %s ORDER BY started_at, mode",
                (DOE_DATASET,),
            ).fetchall()
            observation_state = conn.execute(
                "SELECT count(*), count(*) FILTER (WHERE last_seen_run_id = %s)"
                " FROM raw.doe_ncr_observation_version",
                (replayed.run_id,),
            ).fetchone()
            payload_count = conn.execute(
                "SELECT count(*) FROM raw.source_payload WHERE run_id = %s",
                (replayed.run_id,),
            ).fetchone()
        assert run_rows == [
            ("ingest", "succeeded", None),
            ("replay", "succeeded", captured.run_id),
        ]
        assert observation_state == (84, 84)
        assert payload_count == (2,)
    finally:
        manifest, _landed = read_landed(storage, captured.landing_uri)
        _, prefix = parse_s3_uri(captured.landing_uri)
        for entry in [*manifest["files"], {"name": "manifest.json"}]:
            storage.client.delete_object(
                Bucket=storage.bucket,
                Key=f"{prefix}/{entry['name']}",
            )


def test_aistor_failed_landing_logs_safe_storage_context(
    local_s3_run: tuple[S3RawStorage, str],
    migrated_db: str,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    storage, _ = local_s3_run
    missing_bucket = f"phcol-missing-{uuid4().hex[:20]}"
    unavailable_storage = S3RawStorage(storage.client, missing_bucket)

    with pytest.raises(LandingError):
        run_ingest(FakePxWeb(), migrated_db, tmp_path, storage=unavailable_storage)

    storage_event = next(
        record for record in caplog.records if record.getMessage() == "raw_storage_failed"
    )
    assert storage_event.__dict__["run_id"]
    assert storage_event.__dict__["dataset"] == "psa_cpi_2018_newgeo"
    assert storage_event.__dict__["backend"] == "s3"
    assert storage_event.__dict__["stage"] == "landing"
    assert storage_event.__dict__["error_class"] == "landing_failed"
    assert storage_event.__dict__["duration_s"] >= 0
    assert storage_event.__dict__["object_count"] == 0
    assert storage_event.__dict__["bytes_written"] == 0
    assert missing_bucket not in repr(storage_event.__dict__)
    assert "payload" not in storage_event.__dict__
