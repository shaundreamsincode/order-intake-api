from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Local runs start from backend/, so look in the repo root as well.
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    database_url: str = "sqlite:///./orders.db"
    anthropic_api_key: str | None = None
    extraction_model: str = "claude-sonnet-5-5"
    max_upload_mb: int = 10
    max_upload_pages: int = 50
    session_hours: int = 24
    # Browsers only send a Secure cookie over HTTPS. Set SESSION_COOKIE_SECURE=false
    # to use the review page over plain http://localhost.
    session_cookie_secure: bool = True

    @property
    def sqlalchemy_url(self) -> str:
        """Point Postgres URLs at psycopg 3.

        Hosts such as Render hand out `postgres://` or `postgresql://`. SQLAlchemy
        rejects the first and maps the second to psycopg2, which is not installed.
        """
        url = self.database_url
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
