#!/usr/bin/env python
"""Командная строка saturly: миграции и пакетные задачи.

    python manage.py migrate
    python manage.py catalog          # справочник площадок
    python manage.py days             # дни проведения (тяжёлый проход по источнику)
    python manage.py stats            # сводные цифры площадок
    python manage.py halls [--limit N] [--only-missing]
    python manage.py content          # описания трасс
    python manage.py world            # мировая сводка
    python manage.py rankings [--limit N]
    python manage.py profiles --limit N   # прогрев профилей для рейтингов
    python manage.py all              # полный цикл
"""

from __future__ import annotations

import argparse
import sys
import time


def main() -> int:
    parser = argparse.ArgumentParser(prog="manage.py")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("migrate")
    p_catalog = sub.add_parser("catalog")
    p_catalog.add_argument("--path", default=None)
    sub.add_parser("days")
    sub.add_parser("stats")
    p_halls = sub.add_parser("halls")
    p_halls.add_argument("--limit", type=int, default=None)
    p_halls.add_argument("--top", type=int, default=100)
    p_halls.add_argument("--only-missing", action="store_true")
    sub.add_parser("content")
    sub.add_parser("world")
    p_rank = sub.add_parser("rankings")
    p_rank.add_argument("--limit", type=int, default=1000)
    p_profiles = sub.add_parser("profiles")
    p_profiles.add_argument("--limit", type=int, default=50000)
    p_profiles.add_argument("--min-runs", type=int, default=10)
    p_all = sub.add_parser("all")
    p_all.add_argument("--halls-limit", type=int, default=None)

    args = parser.parse_args()
    started = time.monotonic()

    from saturly.etl import events as etl_events
    from saturly.etl import rankings as etl_rankings
    from saturly.etl.schema import migrate

    if args.cmd == "migrate":
        migrate()
    elif args.cmd == "catalog":
        etl_events.load_catalog(args.path)
    elif args.cmd == "days":
        etl_events.load_event_days()
    elif args.cmd == "stats":
        etl_events.rebuild_event_stats()
    elif args.cmd == "halls":
        etl_events.load_event_halls(limit_events=args.limit, top=args.top, only_missing=args.only_missing)
    elif args.cmd == "content":
        etl_events.load_event_content()
    elif args.cmd == "world":
        etl_events.rebuild_world_snapshot()
    elif args.cmd == "rankings":
        etl_rankings.rebuild_all(limit=args.limit)
    elif args.cmd == "profiles":
        etl_rankings.warm_profiles(limit=args.limit, min_runs=args.min_runs)
    elif args.cmd == "all":
        migrate()
        etl_events.load_catalog()
        etl_events.load_event_days()
        etl_events.rebuild_event_stats()
        etl_events.load_event_content()
        etl_events.load_event_halls(limit_events=args.halls_limit)
        etl_events.rebuild_world_snapshot()
        etl_rankings.rebuild_all()

    print(f"готово за {time.monotonic() - started:.1f} с")
    return 0


if __name__ == "__main__":
    sys.exit(main())
