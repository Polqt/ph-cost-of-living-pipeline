from __future__ import annotations

import base64
import hashlib
from datetime import UTC, datetime
from io import BytesIO
from uuid import UUID

import boto3  # type: ignore[import-untyped]
import pytest
from botocore.client import BaseClient  # type: ignore[import-untyped]
from botocore.response import StreamingBody  # type: ignore[import-untyped]
from botocore.stub import Stubber  # type: ignore[import-untyped]

import phcol.pipeline.storage as storage_module
from phcol.core.errors import LandingError, LandingIntegrityError
from phcol.pipeline.storage import S3RawStorage, s3_uri

_RUN_KEY = (
    "source=psa/dataset=cpi/extract_date=2026-09-29/"
    "run=20260929T000000Z_123e4567-e89b-12d3-a456-426614174000"
)
_RUN_URI = s3_uri("phcol-raw", _RUN_KEY)


def _client() -> BaseClient:
    return boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="test-access",
        aws_secret_access_key="test-secret",
    )


def test_s3_storage_uses_create_only_put_with_sha256_checksum() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")
    body = b"PSA source bytes\x00"
    digest = base64.b64encode(hashlib.sha256(body).digest()).decode("ascii")

    with Stubber(client) as stubber:
        stubber.add_response(
            "put_object",
            {"ETag": '"etag-is-not-identity"'},
            {
                "Bucket": "phcol-raw",
                "Key": f"{_RUN_KEY}/part-0001.json",
                "Body": body,
                "IfNoneMatch": "*",
                "ChecksumSHA256": digest,
            },
        )

        storage.put(_RUN_URI, "part-0001.json", body)

        stubber.assert_no_pending_responses()


def test_s3_storage_creates_canonical_run_uri() -> None:
    storage = S3RawStorage(_client(), bucket="phcol-raw")

    uri = storage.new_run_uri(
        "psa",
        "psa_cpi_2018_newgeo",
        UUID("123e4567-e89b-12d3-a456-426614174000"),
        datetime(2026, 9, 29, tzinfo=UTC),
    )
    assert uri == (
        "s3://phcol-raw/source=psa/dataset=psa_cpi_2018_newgeo/"
        "extract_date=2026-09-29/run=20260929T000000Z_"
        "123e4567-e89b-12d3-a456-426614174000"
    )


def test_s3_storage_lists_canonical_run_prefixes_from_paginated_objects() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")

    with Stubber(client) as stubber:
        stubber.add_response(
            "list_objects_v2",
            {
                "IsTruncated": False,
                "Name": "phcol-raw",
                "Prefix": "",
                "MaxKeys": 1000,
                "KeyCount": 2,
                "Contents": [
                    {
                        "Key": f"{_RUN_KEY}/manifest.json",
                        "LastModified": datetime(2026, 9, 29, tzinfo=UTC),
                        "ETag": '"manifest"',
                        "Size": 10,
                        "StorageClass": "STANDARD",
                    },
                    {
                        "Key": f"{_RUN_KEY}/part-0001.json",
                        "LastModified": datetime(2026, 9, 29, tzinfo=UTC),
                        "ETag": '"payload"',
                        "Size": 10,
                        "StorageClass": "STANDARD",
                    },
                ],
            },
            {"Bucket": "phcol-raw"},
        )

        assert storage.list_run_uris() == [_RUN_URI]

        stubber.assert_no_pending_responses()


def test_s3_storage_can_write_the_reserved_completion_manifest() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")
    body = b'{"manifest_version":1}'
    digest = base64.b64encode(hashlib.sha256(body).digest()).decode("ascii")

    with Stubber(client) as stubber:
        stubber.add_response(
            "put_object",
            {"ETag": '"not-used-as-identity"'},
            {
                "Bucket": "phcol-raw",
                "Key": f"{_RUN_KEY}/manifest.json",
                "Body": body,
                "IfNoneMatch": "*",
                "ChecksumSHA256": digest,
            },
        )

        storage.put(_RUN_URI, "manifest.json", body)

        stubber.assert_no_pending_responses()


def test_s3_storage_accepts_identical_retry_after_conditional_conflict() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")
    body = b"same object bytes"
    put_params = {
        "Bucket": "phcol-raw",
        "Key": f"{_RUN_KEY}/part-0001.json",
        "Body": body,
        "IfNoneMatch": "*",
        "ChecksumSHA256": base64.b64encode(hashlib.sha256(body).digest()).decode("ascii"),
    }

    with Stubber(client) as stubber:
        stubber.add_client_error(
            "put_object",
            service_error_code="PreconditionFailed",
            http_status_code=412,
            expected_params=put_params,
        )
        stubber.add_response(
            "get_object",
            {
                "Body": StreamingBody(BytesIO(body), len(body)),
                "ContentLength": len(body),
                "ETag": '"not-used-as-identity"',
            },
            {"Bucket": "phcol-raw", "Key": f"{_RUN_KEY}/part-0001.json"},
        )

        storage.put(_RUN_URI, "part-0001.json", body)

        stubber.assert_no_pending_responses()


def test_s3_storage_rejects_different_bytes_at_an_existing_key() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")
    expected = b"new bytes"
    existing = b"old bytes"
    put_params = {
        "Bucket": "phcol-raw",
        "Key": f"{_RUN_KEY}/part-0001.json",
        "Body": expected,
        "IfNoneMatch": "*",
        "ChecksumSHA256": base64.b64encode(hashlib.sha256(expected).digest()).decode("ascii"),
    }

    with Stubber(client) as stubber:
        stubber.add_client_error(
            "put_object",
            service_error_code="PreconditionFailed",
            http_status_code=412,
            expected_params=put_params,
        )
        stubber.add_response(
            "get_object",
            {
                "Body": StreamingBody(BytesIO(existing), len(existing)),
                "ContentLength": len(existing),
                "ETag": '"not-used-as-identity"',
            },
            {"Bucket": "phcol-raw", "Key": f"{_RUN_KEY}/part-0001.json"},
        )

        with pytest.raises(LandingError, match="immutable S3 object collision") as error:
            storage.put(_RUN_URI, "part-0001.json", expected)

        assert error.value.error_class == "immutable_collision"
        stubber.assert_no_pending_responses()


@pytest.mark.parametrize(
    ("error_code", "exception"),
    [("NoSuchKey", FileNotFoundError), ("NoSuchBucket", LandingError)],
)
def test_s3_storage_distinguishes_missing_object_from_missing_bucket(
    error_code: str, exception: type[Exception]
) -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")

    with Stubber(client) as stubber:
        stubber.add_client_error(
            "get_object",
            service_error_code=error_code,
            http_status_code=404,
            expected_params={"Bucket": "phcol-raw", "Key": f"{_RUN_KEY}/missing.json"},
        )

        with pytest.raises(exception):
            storage.read(_RUN_URI, "missing.json")

        stubber.assert_no_pending_responses()


def test_s3_storage_classifies_service_unavailable_separately() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")

    with Stubber(client) as stubber:
        stubber.add_client_error(
            "get_object",
            service_error_code="InternalError",
            http_status_code=503,
            expected_params={"Bucket": "phcol-raw", "Key": f"{_RUN_KEY}/part-0001.json"},
        )

        with pytest.raises(LandingError) as error:
            storage.read(_RUN_URI, "part-0001.json")

        assert error.value.error_class == "storage_unavailable"
        stubber.assert_no_pending_responses()


def test_s3_storage_classifies_missing_response_body_as_integrity_error() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")

    with Stubber(client) as stubber:
        stubber.add_response(
            "get_object",
            {"ContentLength": 0},
            {"Bucket": "phcol-raw", "Key": f"{_RUN_KEY}/part-0001.json"},
        )

        with pytest.raises(LandingIntegrityError) as error:
            storage.read(_RUN_URI, "part-0001.json")

        assert error.value.error_class == "landing_integrity_error"
        stubber.assert_no_pending_responses()


def test_s3_storage_classifies_write_service_unavailable_separately() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")
    body = b"raw bytes"
    put_params = {
        "Bucket": "phcol-raw",
        "Key": f"{_RUN_KEY}/part-0001.json",
        "Body": body,
        "IfNoneMatch": "*",
        "ChecksumSHA256": base64.b64encode(hashlib.sha256(body).digest()).decode("ascii"),
    }

    with Stubber(client) as stubber:
        for _ in range(2):
            stubber.add_client_error(
                "put_object",
                service_error_code="InternalError",
                http_status_code=503,
                expected_params=put_params,
            )
            stubber.add_client_error(
                "get_object",
                service_error_code="NoSuchKey",
                http_status_code=404,
                expected_params={"Bucket": "phcol-raw", "Key": f"{_RUN_KEY}/part-0001.json"},
            )

        with pytest.raises(LandingError) as error:
            storage.put(_RUN_URI, "part-0001.json", body)

        assert error.value.error_class == "storage_unavailable"
        stubber.assert_no_pending_responses()


def test_s3_storage_retries_ambiguous_server_error_when_object_is_absent() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")
    body = b"raw bytes"
    put_params = {
        "Bucket": "phcol-raw",
        "Key": f"{_RUN_KEY}/part-0001.json",
        "Body": body,
        "IfNoneMatch": "*",
        "ChecksumSHA256": base64.b64encode(hashlib.sha256(body).digest()).decode("ascii"),
    }

    with Stubber(client) as stubber:
        stubber.add_client_error(
            "put_object",
            service_error_code="InternalError",
            http_status_code=503,
            expected_params=put_params,
        )
        stubber.add_client_error(
            "get_object",
            service_error_code="NoSuchKey",
            http_status_code=404,
            expected_params={"Bucket": "phcol-raw", "Key": f"{_RUN_KEY}/part-0001.json"},
        )
        stubber.add_response("put_object", {}, put_params)

        storage.put(_RUN_URI, "part-0001.json", body)

        stubber.assert_no_pending_responses()


def test_s3_storage_retries_ambiguous_write_when_missing_object_is_forbidden() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")
    body = b"raw bytes"
    put_params = {
        "Bucket": "phcol-raw",
        "Key": f"{_RUN_KEY}/part-0001.json",
        "Body": body,
        "IfNoneMatch": "*",
        "ChecksumSHA256": base64.b64encode(hashlib.sha256(body).digest()).decode("ascii"),
    }

    with Stubber(client) as stubber:
        stubber.add_client_error(
            "put_object",
            service_error_code="InternalError",
            http_status_code=503,
            expected_params=put_params,
        )
        # AWS may return 403 instead of 404 for a missing key without s3:ListBucket.
        stubber.add_client_error(
            "get_object",
            service_error_code="AccessDenied",
            http_status_code=403,
            expected_params={"Bucket": "phcol-raw", "Key": f"{_RUN_KEY}/part-0001.json"},
        )
        stubber.add_response("put_object", {}, put_params)

        storage.put(_RUN_URI, "part-0001.json", body)

        stubber.assert_no_pending_responses()


def test_s3_storage_verifies_conditional_conflict_after_inconclusive_reconciliation() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")
    body = b"raw bytes"
    put_params = {
        "Bucket": "phcol-raw",
        "Key": f"{_RUN_KEY}/part-0001.json",
        "Body": body,
        "IfNoneMatch": "*",
        "ChecksumSHA256": base64.b64encode(hashlib.sha256(body).digest()).decode("ascii"),
    }

    with Stubber(client) as stubber:
        stubber.add_client_error(
            "put_object",
            service_error_code="InternalError",
            http_status_code=503,
            expected_params=put_params,
        )
        stubber.add_client_error(
            "get_object",
            service_error_code="AccessDenied",
            http_status_code=403,
            expected_params={"Bucket": "phcol-raw", "Key": f"{_RUN_KEY}/part-0001.json"},
        )
        stubber.add_client_error(
            "put_object",
            service_error_code="PreconditionFailed",
            http_status_code=412,
            expected_params=put_params,
        )
        stubber.add_response(
            "get_object",
            {"Body": StreamingBody(BytesIO(body), len(body)), "ContentLength": len(body)},
            {"Bucket": "phcol-raw", "Key": f"{_RUN_KEY}/part-0001.json"},
        )

        storage.put(_RUN_URI, "part-0001.json", body)

        stubber.assert_no_pending_responses()


def test_s3_storage_accepts_ambiguous_server_error_when_object_was_committed() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")
    body = b"raw bytes"
    put_params = {
        "Bucket": "phcol-raw",
        "Key": f"{_RUN_KEY}/part-0001.json",
        "Body": body,
        "IfNoneMatch": "*",
        "ChecksumSHA256": base64.b64encode(hashlib.sha256(body).digest()).decode("ascii"),
    }

    with Stubber(client) as stubber:
        stubber.add_client_error(
            "put_object",
            service_error_code="InternalError",
            http_status_code=503,
            expected_params=put_params,
        )
        stubber.add_response(
            "get_object",
            {
                "Body": StreamingBody(BytesIO(body), len(body)),
                "ContentLength": len(body),
            },
            {"Bucket": "phcol-raw", "Key": f"{_RUN_KEY}/part-0001.json"},
        )

        storage.put(_RUN_URI, "part-0001.json", body)

        stubber.assert_no_pending_responses()


@pytest.mark.parametrize("error_code", ["BadDigest", "XAmzContentChecksumMismatch"])
def test_s3_storage_classifies_server_checksum_rejection_as_integrity_error(
    error_code: str,
) -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")
    body = b"raw bytes"
    put_params = {
        "Bucket": "phcol-raw",
        "Key": f"{_RUN_KEY}/part-0001.json",
        "Body": body,
        "IfNoneMatch": "*",
        "ChecksumSHA256": base64.b64encode(hashlib.sha256(body).digest()).decode("ascii"),
    }

    with Stubber(client) as stubber:
        stubber.add_client_error(
            "put_object",
            service_error_code=error_code,
            http_status_code=400,
            expected_params=put_params,
        )

        with pytest.raises(LandingIntegrityError) as error:
            storage.put(_RUN_URI, "part-0001.json", body)

        assert error.value.error_class == "landing_integrity_error"
        stubber.assert_no_pending_responses()


def test_s3_storage_classifies_exhausted_conditional_conflicts_as_unavailable() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")
    body = b"raw bytes"
    put_params = {
        "Bucket": "phcol-raw",
        "Key": f"{_RUN_KEY}/part-0001.json",
        "Body": body,
        "IfNoneMatch": "*",
        "ChecksumSHA256": base64.b64encode(hashlib.sha256(body).digest()).decode("ascii"),
    }

    with Stubber(client) as stubber:
        for _ in range(2):
            stubber.add_client_error(
                "put_object",
                service_error_code="ConditionalRequestConflict",
                http_status_code=409,
                expected_params=put_params,
            )
        stubber.add_client_error(
            "get_object",
            service_error_code="NoSuchKey",
            http_status_code=404,
            expected_params={"Bucket": "phcol-raw", "Key": f"{_RUN_KEY}/part-0001.json"},
        )

        with pytest.raises(LandingError) as error:
            storage.put(_RUN_URI, "part-0001.json", body)

        assert error.value.error_class == "storage_unavailable"
        stubber.assert_no_pending_responses()


def test_s3_storage_rejects_a_run_uri_for_another_bucket() -> None:
    storage = S3RawStorage(_client(), bucket="phcol-raw")

    with pytest.raises(LandingError, match="does not match configured bucket"):
        storage.create_run(s3_uri("another-bucket", _RUN_KEY))


def test_s3_storage_rejects_unsafe_object_names_before_request() -> None:
    client = _client()
    storage = S3RawStorage(client, bucket="phcol-raw")

    with Stubber(client) as stubber:
        with pytest.raises(LandingError, match="invalid landed filename"):
            storage.put(_RUN_URI, "../outside.json", b"must not escape")

        stubber.assert_no_pending_responses()


def test_s3_storage_rejects_payloads_above_single_put_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(storage_module, "MAX_SINGLE_PUT_BYTES", 1)
    storage = S3RawStorage(_client(), bucket="phcol-raw")

    with pytest.raises(LandingError, match="single-PutObject limit"):
        storage.put(_RUN_URI, "part-0001.json", b"too large")
