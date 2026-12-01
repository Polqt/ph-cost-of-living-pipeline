from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import boto3  # type: ignore[import-untyped]
import psycopg
import pytest

from phcol.core.errors import ImmutableObjectCollision, LandingIncomplete, LandingIntegrityError
from phcol.db.migrate import migrate
from phcol.pipeline.ingest import replay
from phcol.pipeline.landing import RunLanding, read_landed
from phcol.pipeline.migration import migrate_landing
from phcol.pipeline.storage import (
    MANIFEST,
    FilesystemRawStorage,
    S3RawStorage,
    s3_uri,
)
from tests.support.fake_pxweb import FakePxWeb
from tests.support.pipeline import SCOPE_2026, run_ingest, scalar

pytestmark = pytest.mark.aws_s3


@pytest.fixture(scope="session")
def aws_s3_storage() -> Iterator[S3RawStorage]:
    if os.environ.get("PHCOL_TEST_AWS_S3") != "1":
        pytest.skip("set PHCOL_TEST_AWS_S3=1 for the opt-in AWS S3 integration test")

    bucket = os.environ.get("PHCOL_AWS_S3_TEST_BUCKET")
    region = os.environ.get("PHCOL_AWS_S3_TEST_REGION")
    if not bucket or not region:
        pytest.fail("set PHCOL_AWS_S3_TEST_BUCKET and PHCOL_AWS_S3_TEST_REGION")
    if "-dev-" not in bucket and not bucket.endswith("-dev"):
        pytest.fail("AWS S3 integration tests require a development bucket name containing '-dev'")
    if boto3.Session(region_name=region).get_credentials() is None:
        pytest.fail("AWS S3 integration test has no credentials in the boto3 default chain")

    yield S3RawStorage.from_aws_config(
        bucket=bucket,
        region=region,
        connect_timeout=3,
        read_timeout=10,
        request_max_attempts=1,
    )


def _new_test_uri(storage: S3RawStorage, dataset: str) -> str:
    return storage.new_run_uri("psa", dataset, uuid4(), datetime.now(UTC))


def test_aws_s3_write_once_integrity_and_manifest_contract(
    aws_s3_storage: S3RawStorage,
) -> None:
    storage = aws_s3_storage
    run_uri = _new_test_uri(storage, "aws_s3_contract_probe")
    run_id = uuid4()
    storage.create_run(run_uri)

    with pytest.raises(LandingIncomplete):
        read_landed(storage, run_uri)

    landing = RunLanding(storage, run_uri)
    payload = b"source-native fixture bytes for AWS S3 verification"
    landing.write("payload.bin", "data", payload)
    landing.write_manifest(
        run_id=run_id,
        dataset="aws_s3_contract_probe",
        requested_start=None,
        requested_end=None,
        resolved_years=[],
        requests_made=0,
    )

    manifest, files = read_landed(storage, run_uri)
    assert manifest["run_id"] == str(run_id)
    assert files["payload.bin"] == payload
    assert storage.read(run_uri, MANIFEST)

    storage.put(run_uri, "payload.bin", payload)
    with pytest.raises(ImmutableObjectCollision):
        storage.put(run_uri, "payload.bin", payload + b"changed")

    corrupt_uri = _new_test_uri(storage, "aws_s3_corruption_probe")
    corrupt_run_id = uuid4()
    storage.create_run(corrupt_uri)
    storage.put(corrupt_uri, "payload.bin", payload)
    corrupt_manifest = {
        "manifest_version": 1,
        "run_id": str(corrupt_run_id),
        "dataset": "aws_s3_corruption_probe",
        "requested_start": None,
        "requested_end": None,
        "resolved_years": [],
        "requests_made": 0,
        "files": [
            {
                "name": "payload.bin",
                "kind": "data",
                "sha256": hashlib.sha256(b"different bytes").hexdigest(),
                "size": len(payload),
                "http": None,
            }
        ],
    }
    storage.put(corrupt_uri, MANIFEST, json.dumps(corrupt_manifest).encode())
    with pytest.raises(LandingIntegrityError, match="checksum mismatch"):
        read_landed(storage, corrupt_uri)


def test_aws_s3_landing_replays_offline_into_postgres(
    aws_s3_storage: S3RawStorage,
    migrated_db: str,
    tmp_path: Path,
) -> None:
    storage = aws_s3_storage
    fake = FakePxWeb()
    captured = run_ingest(fake, migrated_db, tmp_path)
    request_count = len(fake.requests)
    manifest = json.loads((captured.landing_folder / MANIFEST).read_bytes())
    landed_payload_count = len(manifest["files"])

    relative_key = captured.landing_folder.relative_to(tmp_path).as_posix()
    aws_run_uri = s3_uri(storage.bucket, relative_key)
    storage.create_run(aws_run_uri)
    for path in sorted(captured.landing_folder.iterdir()):
        if path.name != MANIFEST:
            storage.put(aws_run_uri, path.name, path.read_bytes())
    storage.put(aws_run_uri, MANIFEST, (captured.landing_folder / MANIFEST).read_bytes())

    with psycopg.connect(migrated_db, autocommit=True) as conn:
        conn.execute("DROP SCHEMA raw CASCADE")
    migrate(migrated_db)

    replayed = replay(aws_run_uri, database_url=migrated_db, storage=storage)

    assert replayed.status == "succeeded"
    assert len(fake.requests) == request_count
    assert scalar(migrated_db, "SELECT count(*) FROM raw.psa_cpi_observation_version") == SCOPE_2026
    assert (
        scalar(
            migrated_db,
            "SELECT count(*) FROM raw.source_payload WHERE run_id = %s AND uri LIKE 's3://%'",
            (replayed.run_id,),
        )
        == landed_payload_count
    )


def test_aws_s3_migrates_verified_filesystem_landing_last_manifest(
    aws_s3_storage: S3RawStorage, tmp_path: Path
) -> None:
    source = FilesystemRawStorage(tmp_path)
    source_uri = source.new_run_uri("psa", "aws_s3_migration_probe", uuid4(), datetime.now(UTC))
    landing = RunLanding.create(source, source_uri)
    payload = b"fixture-only historical landing"
    landing.write("payload.bin", "data", payload)
    landing.write_manifest(
        run_id=uuid4(),
        dataset="aws_s3_migration_probe",
        requested_start=None,
        requested_end=None,
        resolved_years=[],
        requests_made=0,
    )

    records = migrate_landing(source, tmp_path, aws_s3_storage, source_uri)

    assert all(record.status == "migrated" for record in records)
    target_uri = records[0].destination_object_uri.removesuffix("/payload.bin")
    manifest, files = read_landed(aws_s3_storage, target_uri)
    assert manifest["dataset"] == "aws_s3_migration_probe"
    assert files["payload.bin"] == payload
