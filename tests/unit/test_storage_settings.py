import pytest
from pydantic import AnyHttpUrl, SecretStr, ValidationError

from phcol.core.settings import Settings
from phcol.pipeline.storage import S3RawStorage


def test_object_storage_credentials_must_be_configured_as_a_pair() -> None:
    with pytest.raises(ValidationError, match="must be configured together"):
        Settings(
            database_url=SecretStr("postgresql://user:secret@localhost/db"),
            object_storage_access_key_id=SecretStr("access"),
        )


def test_s3_storage_uses_endpoint_path_style_and_configured_timeouts() -> None:
    settings = Settings(
        database_url=SecretStr("postgresql://user:secret@localhost/db"),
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


def test_s3_storage_requires_an_explicit_endpoint_to_prevent_implicit_aws_use() -> None:
    settings = Settings(database_url=SecretStr("postgresql://user:secret@localhost/db"))

    with pytest.raises(ValueError, match="PHCOL_OBJECT_STORAGE_ENDPOINT_URL"):
        S3RawStorage.from_settings(settings)


def test_s3_endpoint_requires_explicit_credentials_to_prevent_aws_chain_fallback() -> None:
    with pytest.raises(ValidationError, match="are required with"):
        Settings(
            database_url=SecretStr("postgresql://user:secret@localhost/db"),
            object_storage_endpoint_url=AnyHttpUrl("http://127.0.0.1:9000"),
        )


def test_s3_endpoint_rejects_embedded_credentials() -> None:
    with pytest.raises(ValidationError, match="must not include credentials"):
        Settings(
            database_url=SecretStr("postgresql://user:secret@localhost/db"),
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
