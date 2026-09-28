import hashlib
import json
import logging
import os
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from phcol.core.errors import LandingError

log = logging.getLogger(__name__)

MANIFEST = "manifest.json"
MANIFEST_VERSION = 1


@dataclass(frozen=True)
class LandedFile:
    name: str
    kind: str  # listing | metadata | request | data
    sha256: str
    size: int
    http: dict[str, Any] | None = None  # status, headers, fetched_at, elapsed_s for responses


def run_folder(root: Path, source: str, dataset: str, run_id: UUID, started_at: datetime) -> Path:
    return (
        root
        / f"source={source}"
        / f"dataset={dataset}"
        / f"extract_date={started_at:%Y-%m-%d}"
        / f"run={started_at:%Y%m%dT%H%M%SZ}_{run_id}"
    )


def _write_once(path: Path, data: bytes) -> None:
    # Exclusive create: an existing file is never overwritten (FileExistsError -> LandingError).
    # A crash mid-write leaves a partial file, which is harmless: the manifest is written last
    # and only lists files that were fully written and fsynced.
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


class RunLanding:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.files: list[LandedFile] = []

    @classmethod
    def create(cls, folder: Path) -> "RunLanding":
        try:
            folder.parent.mkdir(parents=True, exist_ok=True)
            folder.mkdir()  # exclusive: a run never writes into an existing folder
        except OSError as e:
            raise LandingError(f"cannot create run folder {folder}: {e}") from e
        return cls(folder)

    def write(self, name: str, kind: str, data: bytes, http: dict[str, Any] | None = None) -> None:
        try:
            _write_once(self.folder / name, data)
        except OSError as e:
            raise LandingError(f"cannot write {name}: {e}") from e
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
        try:
            _write_once(
                self.folder / MANIFEST, json.dumps(manifest, indent=2, default=str).encode()
            )
        except OSError as e:
            raise LandingError(f"cannot write manifest: {e}") from e


def read_landed(folder: Path) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Return (manifest, file bytes by name) after verifying every checksum."""
    manifest_path = folder / MANIFEST
    if not manifest_path.is_file():
        raise LandingError(f"incomplete landing (no {MANIFEST}): {folder}")
    try:
        manifest: dict[str, Any] = json.loads(manifest_path.read_bytes())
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
            raise LandingError(f"invalid manifest structure in {folder}")
        files: dict[str, bytes] = {}
        for entry in manifest["files"]:
            name = entry["name"]
            if Path(name).name != name:
                raise LandingError(f"invalid landed filename {name!r}")
            data = (folder / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise LandingError(f"checksum mismatch for {name} in {folder}")
            if len(data) != entry["size"]:
                raise LandingError(f"size mismatch for {name} in {folder}")
            files[name] = data
        return manifest, files
    except LandingError:
        raise
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as e:
        raise LandingError(f"invalid or incomplete landing {folder}: {e}") from e
