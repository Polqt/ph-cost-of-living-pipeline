import json
from pathlib import Path

import pytest

from phcol.core.errors import ImmutableObjectCollision, LandingError, StorageUnavailable
from phcol.pipeline.landing import RunLanding, read_landed
from phcol.pipeline.storage import FilesystemRawStorage


def test_filesystem_storage_round_trips_exact_bytes_and_returns_file_uri(tmp_path: Path) -> None:
    storage = FilesystemRawStorage()
    run_uri = (tmp_path / "run").resolve().as_uri()
    storage.create_run(run_uri)
    payload = b"\xef\xbb\xbfsource-native\x00bytes"

    storage.put(run_uri, "payload.json", payload)

    assert storage.read(run_uri, "payload.json") == payload
    assert (
        storage.object_uri(run_uri, "payload.json") == (tmp_path / "run" / "payload.json").as_uri()
    )


def test_filesystem_storage_does_not_overwrite_an_existing_object(tmp_path: Path) -> None:
    storage = FilesystemRawStorage()
    run_uri = (tmp_path / "run").resolve().as_uri()
    storage.create_run(run_uri)
    storage.put(run_uri, "payload.json", b"first")

    with pytest.raises(ImmutableObjectCollision, match="immutable filesystem object collision"):
        storage.put(run_uri, "payload.json", b"replacement")

    assert storage.read(run_uri, "payload.json") == b"first"


def test_filesystem_storage_classifies_write_io_errors_as_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = FilesystemRawStorage()
    run_uri = (tmp_path / "run").resolve().as_uri()
    storage.create_run(run_uri)

    def fail_open(self: Path, *args: object, **kwargs: object) -> None:
        raise PermissionError("read-only storage")

    monkeypatch.setattr(Path, "open", fail_open)

    with pytest.raises(StorageUnavailable, match=r"cannot write payload.json"):
        storage.put(run_uri, "payload.json", b"payload")


def test_filesystem_storage_classifies_read_io_errors_as_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = FilesystemRawStorage()
    run_uri = (tmp_path / "run").resolve().as_uri()
    storage.create_run(run_uri)

    def fail_read_bytes(self: Path) -> bytes:
        raise PermissionError("read-only storage")

    monkeypatch.setattr(Path, "read_bytes", fail_read_bytes)

    with pytest.raises(StorageUnavailable, match=r"cannot read payload.json"):
        storage.read(run_uri, "payload.json")


def test_filesystem_storage_classifies_create_run_io_errors_as_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = FilesystemRawStorage()
    run_uri = (tmp_path / "run").resolve().as_uri()

    def fail_mkdir(self: Path, *args: object, **kwargs: object) -> None:
        raise PermissionError("read-only storage")

    monkeypatch.setattr(Path, "mkdir", fail_mkdir)

    with pytest.raises(StorageUnavailable, match="cannot create run folder"):
        storage.create_run(run_uri)


def test_filesystem_storage_rejects_path_traversal(tmp_path: Path) -> None:
    storage = FilesystemRawStorage()
    run_uri = (tmp_path / "run").resolve().as_uri()
    storage.create_run(run_uri)

    with pytest.raises(LandingError, match="invalid landed filename"):
        storage.put(run_uri, "../outside.json", b"must not escape")

    assert not (tmp_path / "outside.json").exists()


def test_landing_manifest_is_the_completion_marker(tmp_path: Path) -> None:
    storage = FilesystemRawStorage()
    run_uri = (tmp_path / "run").resolve().as_uri()
    landing = RunLanding.create(storage, run_uri)
    landing.write("listing.json", "listing", b"{}")

    with pytest.raises(LandingError, match=r"no manifest\.json") as error:
        read_landed(storage, run_uri)
    assert error.value.error_class == "landing_incomplete"

    landing.write_manifest(
        run_id="7cd6a42d-8864-4c08-9e1c-21d4cd80f324",
        dataset="psa_cpi_2018_newgeo",
        requested_start=None,
        requested_end=None,
        resolved_years=[],
        requests_made=1,
    )

    manifest, files = read_landed(storage, run_uri)

    assert manifest["manifest_version"] == 1
    assert json.loads(storage.read(run_uri, "manifest.json"))["files"][0]["name"] == "listing.json"
    assert files == {"listing.json": b"{}"}


def test_filesystem_storage_reads_legacy_file_uri(tmp_path: Path) -> None:
    storage = FilesystemRawStorage()
    folder = tmp_path / "old" / "source=psa" / "dataset=cpi" / "run=old"
    folder.mkdir(parents=True)
    (folder / "listing.json").write_bytes(b"old bytes")

    assert storage.read(folder.resolve().as_uri(), "listing.json") == b"old bytes"
