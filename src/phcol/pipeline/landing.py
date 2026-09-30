from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import asdict, dataclass
from typing import Any
from uuid import UUID

from phcol.core.errors import (
    InvalidManifest,
    LandingError,
    LandingIncomplete,
    LandingIntegrityError,
)
from phcol.pipeline.storage import MANIFEST, RawStorage, validate_object_name

log = logging.getLogger(__name__)

MANIFEST_VERSION = 1


@dataclass(frozen=True)
class LandedFile:
    name: str
    kind: str  # listing | metadata | request | data
    sha256: str
    size: int
    http: dict[str, Any] | None = None  # status, headers, fetched_at, elapsed_s for responses


class RunLanding:
    def __init__(self, storage: RawStorage, run_uri: str) -> None:
        self.storage = storage
        self.run_uri = run_uri
        self.files: list[LandedFile] = []
        self.storage_elapsed_s = 0.0
        self.object_count = 0
        self.bytes_written = 0

    @classmethod
    def create(cls, storage: RawStorage, run_uri: str) -> RunLanding:
        started = time.perf_counter()
        storage.create_run(run_uri)
        landing = cls(storage, run_uri)
        landing.storage_elapsed_s += time.perf_counter() - started
        return landing

    def write(self, name: str, kind: str, data: bytes, http: dict[str, Any] | None = None) -> None:
        try:
            validate_object_name(name)
        except ValueError as e:
            raise LandingError(str(e)) from e
        started = time.perf_counter()
        try:
            self.storage.put(self.run_uri, name, data)
            self.object_count += 1
            self.bytes_written += len(data)
            try:
                stored = self.storage.read(self.run_uri, name)
            except FileNotFoundError as e:
                raise LandingIncomplete(f"object missing after write: {name}") from e
        finally:
            self.storage_elapsed_s += time.perf_counter() - started
        sha256 = hashlib.sha256(data).hexdigest()
        if len(stored) != len(data) or hashlib.sha256(stored).hexdigest() != sha256:
            raise LandingIntegrityError(f"read-back verification failed for {name}")
        landed = LandedFile(name, kind, sha256, len(data), http)
        self.files.append(landed)
        log.info(
            "payload_landed", extra={"file": name, "sha256": landed.sha256, "bytes": len(data)}
        )

    def write_manifest(self, **fields: Any) -> None:
        manifest = {
            **fields,
            "manifest_version": MANIFEST_VERSION,
            "files": [asdict(f) for f in self.files],
        }
        manifest_bytes = json.dumps(manifest, indent=2, default=str).encode()
        started = time.perf_counter()
        try:
            self.storage.put(self.run_uri, MANIFEST, manifest_bytes)
            self.object_count += 1
            self.bytes_written += len(manifest_bytes)
            read_landed(self.storage, self.run_uri)
        finally:
            self.storage_elapsed_s += time.perf_counter() - started


def read_landed(storage: RawStorage, run_uri: str) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Return (manifest, file bytes by name) after verifying every checksum."""
    try:
        manifest_bytes = storage.read(run_uri, MANIFEST)
    except FileNotFoundError as e:
        raise LandingIncomplete(f"incomplete landing (no {MANIFEST}): {run_uri}") from e
    except OSError as e:
        raise LandingError(f"cannot read landing manifest {run_uri}: {e}") from e
    try:
        manifest = json.loads(manifest_bytes)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise InvalidManifest(f"invalid manifest JSON in {run_uri}") from e
    required = {
        "run_id",
        "dataset",
        "requested_start",
        "requested_end",
        "resolved_years",
        "requests_made",
        "files",
    }
    if not isinstance(manifest, dict):
        raise InvalidManifest(f"invalid manifest structure in {run_uri}")
    version = manifest.get("manifest_version")
    if (
        not isinstance(version, int)
        or isinstance(version, bool)
        or version != MANIFEST_VERSION
        or not required.issubset(manifest)
        or not isinstance(manifest["files"], list)
    ):
        raise InvalidManifest(f"invalid manifest structure in {run_uri}")
    try:
        UUID(manifest["run_id"])
    except (TypeError, ValueError) as e:
        raise InvalidManifest(f"invalid run_id in manifest {run_uri}") from e
    if (
        not isinstance(manifest["dataset"], str)
        or not manifest["dataset"]
        or (
            manifest["requested_start"] is not None
            and not isinstance(manifest["requested_start"], str)
        )
        or (
            manifest["requested_end"] is not None and not isinstance(manifest["requested_end"], str)
        )
        or not isinstance(manifest["resolved_years"], list)
        or any(
            not isinstance(year, int) or isinstance(year, bool)
            for year in manifest["resolved_years"]
        )
        or not isinstance(manifest["requests_made"], int)
        or isinstance(manifest["requests_made"], bool)
        or manifest["requests_made"] < 0
    ):
        raise InvalidManifest(f"invalid run metadata in manifest {run_uri}")
    files: dict[str, bytes] = {}
    seen_names: set[str] = set()
    for entry in manifest["files"]:
        if not isinstance(entry, dict) or not {"name", "kind", "sha256", "size", "http"}.issubset(
            entry
        ):
            raise InvalidManifest("invalid manifest file entry")
        try:
            name = validate_object_name(entry["name"])
        except ValueError as e:
            raise InvalidManifest(str(e)) from e
        if (
            name in seen_names
            or not isinstance(entry["kind"], str)
            or not entry["kind"]
            or (entry["http"] is not None and not isinstance(entry["http"], dict))
        ):
            raise InvalidManifest(f"invalid or duplicate manifest file entry for {name}")
        seen_names.add(name)
        sha256 = entry.get("sha256")
        size = entry.get("size")
        if (
            not isinstance(sha256, str)
            or len(sha256) != 64
            or any(character not in "0123456789abcdef" for character in sha256)
            or not isinstance(size, int)
            or isinstance(size, bool)
            or size < 0
        ):
            raise InvalidManifest(f"invalid checksum or size for {name}")
        try:
            data = storage.read(run_uri, name)
        except FileNotFoundError as e:
            raise LandingIncomplete(f"manifest-listed object missing: {name}") from e
        if hashlib.sha256(data).hexdigest() != sha256:
            raise LandingIntegrityError(f"checksum mismatch for {name} in {run_uri}")
        if len(data) != size:
            raise LandingIntegrityError(f"size mismatch for {name} in {run_uri}")
        files[name] = data
    return manifest, files
