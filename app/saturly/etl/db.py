"""Подключения для пакетных задач. Синхронный psycopg — так проще COPY и курсоры."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

from ..config import settings


def _plain(dsn: str) -> str:
    """SQLAlchemy-строку приводим к обычной libpq."""
    return dsn.replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")


@contextmanager
def app_db() -> Iterator[psycopg.Connection]:
    with psycopg.connect(_plain(settings.database_url), autocommit=False) as conn:
        yield conn


@contextmanager
def source_db(*, statement_timeout: str = "0") -> Iterator[psycopg.Connection]:
    """Источник результатов, только чтение.

    max_parallel_workers_per_gather=0 обязателен: /dev/shm у источника 64 МБ,
    параллельный план падает с 'No space left on device'.
    """
    dsn = os.environ.get("SOURCE_DATABASE_URL") or settings.source_database_url
    if not dsn:
        raise SystemExit("SOURCE_DATABASE_URL не задан")
    # autocommit=False обязателен: серверные курсоры (их используем для потоковой
    # выгрузки миллионов строк) объявляются только внутри транзакции.
    with psycopg.connect(_plain(dsn), autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute("SET max_parallel_workers_per_gather = 0")
            cur.execute(f"SET statement_timeout = '{statement_timeout}'")
            cur.execute("SET work_mem = '96MB'")
        yield conn
