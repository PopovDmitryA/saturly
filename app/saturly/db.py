"""Подключения к базам: своя (чтение-запись) и источник результатов (только чтение)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from .config import settings

_engine: AsyncEngine | None = None
_source_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            settings.database_url,
            pool_size=10,
            max_overflow=10,
            pool_pre_ping=True,
            echo=False,
        )
    return _engine


def source_engine() -> AsyncEngine:
    """Источник результатов. Только SELECT.

    max_parallel_workers_per_gather=0 обязателен: у источника /dev/shm 64 МБ,
    параллельные планы падают с "No space left on device".
    """
    global _source_engine
    if _source_engine is None:
        if not settings.source_database_url:
            raise RuntimeError("SOURCE_DATABASE_URL не задан")
        _source_engine = create_async_engine(
            settings.source_database_url,
            pool_size=5,
            max_overflow=5,
            pool_pre_ping=True,
            echo=False,
            connect_args={
                "server_settings": {
                    "max_parallel_workers_per_gather": "0",
                    "statement_timeout": "30000",
                }
            },
        )
    return _source_engine


def sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(engine(), expire_on_commit=False)
    return _sessionmaker


async def get_session() -> AsyncIterator[AsyncSession]:
    async with sessionmaker()() as session:
        yield session


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    async with sessionmaker()() as session:
        yield session


@asynccontextmanager
async def source_scope():
    async with source_engine().connect() as conn:
        yield conn


async def dispose_engines() -> None:
    global _engine, _source_engine
    if _engine is not None:
        await _engine.dispose()
        _engine = None
    if _source_engine is not None:
        await _source_engine.dispose()
        _source_engine = None
