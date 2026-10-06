from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, Field, SecretStr, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_PREFIX = "PHCOL_"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, env_file=".env", extra="ignore")

    database_url: SecretStr  # contains the password; hidden from repr/logs
    landing_root: Path = Path("data/landing")
    raw_storage_backend: Literal["filesystem", "s3"] = "filesystem"
    object_storage_endpoint_url: AnyHttpUrl | None = None
    object_storage_bucket: str = "phcol-raw"
    object_storage_region: str = "us-east-1"
    object_storage_access_key_id: SecretStr | None = None
    object_storage_secret_access_key: SecretStr | None = None
    object_storage_connect_timeout_seconds: float = Field(default=5, gt=0)
    object_storage_read_timeout_seconds: float = Field(default=30, gt=0)
    object_storage_request_max_attempts: int = Field(default=3, ge=1)

    @model_validator(mode="after")
    def validate_object_storage_credentials(self) -> Self:
        has_access_key = self.object_storage_access_key_id is not None
        has_secret_key = self.object_storage_secret_access_key is not None
        if has_access_key != has_secret_key:
            raise ValueError(
                "PHCOL_OBJECT_STORAGE_ACCESS_KEY_ID and "
                "PHCOL_OBJECT_STORAGE_SECRET_ACCESS_KEY must be configured together"
            )
        if has_access_key and self.object_storage_endpoint_url is None:
            raise ValueError(
                "static S3 credentials are supported only with "
                "PHCOL_OBJECT_STORAGE_ENDPOINT_URL; use the AWS credential chain for AWS S3"
            )
        if self.object_storage_endpoint_url is not None and not has_access_key:
            raise ValueError(
                "PHCOL_OBJECT_STORAGE_ACCESS_KEY_ID and "
                "PHCOL_OBJECT_STORAGE_SECRET_ACCESS_KEY are required with "
                "PHCOL_OBJECT_STORAGE_ENDPOINT_URL"
            )
        if self.object_storage_endpoint_url is not None:
            endpoint = urlsplit(str(self.object_storage_endpoint_url))
            if (
                endpoint.username is not None
                or endpoint.password is not None
                or endpoint.query
                or endpoint.fragment
            ):
                raise ValueError(
                    "PHCOL_OBJECT_STORAGE_ENDPOINT_URL must not include credentials, "
                    "query, or fragment"
                )
        return self


class SettingsError(Exception):
    """Configuration is missing or invalid. Message names the environment variables."""


def load_settings() -> Settings:
    try:
        return Settings()  # type: ignore[call-arg]  # fields come from the environment
    except ValidationError as e:
        names = sorted(
            {ENV_PREFIX + str(err["loc"][0]).upper() for err in e.errors() if err["loc"]}
        )
        details = ", ".join(names) if names else "; ".join(err["msg"] for err in e.errors())
        raise SettingsError(f"missing or invalid setting(s): {details}") from None
