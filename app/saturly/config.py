"""Настройки приложения. Всё чувствительное — только через переменные окружения."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- Базы данных ---
    # Собственная база сайта: пользователи, привязки, агрегаты, кеш.
    database_url: str = "postgresql+asyncpg://saturly:saturly_dev@127.0.0.1:15432/saturly"
    # Источник результатов (только чтение). Задаётся окружением, в коде не хардкодится.
    source_database_url: str = ""

    # --- Приложение ---
    app_name: str = "saturly"
    base_url: str = "http://127.0.0.1:8000"
    secret_key: str = "dev-secret-change-me"
    debug: bool = False
    session_cookie: str = "saturly_session"
    session_max_age: int = 60 * 60 * 24 * 30

    # --- Кеш ---
    redis_url: str = ""
    cache_ttl_short: int = 300
    cache_ttl_long: int = 86400

    # --- Вход ---
    google_client_id: str = ""
    google_client_secret: str = ""
    strava_client_id: str = ""
    strava_client_secret: str = ""

    # --- Почта (magic link) ---
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = "hello@saturly.run"
    resend_api_key: str = ""

    # --- Приватность ---
    # claimed_only — глубокая статистика только по подтверждённому профилю (безопаснее для GDPR);
    # open — публичные профили доступны всем.
    public_profile_mode: str = "open"

    # --- Прочее ---
    profile_cache_hours: int = 24
    junior_series_id: int = 2

    @property
    def has_source_db(self) -> bool:
        return bool(self.source_database_url)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
