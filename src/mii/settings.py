"""All configuration from environment variables (twelve-factor). See .env.example."""

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MII_", env_file=".env", extra="ignore")

    # Heroku Postgres sets DATABASE_URL (postgres://...); MII_DATABASE_URL wins when both exist.
    database_url: str = Field(
        default="postgresql://mii:mii@localhost:5432/mii",
        validation_alias=AliasChoices("MII_DATABASE_URL", "DATABASE_URL"),
    )
    # Azure Blob connection string; "UseDevelopmentStorage=true" = Azurite (docker compose);
    # "file://<folder>" = plain local folder (tests, or development without Azurite).
    storage_connection: str = "UseDevelopmentStorage=true"
    image_container: str = "images"
    inference_url: str = "http://localhost:8001"
    inference_secret: str = ""
    fernet_key: str = ""
    session_secret: str = ""
    sentry_dsn: str = ""
    session_idle_minutes: int = 15
    environment: str = "local"
    run_worker: bool = True  # the analysis worker runs inside the web process (Heroku: one dyno)

    @field_validator("database_url")
    @classmethod
    def _sqlalchemy_scheme(cls, v: str) -> str:
        # SQLAlchemy 2 only accepts postgresql://; Heroku still hands out postgres://
        return "postgresql://" + v[len("postgres://") :] if v.startswith("postgres://") else v
