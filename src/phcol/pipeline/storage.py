from __future__ import annotations

import base64
import hashlib
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol
from urllib.parse import quote, unquote, urlsplit
from uuid import UUID

import boto3  # type: ignore[import-untyped]
from botocore.client import BaseClient  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

from phcol.core.errors import (
    ImmutableObjectCollision,
    LandingError,
    LandingIntegrityError,
    StorageUnavailable,
)
from phcol.core.settings import Settings

_BUCKET_NAME = re.compile(r"(?=.{3,63}$)(?!\d+\.\d+\.\d+\.\d+$)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])$")
MANIFEST = "manifest.json"
# S3 PutObject is limited to 5 GB; larger payloads need a separately designed multipart flow.
MAX_SINGLE_PUT_BYTES = 5_000_000_000


class RawStorage(Protocol):
    """The run-object operations required by landing, validation, and replay."""

    @property
    def backend(self) -> Literal["filesystem", "s3"]: ...

    def new_run_uri(self, source: str, dataset: str, run_id: UUID, started_at: datetime) -> str: ...

    def create_run(self, run_uri: str) -> None: ...

    def put(self, run_uri: str, name: str, data: bytes) -> None: ...

    def read(self, run_uri: str, name: str) -> bytes: ...

    def object_uri(self, run_uri: str, name: str) -> str: ...


class FilesystemRawStorage:
    """Filesystem implementation that reads existing file-URI landings."""

    backend: Literal["filesystem"] = "filesystem"

    def __init__(self, root: Path | None = None) -> None:
        self.root = root if root is not None else Path("data/landing")

    def new_run_uri(self, source: str, dataset: str, run_id: UUID, started_at: datetime) -> str:
        return run_folder(self.root, source, dataset, run_id, started_at).resolve().as_uri()

    def create_run(self, run_uri: str) -> None:
        folder = self._run_folder(run_uri)
        try:
            folder.parent.mkdir(parents=True, exist_ok=True)
            folder.mkdir()
        except FileExistsError as e:
            raise ImmutableObjectCollision(f"filesystem run folder already exists: {folder}") from e
        except OSError as e:
            raise StorageUnavailable(f"cannot create run folder {folder}: {e}") from e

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
        except FileExistsError as e:
            raise ImmutableObjectCollision(
                f"immutable filesystem object collision for {name}"
            ) from e
        except OSError as e:
            raise StorageUnavailable(f"cannot write {name}: {e}") from e

    def read(self, run_uri: str, name: str) -> bytes:
        try:
            _validate_storage_name(name)
        except ValueError as e:
            raise LandingError(str(e)) from e
        try:
            return (self._run_folder(run_uri) / name).read_bytes()
        except FileNotFoundError:
            raise
        except OSError as e:
            raise StorageUnavailable(f"cannot read {name}: {e}") from e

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


class S3RawStorage:
    """S3-compatible storage using create-only single-request object writes."""

    backend: Literal["s3"] = "s3"

    def __init__(self, client: BaseClient, bucket: str) -> None:
        _validate_bucket_name(bucket)
        self.client = client
        self.bucket = bucket

    @classmethod
    def from_config(
        cls,
        *,
        bucket: str,
        endpoint_url: str,
        region: str = "us-east-1",
        access_key_id: str,
        secret_access_key: str,
        connect_timeout: float = 5,
        read_timeout: float = 30,
        request_max_attempts: int = 3,
    ) -> S3RawStorage:
        endpoint_parts = urlsplit(endpoint_url)
        if (
            endpoint_parts.scheme not in {"http", "https"}
            or not endpoint_parts.netloc
            or endpoint_parts.username is not None
            or endpoint_parts.password is not None
            or endpoint_parts.query
            or endpoint_parts.fragment
        ):
            raise ValueError("S3 endpoint URL must not include credentials, query, or fragment")
        return cls(
            _create_s3_client(
                endpoint_url=endpoint_url,
                region=region,
                access_key_id=access_key_id,
                secret_access_key=secret_access_key,
                connect_timeout=connect_timeout,
                read_timeout=read_timeout,
                request_max_attempts=request_max_attempts,
            ),
            bucket,
        )

    @classmethod
    def from_aws_config(
        cls,
        *,
        bucket: str,
        region: str,
        connect_timeout: float = 5,
        read_timeout: float = 30,
        request_max_attempts: int = 3,
    ) -> S3RawStorage:
        """Use botocore's default credential chain for AWS IAM or local AWS profiles."""
        return cls(
            _create_s3_client(
                region=region,
                connect_timeout=connect_timeout,
                read_timeout=read_timeout,
                request_max_attempts=request_max_attempts,
            ),
            bucket,
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> S3RawStorage:
        if settings.object_storage_endpoint_url is None:
            if (
                settings.object_storage_access_key_id is not None
                or settings.object_storage_secret_access_key is not None
            ):
                raise ValueError("static S3 credentials require PHCOL_OBJECT_STORAGE_ENDPOINT_URL")
            return cls.from_aws_config(
                bucket=settings.object_storage_bucket,
                region=settings.object_storage_region,
                connect_timeout=settings.object_storage_connect_timeout_seconds,
                read_timeout=settings.object_storage_read_timeout_seconds,
                request_max_attempts=settings.object_storage_request_max_attempts,
            )
        if (
            settings.object_storage_access_key_id is None
            or settings.object_storage_secret_access_key is None
        ):
            raise ValueError("S3-compatible endpoint credentials must be configured explicitly")
        return cls.from_config(
            bucket=settings.object_storage_bucket,
            endpoint_url=str(settings.object_storage_endpoint_url),
            region=settings.object_storage_region,
            access_key_id=settings.object_storage_access_key_id.get_secret_value(),
            secret_access_key=settings.object_storage_secret_access_key.get_secret_value(),
            connect_timeout=settings.object_storage_connect_timeout_seconds,
            read_timeout=settings.object_storage_read_timeout_seconds,
            request_max_attempts=settings.object_storage_request_max_attempts,
        )

    def create_run(self, run_uri: str) -> None:
        self._run_key(run_uri)

    def new_run_uri(self, source: str, dataset: str, run_id: UUID, started_at: datetime) -> str:
        return s3_uri(self.bucket, run_key(source, dataset, run_id, started_at))

    def put(self, run_uri: str, name: str, data: bytes) -> None:
        if len(data) > MAX_SINGLE_PUT_BYTES:
            raise LandingError(
                f"object {name} exceeds the single-PutObject limit of {MAX_SINGLE_PUT_BYTES} bytes"
            )
        key = self._object_key(run_uri, name)
        checksum = base64.b64encode(hashlib.sha256(data).digest()).decode("ascii")
        for attempt in range(2):
            try:
                self.client.put_object(
                    Bucket=self.bucket,
                    Key=key,
                    Body=data,
                    IfNoneMatch="*",
                    ChecksumSHA256=checksum,
                )
                return
            except ClientError as e:
                status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
                code = e.response.get("Error", {}).get("Code")
                if status == 412 or code in {"PreconditionFailed", "412"}:
                    self._accept_matching_existing(run_uri, name, data)
                    return
                if (status == 409 or code == "ConditionalRequestConflict") and attempt == 0:
                    continue
                if _is_integrity_error(code):
                    raise LandingIntegrityError(f"S3 rejected checksum for {name}") from e
                if _is_storage_unavailable(status, code):
                    if self._reconcile_ambiguous_put(run_uri, name, data, attempt, e):
                        return
                    continue
                error = (
                    StorageUnavailable if _is_storage_unavailable(status, code) else LandingError
                )
                raise error(f"S3 cannot write {name}: {code or status}") from e
            except BotoCoreError as e:
                if self._reconcile_ambiguous_put(run_uri, name, data, attempt, e):
                    return

    def _reconcile_ambiguous_put(
        self, run_uri: str, name: str, data: bytes, attempt: int, put_error: Exception
    ) -> bool:
        try:
            existing = self.read(run_uri, name)
        except FileNotFoundError:
            if attempt == 0:
                return False
        except LandingIntegrityError:
            raise
        except LandingError:
            # A failed read may be inconclusive (AWS can return 403 for a
            # missing key when the role has no s3:ListBucket permission).
            # Retry the create-only write once; a committed object then
            # produces a conditional conflict and is verified below.
            if attempt == 0:
                return False
        else:
            self._require_same_bytes(name, existing, data)
            return True
        raise StorageUnavailable(
            f"S3 write outcome is unknown for {name}: {put_error}"
        ) from put_error

    def read(self, run_uri: str, name: str) -> bytes:
        key = self._object_key(run_uri, name)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
            body = response["Body"]
            try:
                return bytes(body.read())
            finally:
                body.close()
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code")
            status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if code in {"NoSuchKey", "NotFound", "404"}:
                raise FileNotFoundError(
                    f"S3 object not found: {self.object_uri(run_uri, name)}"
                ) from e
            if _is_integrity_error(code):
                raise LandingIntegrityError(f"S3 checksum verification failed for {name}") from e
            error = StorageUnavailable if _is_storage_unavailable(status, code) else LandingError
            raise error(f"S3 cannot read {name}: {code or status}") from e
        except (BotoCoreError, OSError) as e:
            raise StorageUnavailable(f"S3 cannot read {name}: {e}") from e
        except KeyError as e:
            raise LandingIntegrityError(
                f"invalid S3 response missing a required field for {name}"
            ) from e

    def object_uri(self, run_uri: str, name: str) -> str:
        return s3_uri(self.bucket, self._object_key(run_uri, name))

    def list_run_uris(self) -> list[str]:
        """List run prefixes with objects; requires s3:ListBucket on the source bucket."""
        runs: set[str] = set()
        try:
            paginator = self.client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket):
                for item in page.get("Contents", []):
                    key = item.get("Key")
                    if isinstance(key, str):
                        parts = key.split("/")
                        run_index = next(
                            (i for i, part in enumerate(parts) if part.startswith("run=")), None
                        )
                        if run_index is not None:
                            runs.add(s3_uri(self.bucket, "/".join(parts[: run_index + 1])))
        except (BotoCoreError, ClientError) as e:
            raise StorageUnavailable(f"cannot list runs in S3 bucket {self.bucket}: {e}") from e
        return sorted(runs)

    def _run_key(self, run_uri: str) -> str:
        try:
            bucket, key = parse_s3_uri(run_uri)
        except ValueError as e:
            raise LandingError(str(e)) from e
        if bucket != self.bucket:
            raise LandingError(f"S3 run URI bucket {bucket!r} does not match configured bucket")
        return key

    def _object_key(self, run_uri: str, name: str) -> str:
        if name == MANIFEST:
            return f"{self._run_key(run_uri)}/{MANIFEST}"
        try:
            return object_key(self._run_key(run_uri), name)
        except ValueError as e:
            raise LandingError(str(e)) from e

    def _accept_matching_existing(self, run_uri: str, name: str, data: bytes) -> None:
        try:
            existing = self.read(run_uri, name)
        except FileNotFoundError as e:
            raise LandingError(f"S3 conditional write failed but {name} is missing") from e
        self._require_same_bytes(name, existing, data)

    @staticmethod
    def _require_same_bytes(name: str, existing: bytes, expected: bytes) -> None:
        if existing != expected:
            raise ImmutableObjectCollision(f"immutable S3 object collision for {name}")


def _create_s3_client(
    *,
    region: str,
    connect_timeout: float,
    read_timeout: float,
    request_max_attempts: int,
    endpoint_url: str | None = None,
    access_key_id: str | None = None,
    secret_access_key: str | None = None,
) -> BaseClient:
    options: dict[str, object] = {
        "region_name": region,
        "config": Config(
            signature_version="s3v4",
            connect_timeout=connect_timeout,
            read_timeout=read_timeout,
            retries={"total_max_attempts": request_max_attempts, "mode": "standard"},
            **({"s3": {"addressing_style": "path"}} if endpoint_url is not None else {}),
        ),
    }
    if endpoint_url is not None:
        options["endpoint_url"] = endpoint_url
    if access_key_id is not None and secret_access_key is not None:
        options["aws_access_key_id"] = access_key_id
        options["aws_secret_access_key"] = secret_access_key
    return boto3.client("s3", **options)


def _is_storage_unavailable(status: object, code: object) -> bool:
    return (isinstance(status, int) and (status in {408, 409, 429} or status >= 500)) or code in {
        "ConditionalRequestConflict",
        "RequestTimeout",
        "RequestTimeoutException",
        "SlowDown",
        "Throttling",
        "ThrottlingException",
    }


def _is_integrity_error(code: object) -> bool:
    return code in {"BadDigest", "XAmzContentSHA256Mismatch", "XAmzContentChecksumMismatch"}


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


def storage_from_settings(settings: Settings) -> RawStorage:
    if settings.raw_storage_backend == "s3":
        return S3RawStorage.from_settings(settings)
    return FilesystemRawStorage(settings.landing_root)


def storage_for_uri(run_uri: str, settings: Settings) -> RawStorage:
    scheme = urlsplit(run_uri).scheme
    if scheme == "file":
        return FilesystemRawStorage(settings.landing_root)
    if scheme == "s3":
        return S3RawStorage.from_settings(settings)
    raise LandingError(f"unsupported landing URI scheme {scheme!r}")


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
