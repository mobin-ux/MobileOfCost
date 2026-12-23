"""Infrastructure settings, read from environment variables (prefix ``POM_``) or ``.env``.

Business rules (pricing, keywords, calculator) live in YAML files under ``config/``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_prefix="POM_", extra="ignore", env_file_encoding="utf-8"
    )

    env: str = "development"
    log_level: str = "INFO"
    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'priceofmobile.db').as_posix()}"
    config_dir: Path = BASE_DIR / "config"

    # ── Divar ──
    divar_api_base: str = "https://api.divar.ir"
    divar_web_base: str = "https://divar.ir"
    city_ids: str = "4"  # comma separated Divar city ids (4 = Isfahan, 1 = Tehran)
    max_pages_per_model: int = 8  # ~25 ads per page
    # extra text search over the whole phone category: finds ads filed under a wrong/missing model
    broad_queries: str = "آیفون"  # comma separated; empty = off
    max_pages_broad: int = 40
    max_detail_fetch_per_run: int = 3000
    requests_per_second: float = 1.5  # adaptive: slows down automatically on HTTP 429
    concurrency: int = 3
    request_timeout: float = 20.0
    max_retries: int = 6
    http_proxy: str | None = None
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    )

    # ── Scheduler ──
    scheduler_enabled: bool = True
    scrape_interval_minutes: int = 120
    run_on_startup: bool = True
    stale_run_minutes: int = 180
    # «update now» needs no token; this cooldown stops visitors from hammering Divar (→ 429 bans)
    manual_run_cooldown_minutes: int = 15

    # ── Data ──
    stats_window_hours: int = 8  # listings seen within this window count as "active"
    listing_retention_days: int = 45
    snapshot_retention_days: int = 365

    # ── Security / notifications ──
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    telegram_api_base: str = "https://api.telegram.org"

    @property
    def broad_query_list(self) -> list[str]:
        return [q.strip() for q in self.broad_queries.split(",") if q.strip()]

    @property
    def city_id_list(self) -> list[str]:
        return [c.strip() for c in self.city_ids.split(",") if c.strip()]

    @property
    def is_production(self) -> bool:
        return self.env.lower() in {"prod", "production"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
