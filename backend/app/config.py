"""Settings, read from environment variables or a local .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env", ".env"), extra="ignore")

    database_url: str = "postgresql+psycopg://localhost/twiggy_dev"
    dataset_dir: Path = ROOT / "twiggy_genie_v1"
    cookie_secure: bool = False

    session_days: int = 14
    mcp_token_days: int = 30
    confirmation_minutes: int = 10
    high_value_limit: int = 2000

    # Seconds after placing an order at which each status starts.
    sim_accepted_s: float = 15
    sim_preparing_s: float = 45
    sim_out_for_delivery_s: float = 100
    sim_delivered_s: float = 180

    @property
    def sqlalchemy_url(self) -> str:
        """Neon and most hosts give a postgres:// URL; SQLAlchemy needs the driver name."""
        url = self.database_url
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
