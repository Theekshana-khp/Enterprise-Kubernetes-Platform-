from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql://orbit_user:orbit_password@localhost:5432/orbit_db"
    secret_key: str = "replace_with_a_secure_secret"
    access_token_expire_minutes: int = 30
    frontend_url: str = "http://localhost:5173"
    github_app_id: str | None = None
    github_client_id: str | None = None
    github_client_secret: str | None = None
    github_private_key_path: str | None = None
    github_callback_url: str = "http://localhost:8000/api/github/callback"
    github_api_version: str = "2022-11-28"

    @field_validator("database_url")
    @classmethod
    def use_psycopg3(cls, value: str) -> str:
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+psycopg://", 1)
        return value

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
