"""Миграции: пронумерованные .sql, применяются по одному разу.

Простые SQL-файлы вместо Alembic — вся схема аналитическая, с ручными
индексами; читать её как SQL честнее, чем как сгенерированный питон.
"""

from __future__ import annotations

from pathlib import Path

from .db import app_db

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "migrations"


def migrate() -> None:
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not files:
        raise SystemExit(f"нет миграций в {MIGRATIONS_DIR}")
    with app_db() as conn:
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    name text PRIMARY KEY,
                    applied_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
            cur.execute("SELECT name FROM schema_migrations")
            applied = {r[0] for r in cur.fetchall()}
        conn.commit()

        for path in files:
            if path.name in applied:
                continue
            sql = path.read_text(encoding="utf-8")
            with conn.cursor() as cur:
                cur.execute(sql)
                cur.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
            conn.commit()
            print(f"применена {path.name}")
    print("миграции готовы")
