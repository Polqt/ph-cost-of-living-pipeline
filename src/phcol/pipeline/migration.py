from __future__ import annotations

import csv
import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, Protocol
from urllib.parse import urlsplit

from phcol.core.errors import (
    LandingError,
    LandingIncomplete,
    LandingIntegrityError,
    StorageUnavailable,
)
from phcol.pipeline.landing import read_landed
from phcol.pipeline.storage import MANIFEST, RawStorage, parse_s3_uri, s3_uri

MigrationStatus = Literal["migrated", "incomplete", "invalid", "failed", "unknown", "skipped"]


class S3Destination(RawStorage, Protocol):
    bucket: str


@dataclass(frozen=True)
class MigrationRecord:
    source_run_uri: str
    source_object_uri: str
    destination_object_uri: str
    status: MigrationStatus
    detail: str = ""


def discover_filesystem_runs(root: Path) -> list[str]:
    """Find run directories, including partial runs without a completion manifest."""
    if not root.exists():
        raise FileNotFoundError(f"source landing root does not exist: {root}")
    if not root.is_dir():
        raise NotADirectoryError(f"source landing root is not a directory: {root}")
    return sorted(path.resolve().as_uri() for path in root.rglob("run=*") if path.is_dir())


def migrate_landing(
    source: RawStorage,
    source_root: Path | None,
    destination: S3Destination,
    source_run_uri: str,
) -> list[MigrationRecord]:
    """Copy one verified landing to its matching S3 key, publishing the manifest last."""
    try:
        key = _run_key(source_run_uri, source_root)
        destination_run_uri = s3_uri(destination.bucket, key)
    except (OSError, TypeError, ValueError, LandingError) as error:
        return [MigrationRecord(source_run_uri, "", "", "unknown", str(error))]

    source_manifest_uri = source_uri(source_run_uri, MANIFEST)
    destination_manifest_uri = destination.object_uri(destination_run_uri, MANIFEST)
    try:
        manifest, files = read_landed(source, source_run_uri)
        manifest_bytes = source.read(source_run_uri, MANIFEST)
    except (LandingIncomplete, FileNotFoundError) as error:
        return [
            MigrationRecord(
                source_run_uri,
                source_uri(source_run_uri, MANIFEST),
                destination_manifest_uri,
                "incomplete",
                str(error),
            )
        ]
    except StorageUnavailable as error:
        return [
            MigrationRecord(
                source_run_uri,
                source_manifest_uri,
                destination_manifest_uri,
                "failed",
                str(error),
            )
        ]
    except LandingError as error:
        return [
            MigrationRecord(
                source_run_uri,
                source_manifest_uri,
                destination_manifest_uri,
                "invalid",
                str(error),
            )
        ]

    try:
        destination.create_run(destination_run_uri)
    except LandingError as error:
        return [
            MigrationRecord(
                source_run_uri,
                source_manifest_uri,
                destination_manifest_uri,
                "failed",
                str(error),
            )
        ]

    records: list[MigrationRecord] = []
    entries = manifest["files"]
    for index, entry in enumerate(entries):
        name = entry["name"]
        source_object_uri = source.object_uri(source_run_uri, name)
        destination_object_uri = destination.object_uri(destination_run_uri, name)
        try:
            data = files[name]
            destination.put(destination_run_uri, name, data)
            copied = destination.read(destination_run_uri, name)
            if len(copied) != entry["size"] or _sha256(copied) != entry["sha256"]:
                raise LandingIntegrityError(f"destination verification failed for {name}")
        except (LandingError, FileNotFoundError) as error:
            records.append(
                MigrationRecord(
                    source_run_uri, source_object_uri, destination_object_uri, "failed", str(error)
                )
            )
            records.extend(
                MigrationRecord(
                    source_run_uri,
                    source.object_uri(source_run_uri, later["name"]),
                    destination.object_uri(destination_run_uri, later["name"]),
                    "skipped",
                    "an earlier object failed",
                )
                for later in entries[index + 1 :]
            )
            records.append(
                MigrationRecord(
                    source_run_uri,
                    source_uri(source_run_uri, MANIFEST),
                    destination.object_uri(destination_run_uri, MANIFEST),
                    "skipped",
                    "manifest is published only after all source objects verify",
                )
            )
            return records
        records.append(
            MigrationRecord(source_run_uri, source_object_uri, destination_object_uri, "migrated")
        )

    try:
        destination.put(destination_run_uri, MANIFEST, manifest_bytes)
        read_landed(destination, destination_run_uri)
    except (LandingError, FileNotFoundError) as error:
        records.append(
            MigrationRecord(
                source_run_uri,
                source_manifest_uri,
                destination_manifest_uri,
                "failed",
                str(error),
            )
        )
        return records
    records.append(
        MigrationRecord(source_run_uri, source_manifest_uri, destination_manifest_uri, "migrated")
    )
    return records


def write_migration_report(path: Path, records: list[MigrationRecord]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as report:
        writer = csv.DictWriter(report, fieldnames=MigrationRecord.__dataclass_fields__)
        writer.writeheader()
        writer.writerows(asdict(record) for record in records)


def _run_key(run_uri: str, source_root: Path | None) -> str:
    parsed = urlsplit(run_uri)
    if parsed.scheme == "s3":
        _, key = parse_s3_uri(run_uri)
    elif parsed.scheme == "file" and source_root is not None:
        source_path = Path.from_uri(run_uri).resolve()
        key = source_path.relative_to(source_root.resolve()).as_posix()
    else:
        raise ValueError("source URI must be a file URI under the source root or an S3 URI")
    parts = key.split("/")
    if (
        len(parts) != 4
        or not parts[0].startswith("source=")
        or not parts[1].startswith("dataset=")
        or not parts[2].startswith("extract_date=")
        or not parts[3].startswith("run=")
    ):
        raise ValueError(f"source run does not use the canonical landing layout: {key!r}")
    return key


def source_uri(run_uri: str, name: str) -> str:
    if urlsplit(run_uri).scheme == "s3":
        bucket, key = parse_s3_uri(run_uri)
        return s3_uri(bucket, f"{key}/{name}")
    if urlsplit(run_uri).scheme == "file":
        return (Path.from_uri(run_uri) / name).resolve().as_uri()
    return run_uri


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
