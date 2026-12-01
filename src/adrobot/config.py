"""Settings from environment variables and `.env`; an environment variable wins over `.env`."""

from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Tails people paste together with the tracker address; the API and admin paths are added back.
_URL_TAILS = ("/admin_api/v1", "/admin")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", str_strip_whitespace=True
    )

    keitaro_url: str = ""
    keitaro_api_key: SecretStr = SecretStr("")
    keitaro_domain: str = ""
    keitaro_group: str = ""
    keitaro_source: str = ""
    database_url: str = "sqlite:///./adrobot.db"
    host: str = "127.0.0.1"
    port: int = 8000
    frontend_dist: Path = Path("./frontend/dist")

    @field_validator("keitaro_url")
    @classmethod
    def _cut_url_tail(cls, value: str) -> str:
        url = value.rstrip("/")
        for tail in _URL_TAILS:
            if url.lower().endswith(tail):
                url = url[: -len(tail)].rstrip("/")
        return url

    @field_validator("keitaro_api_key", mode="before")
    @classmethod
    def _strip_key(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @property
    def keitaro_configured(self) -> bool:
        return bool(self.keitaro_url and self.keitaro_api_key.get_secret_value())

    @property
    def keitaro_api_base(self) -> str:
        return f"{self.keitaro_url}/admin_api/v1"

    @property
    def keitaro_admin_url(self) -> str | None:
        return f"{self.keitaro_url}/admin" if self.keitaro_url else None
