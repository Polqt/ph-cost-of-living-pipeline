import hashlib
import json
import logging
import os
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit
from uuid import UUID

from phcol.core.errors import LandingError

log = logging.getLogger(__name__)

MANIFEST = "manifest.json"
MANIFEST_VERSION = 1
_BUCKET_NAME = re.compile(r"(?=.{3,63}$)(?!\d+\.\d+\.\d+\.\d+$)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])$")


@dataclass(frozen=True)
class LandedFile:
    name: str
    kind: str  # listing | metadata | request | data
    sha256: str
    size: int
    http: dict[str, Any] | None = None  # status, headers, fetched_at, elapsed_s for responses


def run_key(source: str, dataset: str, run_id: UUID, started_at: datetime) -> str:
    """Return the canonical POSIX key shared by filesystem and S3 landings."""
    _validate_key_component(source, "source")
    _validate_key_component(dataset, "dataset")
    if started_at.utcoffset() is None:
        raise ValueError("started_at must include a timezone")
    started_utc = started_at.astimezone(UTC)
    return "/".join(
        (
            f"source={source}",
            f"dataset={dataset}",
            f"extract_date={started_utc:%Y-%m-%d}",
            f"run={started_utc:%Y%m%dT%H%M%SZ}_{run_id}",
        )
    )


def run_folder(root: Path, source: str, dataset: str, run_id: UUID, started_at: datetime) -> Path:
    return root.joinpath(*run_key(source, dataset, run_id, started_at).split("/"))


def object_key(run_key: str, name: str) -> str:
    """Return a safe object key below a run prefix."""
    _validate_key(run_key)
    validate_object_name(name)
    return f"{run_key}/{name}"


def s3_uri(bucket: str, key: str) -> str:
    """Format a canonical S3 URI without interpreting object keys as local paths."""
    _validate_bucket_name(bucket)
    _validate_key(key)
    encoded_key = quote(key, safe="/=-._~")
    return f"s3://{bucket}/{encoded_key}"


def parse_s3_uri(uri: str) -> tuple[str, str]:
    """Parse a canonical S3 URI into its bucket and decoded object key."""
    try:
        parsed = urlsplit(uri)
        port = parsed.port
    except (TypeError, ValueError) as e:
        raise ValueError(f"invalid S3 URI {uri!r}") from e
    if parsed.scheme != "s3" or not parsed.path.startswith("/") or parsed.path == "/":
        raise ValueError(f"invalid S3 URI {uri!r}")
    if parsed.query or parsed.fragment or parsed.username or parsed.password or port:
        raise ValueError(f"invalid S3 URI {uri!r}")
    bucket = parsed.netloc
    _validate_bucket_name(bucket)
    try:
        key = unquote(parsed.path[1:], errors="strict")
    except UnicodeDecodeError as e:
        raise ValueError(f"invalid S3 URI encoding {uri!r}") from e
    _validate_key(key)
    if s3_uri(bucket, key) != uri:
        raise ValueError(f"non-canonical S3 URI {uri!r}")
    return bucket, key


def validate_object_name(name: object) -> str:
    """Validate one portable landing filename, never a path or URI."""
    if (
        not isinstance(name, str)
        or not name
        or name in {".", "..", MANIFEST}
        or "/" in name
        or "\\" in name
        or ":" in name
        or any(not 32 < ord(character) < 127 for character in name)
    ):
        raise ValueError(f"invalid landed filename {name!r}")
    return name


def _validate_key_component(value: str, label: str) -> None:
    if (
        not isinstance(value, str)
        or not value
        or value in {".", ".."}
        or "/" in value
        or "\\" in value
        or ":" in value
        or any(not 32 < ord(character) < 127 for character in value)
    ):
        raise ValueError(f"invalid {label} key component {value!r}")


def _validate_key(key: str) -> None:
    if not isinstance(key, str) or not key or key.startswith("/") or key.endswith("/"):
        raise ValueError(f"invalid object key {key!r}")
    if (
        any(part in {"", ".", ".."} for part in key.split("/"))
        or "\\" in key
        or ":" in key
        or any(not 32 < ord(character) < 127 for character in key)
    ):
        raise ValueError(f"invalid object key {key!r}")


def _validate_bucket_name(bucket: object) -> None:
    if (
        not isinstance(bucket, str)
        or not _BUCKET_NAME.fullmatch(bucket)
        or ".." in bucket
        or ".-" in bucket
        or "-." in bucket
    ):
        raise ValueError(f"invalid S3 bucket name {bucket!r}")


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
            validate_object_name(name)
        except ValueError as e:
            raise LandingError(str(e)) from e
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
            if not isinstance(entry, dict):
                raise LandingError("invalid manifest file entry")
            try:
                name = validate_object_name(entry.get("name"))
            except ValueError as e:
                raise LandingError(str(e)) from e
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
