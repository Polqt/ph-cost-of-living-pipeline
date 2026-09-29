import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from urllib.parse import quote, unquote, urlsplit
from uuid import UUID

from phcol.core.errors import LandingError

_BUCKET_NAME = re.compile(r"(?=.{3,63}$)(?!\d+\.\d+\.\d+\.\d+$)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])$")
MANIFEST = "manifest.json"


class RawStorage(Protocol):
    """The run-object operations required by landing, validation, and replay."""

    def create_run(self, run_uri: str) -> None: ...

    def put(self, run_uri: str, name: str, data: bytes) -> None: ...

    def read(self, run_uri: str, name: str) -> bytes: ...

    def object_uri(self, run_uri: str, name: str) -> str: ...


class FilesystemRawStorage:
    """Filesystem implementation that reads existing file-URI landings."""

    def create_run(self, run_uri: str) -> None:
        folder = self._run_folder(run_uri)
        try:
            folder.parent.mkdir(parents=True, exist_ok=True)
            folder.mkdir()
        except OSError as e:
            raise LandingError(f"cannot create run folder {folder}: {e}") from e

    def put(self, run_uri: str, name: str, data: bytes) -> None:
        try:
            _validate_storage_name(name)
        except ValueError as e:
            raise LandingError(str(e)) from e
        path = self._run_folder(run_uri) / name
        try:
            with path.open("xb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        except OSError as e:
            raise LandingError(f"cannot write {name}: {e}") from e

    def read(self, run_uri: str, name: str) -> bytes:
        try:
            _validate_storage_name(name)
        except ValueError as e:
            raise LandingError(str(e)) from e
        return (self._run_folder(run_uri) / name).read_bytes()

    def object_uri(self, run_uri: str, name: str) -> str:
        try:
            _validate_storage_name(name)
        except ValueError as e:
            raise LandingError(str(e)) from e
        return (self._run_folder(run_uri) / name).resolve().as_uri()

    @staticmethod
    def _run_folder(run_uri: str) -> Path:
        try:
            parsed = urlsplit(run_uri)
            if parsed.scheme != "file" or parsed.netloc or parsed.query or parsed.fragment:
                raise ValueError("expected a local file URI without query or fragment")
            return Path.from_uri(run_uri)
        except (TypeError, ValueError) as e:
            raise LandingError(f"invalid filesystem run URI {run_uri!r}: {e}") from e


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


def _validate_storage_name(name: object) -> str:
    if name == MANIFEST:
        return MANIFEST
    return validate_object_name(name)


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
