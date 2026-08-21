"""Данные страницы площадки и каталога площадок."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import text

from ..db import session_scope, source_scope
from .catalog import EventInfo, catalog


@dataclass(slots=True)
class HallEntry:
    rank: int
    athlete_id: int
    athlete_name: str | None
    value: float | int
    secondary: float | int | None
    when: date | None


@dataclass(slots=True)
class EventPage:
    info: EventInfo
    content: dict[str, dict]
    top_times: dict[str, list[HallEntry]]
    top_age_grade: dict[str, list[HallEntry]]
    top_attendance: list[HallEntry]
    recent: list[dict]
    attendance_series: list[dict]
    yearly: list[dict]
    neighbours: list[dict]
    record_male: HallEntry | None
    record_female: HallEntry | None


async def load_event(slug: str, *, hall_size: int = 20) -> EventPage | None:
    await catalog.ensure()
    info = catalog.get(slug)
    if info is None:
        return None

    async with session_scope() as db:
        content_rows = (
            await db.execute(
                text(
                    "SELECT section_key, heading, body, position FROM event_content "
                    "WHERE slug = :s ORDER BY position"
                ),
                {"s": slug},
            )
        ).mappings().all()

        times = (
            await db.execute(
                text(
                    """
                    SELECT gender, rank, athlete_id, athlete_name, finish_time_sec, age_grade, run_date
                    FROM event_top_times WHERE slug = :s AND rank <= :n ORDER BY gender, rank
                    """
                ),
                {"s": slug, "n": hall_size},
            )
        ).mappings().all()

        grades = (
            await db.execute(
                text(
                    """
                    SELECT gender, rank, athlete_id, athlete_name, age_grade, finish_time_sec, run_date
                    FROM event_top_age_grade WHERE slug = :s AND rank <= :n ORDER BY gender, rank
                    """
                ),
                {"s": slug, "n": hall_size},
            )
        ).mappings().all()

        attendance = (
            await db.execute(
                text(
                    "SELECT rank, athlete_id, athlete_name, runs FROM event_top_attendance "
                    "WHERE slug = :s AND rank <= :n ORDER BY rank"
                ),
                {"s": slug, "n": hall_size},
            )
        ).mappings().all()

        recent = (
            await db.execute(
                text(
                    """
                    SELECT run_date, run_number, finishers, fastest_sec
                    FROM event_days WHERE slug = :s ORDER BY run_date DESC LIMIT 12
                    """
                ),
                {"s": slug},
            )
        ).mappings().all()

        series = (
            await db.execute(
                text(
                    """
                    SELECT run_date, finishers FROM event_days
                    WHERE slug = :s ORDER BY run_date DESC LIMIT 104
                    """
                ),
                {"s": slug},
            )
        ).mappings().all()

        yearly = (
            await db.execute(
                text(
                    """
                    SELECT extract(year FROM run_date)::int AS year,
                           count(*) AS events, sum(finishers) AS finishers,
                           round(avg(finishers), 1) AS avg_attendance
                    FROM event_days WHERE slug = :s
                    GROUP BY 1 ORDER BY 1
                    """
                ),
                {"s": slug},
            )
        ).mappings().all()

    def entries(rows, value_key: str, second_key: str) -> dict[str, list[HallEntry]]:
        out: dict[str, list[HallEntry]] = {"A": [], "M": [], "W": []}
        for r in rows:
            out.setdefault(r["gender"], []).append(
                HallEntry(
                    rank=r["rank"],
                    athlete_id=r["athlete_id"],
                    athlete_name=r["athlete_name"],
                    value=r[value_key],
                    secondary=r[second_key],
                    when=r["run_date"],
                )
            )
        return out

    top_times = entries(times, "finish_time_sec", "age_grade")
    top_grades = entries(grades, "age_grade", "finish_time_sec")

    return EventPage(
        info=info,
        content={r["section_key"]: dict(r) for r in content_rows},
        top_times=top_times,
        top_age_grade=top_grades,
        top_attendance=[
            HallEntry(r["rank"], r["athlete_id"], r["athlete_name"], r["runs"], None, None) for r in attendance
        ],
        recent=[dict(r) for r in recent],
        attendance_series=[dict(r) for r in reversed(series)],
        yearly=[dict(r) for r in yearly],
        neighbours=nearest_events(info, limit=6),
        record_male=top_times["M"][0] if top_times.get("M") else None,
        record_female=top_times["W"][0] if top_times.get("W") else None,
    )


def nearest_events(info: EventInfo, limit: int = 6) -> list[dict]:
    """Соседние площадки — для планирования поездки."""
    from ..domain.common import haversine_km

    if info.lat is None or info.lon is None:
        return []
    out = []
    for e in catalog.active():
        if e.slug == info.slug or e.lat is None or e.lon is None:
            continue
        km = haversine_km(info.lat, info.lon, e.lat, e.lon)
        out.append({"slug": e.slug, "name": e.name, "km": round(km, 1), "series": e.series, "iso2": e.iso2})
    out.sort(key=lambda x: x["km"])
    return out[:limit]


async def last_saturday_results(slug: str, limit: int = 50) -> list[dict]:
    """Результаты последнего состоявшегося старта площадки.

    Единственное место, где страница площадки идёт в источник напрямую:
    это индексный доступ по площадке и дате, десятки строк.
    """
    async with session_scope() as db:
        row = (
            await db.execute(
                text("SELECT run_date FROM event_days WHERE slug = :s ORDER BY run_date DESC LIMIT 1"),
                {"s": slug},
            )
        ).first()
        if row is None:
            return []
        last_date = row[0]
        aliases = [
            r[0]
            for r in (
                await db.execute(text("SELECT alias FROM event_aliases WHERE slug = :s"), {"s": slug})
            ).all()
        ] or [slug]

    async with source_scope() as conn:
        rows = (
            await conn.execute(
                text(
                    """
                    SELECT r.athlete_id, r.position, r.finish_time_sec, r.age_grade, a.name, a.age_category
                    FROM runs r
                    LEFT JOIN athletes a ON a.athlete_id = r.athlete_id
                    WHERE r.event_slug = ANY(:aliases) AND r.run_date = :d
                    ORDER BY r.position NULLS LAST
                    LIMIT :lim
                    """
                ),
                {"aliases": aliases, "d": last_date, "lim": limit},
            )
        ).mappings().all()
    return [dict(r) | {"run_date": last_date} for r in rows]


async def catalog_page(
    *,
    query: str | None = None,
    country: str | None = None,
    series: int | None = None,
    status: str | None = "active",
    sort: str = "name",
    page: int = 1,
    per_page: int = 60,
) -> dict:
    """Каталог площадок с фильтрами. Работает по каталогу в памяти — база не нужна."""
    await catalog.ensure()
    items = catalog.all()

    if status and status != "all":
        items = [e for e in items if e.status == status]
    if country:
        items = [e for e in items if e.iso2 == country]
    if series:
        items = [e for e in items if e.series == series]
    if query:
        q = query.strip().lower()
        items = [
            e
            for e in items
            if q in e.name.lower() or (e.location and q in e.location.lower()) or q in e.slug
        ]

    keys = {
        "name": lambda e: e.name.lower(),
        "finishers": lambda e: -(e.total_finishes or 0),
        "attendance": lambda e: -(e.avg_attendance or 0),
        "events": lambda e: -(e.events_held or 0),
        "newest": lambda e: (e.first_run_date is None, -(e.first_run_date.toordinal() if e.first_run_date else 0)),
        "oldest": lambda e: (e.first_run_date is None, e.first_run_date.toordinal() if e.first_run_date else 0),
        "fastest": lambda e: (e.median_time_sec is None, e.median_time_sec or 0),
    }
    items = sorted(items, key=keys.get(sort, keys["name"]))

    total = len(items)
    start = (page - 1) * per_page
    return {
        "items": items[start : start + per_page],
        "total": total,
        "page": page,
        "pages": max(1, (total + per_page - 1) // per_page),
        "countries": catalog.country_list(),
    }


async def world_snapshot() -> dict:
    async with session_scope() as db:
        row = (
            await db.execute(text("SELECT payload, built_at FROM world_snapshots WHERE key = 'home'"))
        ).first()
    if row is None:
        return {}
    payload = dict(row[0])
    payload["built_at"] = row[1]
    return payload


async def recent_world_days(limit: int = 8) -> list[dict]:
    """Крупнейшие старты последней ПОЛНОЙ субботы — той же, что в сводке.

    max(run_date) здесь не годится: самые свежие даты собраны частично, и
    «крупнейшим стартом мира» оказалась бы случайная площадка на 55 человек.
    """
    snapshot = await world_snapshot()
    if not snapshot.get("last_date"):
        return []
    last = date.fromisoformat(snapshot["last_date"])
    async with session_scope() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT d.slug, e.name, c.iso2, c.name AS country, d.finishers, d.fastest_sec, d.run_number
                    FROM event_days d
                    JOIN events e ON e.slug = d.slug
                    LEFT JOIN countries c ON c.code = e.country_code
                    WHERE d.run_date = :d
                    ORDER BY d.finishers DESC
                    LIMIT :lim
                    """
                ),
                {"d": last, "lim": limit},
            )
        ).mappings().all()
    return [dict(r) for r in rows]


async def milestones_this_week() -> dict:
    """Площадки, отметившие круглый номер старта в последнюю полную субботу."""
    snapshot = await world_snapshot()
    last = snapshot.get("last_date")
    if not last:
        return {}
    last = date.fromisoformat(last)  # в сводке дата лежит строкой (JSON)
    async with session_scope() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT d.slug, e.name, d.run_number, d.finishers
                    FROM event_days d JOIN events e ON e.slug = d.slug
                    WHERE d.run_date = :d AND d.run_number IS NOT NULL
                      AND mod(d.run_number, 50) = 0
                    ORDER BY d.run_number DESC LIMIT 10
                    """
                ),
                {"d": last},
            )
        ).mappings().all()
    return {"date": last, "items": [dict(r) for r in rows]}


async def coverage() -> dict:
    """Честная страница покрытия: сколько у нас данных."""
    async with session_scope() as db:
        row = (
            await db.execute(
                text(
                    """
                    SELECT (SELECT count(*) FROM events) AS events,
                           (SELECT count(*) FROM events WHERE status = 'active') AS active,
                           (SELECT count(*) FROM event_days) AS event_days,
                           (SELECT sum(finishers) FROM event_days) AS finishes,
                           (SELECT min(run_date) FROM event_days) AS first_day,
                           (SELECT max(run_date) FROM event_days) AS last_day,
                           (SELECT count(DISTINCT country_code) FROM events) AS countries,
                           (SELECT count(*) FROM event_content) AS content_sections,
                           (SELECT count(*) FROM athlete_profiles) AS profiles
                    """
                )
            )
        ).mappings().first()
    return dict(row or {})


def week_of(day: date) -> tuple[date, date]:
    start = day - timedelta(days=day.weekday())
    return start, start + timedelta(days=6)
