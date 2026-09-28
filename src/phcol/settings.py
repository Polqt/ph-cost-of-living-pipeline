from pathlib import Path

from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_PREFIX = "PHCOL_"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, env_file=".env", extra="ignore")

    database_url: SecretStr  # contains the password; hidden from repr/logs
    landing_root: Path = Path("data/landing")


class SettingsError(Exception):
    """Configuration is missing or invalid. Message names the environment variables."""


def load_settings() -> Settings:
    try:
        return Settings()  # type: ignore[call-arg]  # fields come from the environment
    except ValidationError as e:
        names = ", ".join(ENV_PREFIX + str(err["loc"][0]).upper() for err in e.errors())
        raise SettingsError(f"missing or invalid setting(s): {names}") from None
