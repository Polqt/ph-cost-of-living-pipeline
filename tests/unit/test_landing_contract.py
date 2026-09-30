import hashlib
import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from uuid import UUID

import pytest

from phcol.core.errors import LandingError
from phcol.pipeline.landing import RunLanding, read_landed
from phcol.pipeline.storage import (
    FilesystemRawStorage,
    object_key,
    parse_s3_uri,
    run_folder,
    run_key,
    s3_uri,
    validate_object_name,
)

RUN_ID = UUID("7cd6a42d-8864-4c08-9e1c-21d4cd80f324")


class CorruptingStorage:
    backend: Literal["filesystem"] = "filesystem"

    def __init__(self) -> None:
        self.storage = FilesystemRawStorage()

    def create_run(self, run_uri: str) -> None:
        self.storage.create_run(run_uri)

    def new_run_uri(self, source: str, dataset: str, run_id: UUID, started_at: datetime) -> str:
        return self.storage.new_run_uri(source, dataset, run_id, started_at)

    def put(self, run_uri: str, name: str, data: bytes) -> None:
        self.storage.put(run_uri, name, data)

    def read(self, run_uri: str, name: str) -> bytes:
        data = self.storage.read(run_uri, name)
        return b"corrupt" if name != "manifest.json" else data

    def object_uri(self, run_uri: str, name: str) -> str:
        return self.storage.object_uri(run_uri, name)


class CorruptAfterFirstReadStorage(CorruptingStorage):
    def __init__(self) -> None:
        super().__init__()
        self.payload_reads = 0

    def read(self, run_uri: str, name: str) -> bytes:
        data = self.storage.read(run_uri, name)
        if name == "manifest.json":
            return data
        self.payload_reads += 1
        return b"corrupt" if self.payload_reads > 1 else data


def test_run_key_preserves_layout_and_uses_utc() -> None:
    started_at = datetime(2024, 1, 1, 3, 0, tzinfo=timezone(timedelta(hours=8)))

    key = run_key("psa", "psa_cpi_2018_newgeo", RUN_ID, started_at)

    assert key == (
        "source=psa/dataset=psa_cpi_2018_newgeo/extract_date=2023-12-31/"
        "run=20231231T190000Z_7cd6a42d-8864-4c08-9e1c-21d4cd80f324"
    )


def test_run_folder_uses_the_same_logical_key(tmp_path: Path) -> None:
    started_at = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)

    folder = run_folder(tmp_path, "psa", "psa_cpi_2018_newgeo", RUN_ID, started_at)

    assert folder == (
        tmp_path
        / "source=psa"
        / "dataset=psa_cpi_2018_newgeo"
        / "extract_date=2024-01-01"
        / "run=20240101T000000Z_7cd6a42d-8864-4c08-9e1c-21d4cd80f324"
    )


@pytest.mark.parametrize(
    "component", ["", ".", "..", "psa/raw", r"psa\raw", "psa raw", "ps:a", "psá"]
)
def test_run_key_rejects_unsafe_components(component: str) -> None:
    with pytest.raises(ValueError):
        run_key(component, "psa_cpi_2018_newgeo", RUN_ID, datetime.now(UTC))


@pytest.mark.parametrize(
    "name",
    [
        "",
        ".",
        "..",
        "../outside.json",
        r"..\outside.json",
        "a/b.json",
        "a b.json",
        "a:b.json",
        "é.json",
    ],
)
def test_validate_object_name_rejects_path_components(name: str) -> None:
    with pytest.raises(ValueError):
        validate_object_name(name)


def test_object_key_and_s3_uri_are_canonical() -> None:
    key = "source=psa/dataset=psa_cpi_2018_newgeo/extract_date=2024-01-01/run=run-1"

    assert object_key(key, "part-0001.json") == f"{key}/part-0001.json"
    assert s3_uri("phcol-raw", object_key(key, "part-0001.json")) == (
        "s3://phcol-raw/source=psa/dataset=psa_cpi_2018_newgeo/"
        "extract_date=2024-01-01/run=run-1/part-0001.json"
    )


def test_s3_uri_percent_encodes_unsafe_uri_characters() -> None:
    assert s3_uri("phcol-raw", "source=psa/file#.json") == (
        "s3://phcol-raw/source=psa/file%23.json"
    )


def test_parse_s3_uri_round_trips_canonical_bucket_and_key() -> None:
    uri = "s3://phcol-raw/source=psa/dataset=cpi/extract_date=2024-01-01/run=run-1/file%23.json"

    assert parse_s3_uri(uri) == (
        "phcol-raw",
        "source=psa/dataset=cpi/extract_date=2024-01-01/run=run-1/file#.json",
    )


@pytest.mark.parametrize(
    "uri",
    [
        "file:///tmp/source=psa/run=one",
        "s3://phcol-raw/../outside.json",
        "s3://phcol-raw/source=psa/file name.json",
        "s3://phcol-raw/source=psa/file#.json",
        "s3://user@phcol-raw/source=psa/file.json",
        "s3://phcol-raw:9000/source=psa/file.json",
        "s3://phcol-raw/source=psa/file.json?version=1",
    ],
)
def test_parse_s3_uri_rejects_noncanonical_or_unsafe_uris(uri: str) -> None:
    with pytest.raises(ValueError):
        parse_s3_uri(uri)


@pytest.mark.parametrize("bucket", ["", "bad/bucket", "BadBucket", "a..b"])
def test_s3_uri_rejects_invalid_bucket_names(bucket: str) -> None:
    with pytest.raises(ValueError):
        s3_uri(bucket, "source=psa/run=one")


@pytest.mark.parametrize(
    "key", ["source=psa/file name.json", "source=psa/bad:key.json", "source=psá/file.json"]
)
def test_s3_uri_rejects_nonportable_keys(key: str) -> None:
    with pytest.raises(ValueError):
        s3_uri("phcol-raw", key)


def test_run_landing_refuses_object_name_that_escapes_run_folder(tmp_path: Path) -> None:
    folder = tmp_path / "landing"
    landing = RunLanding.create(FilesystemRawStorage(), folder.resolve().as_uri())

    with pytest.raises(LandingError, match="invalid landed filename"):
        landing.write("../outside.json", "data", b"payload")

    assert not (tmp_path / "outside.json").exists()


def test_run_landing_rejects_bytes_that_change_after_storage_write(tmp_path: Path) -> None:
    storage = CorruptingStorage()
    run_uri = (tmp_path / "landing").resolve().as_uri()
    landing = RunLanding.create(storage, run_uri)

    with pytest.raises(LandingError, match="read-back"):
        landing.write("listing.json", "listing", b"source bytes")

    assert landing.files == []
    assert not (tmp_path / "landing" / "manifest.json").exists()


def test_read_landed_rejects_backslash_filename_for_cross_platform_safety(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "landing"
    folder.mkdir()
    name = r"..\outside.json"
    payload = b"payload"
    manifest = {
        "manifest_version": 1,
        "run_id": str(RUN_ID),
        "dataset": "psa_cpi_2018_newgeo",
        "requested_start": None,
        "requested_end": None,
        "resolved_years": [],
        "requests_made": 1,
        "files": [
            {
                "name": name,
                "kind": "data",
                "sha256": hashlib.sha256(payload).hexdigest(),
                "size": len(payload),
                "http": None,
            }
        ],
    }
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(LandingError, match="invalid landed filename"):
        read_landed(FilesystemRawStorage(), folder.resolve().as_uri())


def test_read_landed_accepts_existing_manifest_version_one(tmp_path: Path) -> None:
    folder = tmp_path / "landing"
    folder.mkdir()
    payload = b"source-native payload bytes"
    (folder / "listing.json").write_bytes(payload)
    manifest = {
        "manifest_version": 1,
        "run_id": str(RUN_ID),
        "dataset": "psa_cpi_2018_newgeo",
        "requested_start": None,
        "requested_end": None,
        "resolved_years": [],
        "requests_made": 1,
        "files": [
            {
                "name": "listing.json",
                "kind": "listing",
                "sha256": hashlib.sha256(payload).hexdigest(),
                "size": len(payload),
                "http": None,
            }
        ],
    }
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    actual_manifest, files = read_landed(FilesystemRawStorage(), folder.resolve().as_uri())

    assert actual_manifest["manifest_version"] == 1
    assert files == {"listing.json": payload}


@pytest.mark.parametrize("manifest_bytes", [b"[]", b"\xff"])
def test_read_landed_classifies_invalid_manifest_json(
    tmp_path: Path, manifest_bytes: bytes
) -> None:
    folder = tmp_path / "landing"
    folder.mkdir()
    (folder / "manifest.json").write_bytes(manifest_bytes)

    with pytest.raises(LandingError) as error:
        read_landed(FilesystemRawStorage(), folder.resolve().as_uri())

    assert error.value.error_class == "invalid_manifest"


def test_read_landed_classifies_payload_checksum_mismatch(tmp_path: Path) -> None:
    folder = tmp_path / "landing"
    folder.mkdir()
    (folder / "listing.json").write_bytes(b"source bytes")
    manifest = {
        "manifest_version": 1,
        "run_id": str(RUN_ID),
        "dataset": "psa_cpi_2018_newgeo",
        "requested_start": None,
        "requested_end": None,
        "resolved_years": [],
        "requests_made": 1,
        "files": [
            {
                "name": "listing.json",
                "kind": "listing",
                "sha256": "0" * 64,
                "size": len(b"source bytes"),
                "http": None,
            }
        ],
    }
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(LandingError, match="checksum mismatch") as error:
        read_landed(FilesystemRawStorage(), folder.resolve().as_uri())

    assert error.value.error_class == "landing_integrity_error"


def test_read_landed_classifies_missing_listed_object_as_incomplete(tmp_path: Path) -> None:
    folder = tmp_path / "landing"
    folder.mkdir()
    manifest = {
        "manifest_version": 1,
        "run_id": str(RUN_ID),
        "dataset": "psa_cpi_2018_newgeo",
        "requested_start": None,
        "requested_end": None,
        "resolved_years": [],
        "requests_made": 1,
        "files": [
            {
                "name": "listing.json",
                "kind": "listing",
                "sha256": hashlib.sha256(b"source bytes").hexdigest(),
                "size": len(b"source bytes"),
                "http": None,
            }
        ],
    }
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(LandingError, match="manifest-listed object missing") as error:
        read_landed(FilesystemRawStorage(), folder.resolve().as_uri())

    assert error.value.error_class == "landing_incomplete"


def test_write_manifest_verifies_all_landed_objects_after_manifest_write(tmp_path: Path) -> None:
    storage = CorruptAfterFirstReadStorage()
    run_uri = (tmp_path / "landing").resolve().as_uri()
    landing = RunLanding.create(storage, run_uri)
    landing.write("listing.json", "listing", b"source bytes")

    with pytest.raises(LandingError, match="checksum mismatch") as error:
        landing.write_manifest(
            run_id=str(RUN_ID),
            dataset="psa_cpi_2018_newgeo",
            requested_start=None,
            requested_end=None,
            resolved_years=[],
            requests_made=1,
        )

    assert error.value.error_class == "landing_integrity_error"
    assert (tmp_path / "landing" / "manifest.json").exists()
