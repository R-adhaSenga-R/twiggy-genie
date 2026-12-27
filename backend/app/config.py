"""Settings, read from environment variables or a local .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env", ".env"), extra="ignore")

    database_url: str = "postgresql+psycopg://localhost/twiggy_dev"
    dataset_dir: Path = ROOT / "twiggy_genie_v1"
    web_dir: Path = ROOT / "web" / "dist"
    cookie_secure: bool = False  # the cookie is also secure whenever the request came by https
    # The header in which the host's proxy puts the caller's address, for example X-Real-IP on
    # Railway. Leave it empty if there is no such proxy, because a caller could then fake it.
    client_ip_header: str = ""

    session_days: int = 14
    mcp_token_days: int = 30
    confirmation_minutes: int = 10
    high_value_limit: int = 2000

    # Genie. The keys are read from the environment and never logged.
    llm_provider: Literal["gemini", "anthropic"] = "gemini"
    gemini_api_key: str = Field(default="", repr=False)
    gemini_model: str = "gemini-3.1-flash-lite"
    anthropic_api_key: str = Field(default="", repr=False)
    anthropic_model: str = "claude-haiku-5-5"
    turn_seconds: float = 150  # longest time for one reply
    # Every message can make several paid model calls, so there is a limit for each day.
    daily_messages_per_user: int = 200
    daily_messages: int = 3000
    port: int = 8000
    mcp_url: str | None = None  # defaults to this server's own /mcp

    # Seconds after placing an order at which each status starts.
    sim_accepted_s: float = 15
    sim_preparing_s: float = 45
    sim_out_for_delivery_s: float = 100
    sim_delivered_s: float = 180

    @property
    def genie_mcp_url(self) -> str:
        return self.mcp_url or f"http://127.0.0.1:{self.port}/mcp"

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
