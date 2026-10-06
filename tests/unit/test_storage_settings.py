import os
from pathlib import Path
from typing import Any

import boto3  # type: ignore[import-untyped]
import pytest
from pydantic import AnyHttpUrl, SecretStr, ValidationError

from phcol.core.settings import Settings
from phcol.pipeline.storage import (
    FilesystemRawStorage,
    S3RawStorage,
    s3_uri,
    storage_for_uri,
    storage_from_settings,
)


@pytest.fixture(autouse=True)
def _no_ambient_storage_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith(("PHCOL_OBJECT_STORAGE_", "PHCOL_RAW_STORAGE_")):
            monkeypatch.delenv(name)


def _settings(**values: object) -> Settings:
    kwargs: Any = {
        "database_url": SecretStr("postgresql://user:secret@localhost/db"),
        "_env_file": None,
        **values,
    }
    return Settings(**kwargs)


def test_object_storage_credentials_must_be_configured_as_a_pair() -> None:
    with pytest.raises(ValidationError, match="must be configured together"):
        _settings(object_storage_access_key_id=SecretStr("access"))


def test_static_s3_credentials_require_a_custom_endpoint() -> None:
    with pytest.raises(ValidationError, match=r"only with.*ENDPOINT_URL"):
        _settings(
            object_storage_access_key_id=SecretStr("access"),
            object_storage_secret_access_key=SecretStr("secret"),
        )


def test_s3_storage_uses_endpoint_path_style_and_configured_timeouts() -> None:
    settings = _settings(
        object_storage_endpoint_url=AnyHttpUrl("http://127.0.0.1:9000"),
        object_storage_bucket="phcol-raw",
        object_storage_access_key_id=SecretStr("local-access"),
        object_storage_secret_access_key=SecretStr("local-secret"),
        object_storage_connect_timeout_seconds=2,
        object_storage_read_timeout_seconds=7,
        object_storage_request_max_attempts=4,
    )

    storage = S3RawStorage.from_settings(settings)

    assert storage.bucket == "phcol-raw"
    assert storage.client.meta.endpoint_url == "http://127.0.0.1:9000/"
    assert storage.client.meta.config.s3["addressing_style"] == "path"
    assert storage.client.meta.config.connect_timeout == 2
    assert storage.client.meta.config.read_timeout == 7
    assert storage.client.meta.config.retries["total_max_attempts"] == 4


def test_storage_factory_uses_the_configured_backend(tmp_path: Path) -> None:
    filesystem_settings = _settings(
        landing_root=tmp_path,
    )
    s3_settings = _settings(
        raw_storage_backend="s3",
        object_storage_endpoint_url=AnyHttpUrl("http://127.0.0.1:9000"),
        object_storage_access_key_id=SecretStr("local-access"),
        object_storage_secret_access_key=SecretStr("local-secret"),
    )

    filesystem = storage_from_settings(filesystem_settings)
    s3 = storage_from_settings(s3_settings)

    assert isinstance(filesystem, FilesystemRawStorage)
    assert filesystem.root == tmp_path
    assert isinstance(s3, S3RawStorage)


def test_replay_backend_comes_from_landing_uri_scheme(tmp_path: Path) -> None:
    settings = _settings(
        raw_storage_backend="filesystem",
        landing_root=tmp_path,
        object_storage_endpoint_url=AnyHttpUrl("http://127.0.0.1:9000"),
        object_storage_access_key_id=SecretStr("local-access"),
        object_storage_secret_access_key=SecretStr("local-secret"),
    )

    filesystem = storage_for_uri((tmp_path / "run").as_uri(), settings)
    s3 = storage_for_uri(s3_uri("phcol-raw", "source=psa/dataset=cpi/run=run-1"), settings)

    assert isinstance(filesystem, FilesystemRawStorage)
    assert isinstance(s3, S3RawStorage)


def test_s3_storage_uses_aws_default_credential_chain_without_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(raw_storage_backend="s3", object_storage_region="ap-southeast-1")
    client = boto3.client(
        "s3", region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test"
    )
    call: dict[str, object] = {}

    def create_client(service_name: str, **kwargs: object) -> object:
        call["service_name"] = service_name
        call.update(kwargs)
        return client

    monkeypatch.setattr(boto3, "client", create_client)

    storage = S3RawStorage.from_settings(settings)

    assert storage.bucket == "phcol-raw"
    assert call["service_name"] == "s3"
    assert call["region_name"] == "ap-southeast-1"
    assert "endpoint_url" not in call
    assert "aws_access_key_id" not in call
    assert "aws_secret_access_key" not in call


def test_s3_endpoint_requires_explicit_credentials_to_prevent_aws_chain_fallback() -> None:
    with pytest.raises(ValidationError, match="are required with"):
        _settings(object_storage_endpoint_url=AnyHttpUrl("http://127.0.0.1:9000"))


def test_s3_endpoint_rejects_embedded_credentials() -> None:
    with pytest.raises(ValidationError, match="must not include credentials"):
        _settings(
            object_storage_endpoint_url=AnyHttpUrl("http://access:secret@127.0.0.1:9000"),
            object_storage_access_key_id=SecretStr("local-access"),
            object_storage_secret_access_key=SecretStr("local-secret"),
        )

    with pytest.raises(ValueError, match="must not include credentials"):
        S3RawStorage.from_config(
            bucket="phcol-raw",
            endpoint_url="http://access:secret@127.0.0.1:9000",
            access_key_id="local-access",
            secret_access_key="local-secret",
        )
