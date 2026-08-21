"""Каталог площадок в памяти процесса.

Площадок около трёх с половиной тысяч — это десятки килобайт. Держать их в
памяти дешевле, чем джойнить в каждом запросе: каталог нужен почти на каждой
странице (название, страна, координаты, серия).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from sqlalchemy import text

from ..db import session_scope

REFRESH_SECONDS = 600


@dataclass(slots=True)
class EventInfo:
    slug: str
    name: str
    short_name: str | None
    location: str | None
    country_code: int | None
    country_name: str | None
    iso2: str | None
    series: int
    lat: float | None
    lon: float | None
    status: str
    first_run_date: object | None
    last_run_date: object | None
    events_held: int
    total_finishes: int
    distinct_finishers: int
    avg_attendance: float | None
    max_attendance: int | None
    median_time_sec: int | None

    @property
    def is_junior(self) -> bool:
        return self.series == 2

    @property
    def distance_km(self) -> float:
        return 2.0 if self.is_junior else 5.0

    @property
    def is_active(self) -> bool:
        return self.status == "active"


class Catalog:
    def __init__(self) -> None:
        self._events: dict[str, EventInfo] = {}
        self._countries: dict[int, str] = {}
        self._by_iso2: dict[str, list[EventInfo]] = {}
        self._aliases: dict[str, str] = {}
        self._loaded_at: float = 0.0

    async def ensure(self, force: bool = False) -> None:
        if not force and self._events and (time.monotonic() - self._loaded_at) < REFRESH_SECONDS:
            return
        await self.reload()

    async def reload(self) -> None:
        async with session_scope() as db:
            rows = (
                await db.execute(
                    text(
                        """
                        SELECT e.slug, e.name, e.short_name, e.location, e.country_code,
                               c.name AS country_name, c.iso2, e.series, e.lat, e.lon, e.status,
                               e.first_run_date, e.last_run_date, e.events_held, e.total_finishes,
                               e.distinct_finishers, e.avg_attendance, e.max_attendance, e.median_time_sec
                        FROM events e
                        LEFT JOIN countries c ON c.code = e.country_code
                        """
                    )
                )
            ).mappings().all()
            alias_rows = (await db.execute(text("SELECT alias, slug FROM event_aliases"))).all()
        self._aliases = dict(alias_rows)
        events: dict[str, EventInfo] = {}
        by_iso2: dict[str, list[EventInfo]] = {}
        countries: dict[int, str] = {}
        for r in rows:
            info = EventInfo(
                slug=r["slug"],
                name=r["name"],
                short_name=r["short_name"],
                location=r["location"],
                country_code=r["country_code"],
                country_name=r["country_name"],
                iso2=r["iso2"],
                series=r["series"] or 1,
                lat=r["lat"],
                lon=r["lon"],
                status=r["status"],
                first_run_date=r["first_run_date"],
                last_run_date=r["last_run_date"],
                events_held=r["events_held"] or 0,
                total_finishes=r["total_finishes"] or 0,
                distinct_finishers=r["distinct_finishers"] or 0,
                avg_attendance=float(r["avg_attendance"]) if r["avg_attendance"] is not None else None,
                max_attendance=r["max_attendance"],
                median_time_sec=r["median_time_sec"],
            )
            events[info.slug] = info
            if info.country_code and r["country_name"]:
                countries[info.country_code] = r["country_name"]
            if info.iso2:
                by_iso2.setdefault(info.iso2, []).append(info)
        self._events = events
        self._countries = countries
        self._by_iso2 = by_iso2
        self._loaded_at = time.monotonic()

    # --- доступ ---

    def resolve(self, slug: str) -> str:
        """Идентификатор из результатов -> канонический идентификатор площадки.

        В истории финишей площадка названа по-своему («bushy-park»), в каталоге
        она «bushy». Без этого перевода теряются страна, координаты и ссылки.
        """
        return self._aliases.get(slug, slug)

    def get(self, slug: str) -> EventInfo | None:
        event = self._events.get(slug)
        if event is None:
            canonical = self._aliases.get(slug)
            if canonical:
                return self._events.get(canonical)
        return event

    def all(self) -> list[EventInfo]:
        return list(self._events.values())

    def active(self) -> list[EventInfo]:
        return [e for e in self._events.values() if e.is_active]

    def countries(self) -> dict[int, str]:
        return dict(self._countries)

    def by_country(self, iso2: str) -> list[EventInfo]:
        return list(self._by_iso2.get(iso2, []))

    def country_list(self) -> list[dict]:
        """Страны со счётчиками — для фильтров каталога."""
        out = []
        for iso2, evs in self._by_iso2.items():
            active = [e for e in evs if e.is_active]
            out.append(
                {
                    "iso2": iso2,
                    "name": next((e.country_name for e in evs if e.country_name), iso2.upper()),
                    "events": len(active),
                    "total": len(evs),
                }
            )
        return sorted(out, key=lambda x: (-x["events"], x["name"]))

    def alphabet_total(self) -> int:
        """Сколько букв реально доступно в каталоге — знаменатель для Alphabeteer."""
        alphabet = set("ABCDEFGHIJKLMNOPQRSTUVWYZ")  # X исключена: площадок на неё нет
        letters = {
            e.name.strip()[:1].upper()
            for e in self._events.values()
            if e.is_active and e.name
        } & alphabet
        return max(1, len(letters))

    def search(self, query: str, limit: int = 20) -> list[EventInfo]:
        q = query.strip().lower()
        if not q:
            return []
        exact: list[EventInfo] = []
        starts: list[EventInfo] = []
        contains: list[EventInfo] = []
        for e in self._events.values():
            name = e.name.lower()
            loc = (e.location or "").lower()
            if name == q:
                exact.append(e)
            elif name.startswith(q):
                starts.append(e)
            elif q in name or q in loc or q in e.slug:
                contains.append(e)
        ranked = exact + sorted(starts, key=lambda e: e.name) + sorted(contains, key=lambda e: e.name)
        return ranked[:limit]


catalog = Catalog()
