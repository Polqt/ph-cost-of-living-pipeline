from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID

import pytest

from phcol.core.errors import ImmutableObjectCollision
from phcol.pipeline.landing import RunLanding
from phcol.pipeline.migration import (
    MigrationRecord,
    discover_filesystem_runs,
    migrate_landing,
    write_migration_report,
)
from phcol.pipeline.storage import (
    FilesystemRawStorage,
    object_key,
    parse_s3_uri,
    s3_uri,
)

RUN_ID = UUID("123e4567-e89b-12d3-a456-426614174000")
RUN_STARTED = datetime(2026, 9, 29, tzinfo=UTC)


class MemoryS3Storage:
    backend: Literal["s3"] = "s3"

    def __init__(self) -> None:
        self.bucket = "phcol-raw-dev"
        self.objects: dict[str, bytes] = {}
        self.put_names: list[str] = []

    def new_run_uri(self, source: str, dataset: str, run_id: UUID, started_at: datetime) -> str:
        raise NotImplementedError

    def create_run(self, run_uri: str) -> None:
        parse_s3_uri(run_uri)

    def put(self, run_uri: str, name: str, data: bytes) -> None:
        _, key = parse_s3_uri(run_uri)
        object_name = object_key(key, name) if name != "manifest.json" else f"{key}/{name}"
        if object_name in self.objects and self.objects[object_name] != data:
            raise ImmutableObjectCollision(f"immutable object collision for {name}")
        self.objects[object_name] = data
        self.put_names.append(name)

    def read(self, run_uri: str, name: str) -> bytes:
        _, key = parse_s3_uri(run_uri)
        object_name = f"{key}/{name}"
        try:
            return self.objects[object_name]
        except KeyError as error:
            raise FileNotFoundError(object_name) from error

    def object_uri(self, run_uri: str, name: str) -> str:
        _, key = parse_s3_uri(run_uri)
        return s3_uri(self.bucket, f"{key}/{name}")


def _create_source_landing(root: Path, *, manifest: bool = True) -> tuple[str, Path]:
    source = FilesystemRawStorage(root)
    uri = source.new_run_uri("psa", "cpi", RUN_ID, RUN_STARTED)
    landing = RunLanding.create(source, uri)
    landing.write("part-0001.json", "data", b"captured source bytes")
    if manifest:
        landing.write_manifest(
            run_id=RUN_ID,
            dataset="cpi",
            requested_start=None,
            requested_end=None,
            resolved_years=[],
            requests_made=0,
        )
    return uri, Path.from_uri(uri)


def test_migrate_landing_preserves_key_and_writes_manifest_last(tmp_path: Path) -> None:
    source_uri, _ = _create_source_landing(tmp_path)
    target = MemoryS3Storage()

    rows = migrate_landing(FilesystemRawStorage(tmp_path), tmp_path, target, source_uri)

    assert [row.status for row in rows] == ["migrated", "migrated"]
    assert target.put_names == ["part-0001.json", "manifest.json"]
    assert rows[0].destination_object_uri.startswith(
        "s3://phcol-raw-dev/source=psa/dataset=cpi/extract_date=2026-09-29/"
    )


def test_migration_rerun_accepts_existing_identical_objects(tmp_path: Path) -> None:
    source_uri, _ = _create_source_landing(tmp_path)
    target = MemoryS3Storage()

    first = migrate_landing(FilesystemRawStorage(tmp_path), tmp_path, target, source_uri)
    second = migrate_landing(FilesystemRawStorage(tmp_path), tmp_path, target, source_uri)

    assert all(row.status == "migrated" for row in [*first, *second])


def test_migrate_s3_source_preserves_run_key() -> None:
    source = MemoryS3Storage()
    source.bucket = "aistor-raw"
    source_uri = s3_uri(
        source.bucket,
        "source=doe/dataset=ncr/extract_date=2026-09-29/"
        "run=20260929T000000Z_123e4567-e89b-12d3-a456-426614174000",
    )
    landing = RunLanding.create(source, source_uri)
    landing.write("report.pdf", "data", b"fixture PDF bytes")
    landing.write_manifest(
        run_id=RUN_ID,
        dataset="ncr",
        requested_start=None,
        requested_end=None,
        resolved_years=[],
        requests_made=0,
    )
    target = MemoryS3Storage()

    records = migrate_landing(source, None, target, source_uri)

    assert all(record.status == "migrated" for record in records)
    assert "source=doe/dataset=ncr/extract_date=2026-09-29" in records[0].destination_object_uri


def test_migration_reports_incomplete_and_corrupt_sources_without_copying(tmp_path: Path) -> None:
    incomplete_uri, _ = _create_source_landing(tmp_path / "incomplete", manifest=False)
    corrupt_uri, corrupt_folder = _create_source_landing(tmp_path / "corrupt")
    (corrupt_folder / "part-0001.json").write_bytes(b"changed source bytes")
    target = MemoryS3Storage()

    incomplete = migrate_landing(
        FilesystemRawStorage(tmp_path / "incomplete"),
        tmp_path / "incomplete",
        target,
        incomplete_uri,
    )
    corrupt = migrate_landing(
        FilesystemRawStorage(tmp_path / "corrupt"), tmp_path / "corrupt", target, corrupt_uri
    )

    assert incomplete[0].status == "incomplete"
    assert corrupt[0].status == "invalid"
    assert target.objects == {}


def test_filesystem_inventory_includes_run_without_manifest(tmp_path: Path) -> None:
    _create_source_landing(tmp_path, manifest=False)

    assert len(discover_filesystem_runs(tmp_path)) == 1


def test_filesystem_inventory_fails_for_missing_source_root(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="source landing root does not exist"):
        discover_filesystem_runs(tmp_path / "missing")


def test_migration_report_records_source_and_destination_uris(tmp_path: Path) -> None:
    path = tmp_path / "report.csv"
    row = MigrationRecord(
        "file:///source/run", "file:///source/object", "s3://bucket/object", "migrated"
    )

    write_migration_report(path, [row])

    assert path.read_text(encoding="utf-8").splitlines() == [
        "source_run_uri,source_object_uri,destination_object_uri,status,detail",
        "file:///source/run,file:///source/object,s3://bucket/object,migrated,",
    ]


def test_migration_rejects_different_existing_destination_bytes(tmp_path: Path) -> None:
    source_uri, _ = _create_source_landing(tmp_path)
    target = MemoryS3Storage()
    source_key = Path.from_uri(source_uri).relative_to(tmp_path).as_posix()
    target_uri = s3_uri(target.bucket, source_key)
    target.put(target_uri, "part-0001.json", b"different")

    rows = migrate_landing(FilesystemRawStorage(tmp_path), tmp_path, target, source_uri)

    assert rows[0].status == "failed"
    assert "collision" in rows[0].detail.lower()
    assert "manifest.json" not in target.put_names


@pytest.mark.parametrize("source_uri", ["https://example.test/run", "s3://bad bucket/run"])
def test_migration_reports_unknown_source_uri(tmp_path: Path, source_uri: str) -> None:
    rows = migrate_landing(FilesystemRawStorage(tmp_path), tmp_path, MemoryS3Storage(), source_uri)

    assert len(rows) == 1
    assert rows[0].status == "unknown"
