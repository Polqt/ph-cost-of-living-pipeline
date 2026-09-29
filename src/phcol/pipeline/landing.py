from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass
from typing import Any

from phcol.core.errors import LandingError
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

    @classmethod
    def create(cls, storage: RawStorage, run_uri: str) -> RunLanding:
        storage.create_run(run_uri)
        return cls(storage, run_uri)

    def write(self, name: str, kind: str, data: bytes, http: dict[str, Any] | None = None) -> None:
        try:
            validate_object_name(name)
        except ValueError as e:
            raise LandingError(str(e)) from e
        self.storage.put(self.run_uri, name, data)
        landed = LandedFile(name, kind, hashlib.sha256(data).hexdigest(), len(data), http)
        self.files.append(landed)
        log.info(
            "payload_landed", extra={"file": name, "sha256": landed.sha256, "bytes": len(data)}
        )

    def write_manifest(self, **fields: Any) -> None:
        manifest = {
            "manifest_version": MANIFEST_VERSION,
            **fields,
            "files": [asdict(f) for f in self.files],
        }
        self.storage.put(
            self.run_uri, MANIFEST, json.dumps(manifest, indent=2, default=str).encode()
        )


def read_landed(storage: RawStorage, run_uri: str) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Return (manifest, file bytes by name) after verifying every checksum."""
    try:
        manifest_bytes = storage.read(run_uri, MANIFEST)
    except FileNotFoundError as e:
        raise LandingError(f"incomplete landing (no {MANIFEST}): {run_uri}") from e
    except OSError as e:
        raise LandingError(f"cannot read landing manifest {run_uri}: {e}") from e
    try:
        manifest: dict[str, Any] = json.loads(manifest_bytes)
        required = {
            "run_id",
            "dataset",
            "requested_start",
            "requested_end",
            "resolved_years",
            "requests_made",
            "files",
        }
        if (
            not isinstance(manifest, dict)
            or manifest.get("manifest_version") != MANIFEST_VERSION
            or not required.issubset(manifest)
            or not isinstance(manifest["files"], list)
        ):
            raise LandingError(f"invalid manifest structure in {run_uri}")
        files: dict[str, bytes] = {}
        for entry in manifest["files"]:
            if not isinstance(entry, dict):
                raise LandingError("invalid manifest file entry")
            try:
                name = validate_object_name(entry.get("name"))
            except ValueError as e:
                raise LandingError(str(e)) from e
            data = storage.read(run_uri, name)
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise LandingError(f"checksum mismatch for {name} in {run_uri}")
            if len(data) != entry["size"]:
                raise LandingError(f"size mismatch for {name} in {run_uri}")
            files[name] = data
        return manifest, files
    except LandingError:
        raise
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as e:
        raise LandingError(f"invalid or incomplete landing {run_uri}: {e}") from e
