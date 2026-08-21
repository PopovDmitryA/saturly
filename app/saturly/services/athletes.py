"""Профиль бегуна: загрузка истории из источника и вся личная статистика.

Осознанное решение: профиль считается ПО ЗАПРОСУ, а не пересчитывается заранее
для всех. История одного человека — это индексный доступ по athlete_id и
несколько сотен строк; считать её на лету дешевле, чем держать 5,5 млн
предрассчитанных профилей в актуальном состоянии. Результат кладётся в кеш.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import text

from ..db import session_scope, source_scope
from ..domain.challenges import (
    JUNIOR_CLUBS,
    LOCATION_CLUBS,
    RUN_CLUBS,
    VOLUNTEER_CLUBS,
    AthleteContext,
    Challenge,
    EventRef,
    clubs_progress,
    compute_all,
)
from ..domain.common import Run, gender_from_age_category, haversine_km, parse_age_grade
from .catalog import catalog

# Личный рекорд считаем сами: в источнике флаг рекорда практически не заполнен
# (3,5 тысячи строк из 114 миллионов), опираться на него нельзя.


@dataclass(slots=True)
class RunView:
    """Строка истории с уже вычисленным контекстом."""

    run: Run
    index: int                  # порядковый номер финиша
    is_pb: bool                 # личный рекорд на момент забега
    is_course_pb: bool          # рекорд на этой локации
    visit_number: int           # какой это визит на локацию
    delta_prev_sec: int | None  # к прошлому визиту сюда
    note: str | None = None


@dataclass(slots=True)
class EventSummary:
    slug: str
    name: str
    country: str | None
    iso2: str | None
    runs: int
    best_sec: int
    best_date: date
    first_date: date
    last_date: date
    lat: float | None = None
    lon: float | None = None


@dataclass(slots=True)
class Milestone:
    kind: str
    when: date
    title: str
    detail: str | None = None
    slug: str | None = None
    weight: int = 0


@dataclass(slots=True)
class AthleteProfile:
    athlete_id: int
    name: str | None
    age_category: str | None
    gender: str | None
    exists: bool = True

    runs: list[Run] = field(default_factory=list)
    history: list[RunView] = field(default_factory=list)
    events: list[EventSummary] = field(default_factory=list)
    volunteer_roles: dict[str, int] = field(default_factory=dict)
    volunteer_credits: int = 0

    total_runs: int = 0
    junior_runs: int = 0
    total_events: int = 0
    total_countries: int = 0
    first_run_date: date | None = None
    last_run_date: date | None = None
    pb_sec: int | None = None
    pb_slug: str | None = None
    pb_date: date | None = None
    best_age_grade: float | None = None
    avg_age_grade: float | None = None
    total_time_sec: int = 0
    total_distance_km: float = 0.0
    wins: int = 0
    podiums: int = 0
    home_slug: str | None = None
    home_runs: int = 0
    season_bests: dict[int, dict] = field(default_factory=dict)
    per_year: dict[int, int] = field(default_factory=dict)
    challenges: dict[str, Challenge] = field(default_factory=dict)
    milestones: list[Milestone] = field(default_factory=list)
    clubs: dict = field(default_factory=dict)

    @property
    def display_name(self) -> str:
        return self.name or f"Athlete {self.athlete_id}"

    @property
    def home_event(self):
        return catalog.get(self.home_slug) if self.home_slug else None


_SQL_ATHLETE = text(
    """
    SELECT athlete_id, name, age_category, total_runs, status
    FROM athletes
    WHERE athlete_id = :aid
    """
)

_SQL_RUNS = text(
    """
    SELECT event_slug, event_name, run_date, run_number, position, finish_time_sec, age_grade
    FROM runs
    WHERE athlete_id = :aid
    ORDER BY run_date, run_number NULLS LAST
    """
)

_SQL_VOLUNTEER = text(
    """
    SELECT role, occasions
    FROM volunteer_detail
    WHERE athlete_id = :aid
    ORDER BY occasions DESC
    """
)

_SQL_VOLUNTEER_TOTAL = text("SELECT total_credits FROM volunteer_summary WHERE athlete_id = :aid")


async def load_profile(athlete_id: int, *, with_challenges: bool = True) -> AthleteProfile:
    """Собрать профиль целиком."""
    await catalog.ensure()

    async with source_scope() as conn:
        arow = (await conn.execute(_SQL_ATHLETE, {"aid": athlete_id})).mappings().first()
        if arow is None:
            return AthleteProfile(athlete_id=athlete_id, name=None, age_category=None, gender=None, exists=False)
        rrows = (await conn.execute(_SQL_RUNS, {"aid": athlete_id})).mappings().all()
        vrows = (await conn.execute(_SQL_VOLUNTEER, {"aid": athlete_id})).mappings().all()
        vtotal = (await conn.execute(_SQL_VOLUNTEER_TOTAL, {"aid": athlete_id})).scalar()

    age_category = (arow["age_category"] or "").strip() or None
    profile = AthleteProfile(
        athlete_id=athlete_id,
        name=(arow["name"] or "").strip() or None,
        age_category=age_category,
        gender=gender_from_age_category(age_category),
    )

    runs: list[Run] = []
    for r in rrows:
        # Приводим к каноническому идентификатору сразу: дальше по всему коду
        # площадка должна называться одинаково — и в ссылках, и в достижениях.
        slug = catalog.resolve(r["event_slug"])
        info = catalog.get(slug)
        runs.append(
            Run(
                slug=slug,
                event_name=(info.name if info else r["event_name"]) or r["event_slug"],
                run_date=r["run_date"],
                run_number=r["run_number"],
                position=r["position"],
                finish_time_sec=r["finish_time_sec"],
                age_grade=parse_age_grade(r["age_grade"]),
                series=info.series if info else 1,
                country_code=info.country_code if info else None,
                iso2=info.iso2 if info else None,
            )
        )
    profile.runs = runs

    # Волонтёрство: общий счётчик берём готовым. Складывать роли нельзя —
    # одна смена засчитывается сразу нескольким ролям, сумма завышает втрое.
    profile.volunteer_roles = {r["role"]: r["occasions"] for r in vrows}
    profile.volunteer_credits = int(vtotal or 0)

    if not runs:
        profile.clubs = _clubs(profile)
        return profile

    _fill_basics(profile)
    _fill_history(profile)
    _fill_events(profile)
    profile.clubs = _clubs(profile)
    profile.milestones = _milestones(profile)

    if with_challenges:
        ctx = AthleteContext(
            athlete_id=athlete_id,
            runs=runs,
            volunteer_roles=profile.volunteer_roles,
            volunteer_credits=profile.volunteer_credits,
            events={
                e.slug: EventRef(
                    slug=e.slug,
                    name=e.name,
                    country_code=e.country_code,
                    iso2=e.iso2,
                    series=e.series,
                    lat=e.lat,
                    lon=e.lon,
                )
                for e in catalog.all()
            },
            alphabet_total=catalog.alphabet_total(),
        )
        profile.challenges = compute_all(ctx)

    return profile


def _fill_basics(p: AthleteProfile) -> None:
    runs = p.runs
    p.total_runs = len(runs)
    p.junior_runs = sum(1 for r in runs if r.is_junior)
    p.first_run_date = runs[0].run_date
    p.last_run_date = runs[-1].run_date
    p.total_time_sec = sum(r.finish_time_sec for r in runs)
    p.total_distance_km = sum(r.distance_km for r in runs)
    p.wins = sum(1 for r in runs if r.position == 1)
    p.podiums = sum(1 for r in runs if r.position is not None and r.position <= 3)

    slugs = Counter(r.slug for r in runs)
    p.total_events = len(slugs)
    if slugs:
        # Домашняя локация: больше всего финишей, при ничьей — где начал раньше.
        first_date: dict[str, date] = {}
        for r in runs:
            first_date.setdefault(r.slug, r.run_date)
        p.home_slug = min(slugs, key=lambda s: (-slugs[s], first_date.get(s, date.max)))
        p.home_runs = slugs[p.home_slug]

    p.total_countries = len({r.iso2 for r in runs if r.iso2})

    # Личный рекорд — только по взрослой дистанции: 2 км юниоров несопоставимы.
    adult = [r for r in runs if not r.is_junior]
    if adult:
        best = min(adult, key=lambda r: r.finish_time_sec)
        p.pb_sec, p.pb_slug, p.pb_date = best.finish_time_sec, best.slug, best.run_date

    grades = [r.age_grade for r in runs if r.age_grade]
    if grades:
        p.best_age_grade = max(grades)
        p.avg_age_grade = round(sum(grades) / len(grades), 2)

    per_year: dict[int, int] = defaultdict(int)
    season: dict[int, dict] = {}
    for r in runs:
        y = r.run_date.year
        per_year[y] += 1
        if r.is_junior:
            continue
        cur = season.get(y)
        if cur is None or r.finish_time_sec < cur["time"]:
            season[y] = {"time": r.finish_time_sec, "date": r.run_date, "slug": r.slug, "name": r.event_name, "age_grade": r.age_grade}
    p.per_year = dict(sorted(per_year.items()))
    p.season_bests = dict(sorted(season.items()))


def _fill_history(p: AthleteProfile) -> None:
    """История с флагами рекордов. Первый результат — базовая точка, а не рекорд."""
    best_overall: int | None = None
    best_at_event: dict[str, int] = {}
    visits: dict[str, int] = defaultdict(int)
    last_time_at_event: dict[str, int] = {}
    history: list[RunView] = []

    for i, r in enumerate(p.runs, start=1):
        visits[r.slug] += 1
        visit_no = visits[r.slug]

        is_pb = False
        if not r.is_junior:
            if best_overall is None:
                best_overall = r.finish_time_sec
            elif r.finish_time_sec < best_overall:
                best_overall = r.finish_time_sec
                is_pb = True

        prev_best = best_at_event.get(r.slug)
        is_course_pb = False
        if prev_best is None:
            best_at_event[r.slug] = r.finish_time_sec
        elif r.finish_time_sec < prev_best:
            best_at_event[r.slug] = r.finish_time_sec
            is_course_pb = True

        delta = None
        prev_time = last_time_at_event.get(r.slug)
        if prev_time is not None:
            delta = r.finish_time_sec - prev_time
        last_time_at_event[r.slug] = r.finish_time_sec

        history.append(
            RunView(
                run=r,
                index=i,
                is_pb=is_pb,
                is_course_pb=is_course_pb,
                visit_number=visit_no,
                delta_prev_sec=delta,
            )
        )
    p.history = history


def _fill_events(p: AthleteProfile) -> None:
    grouped: dict[str, list[Run]] = defaultdict(list)
    for r in p.runs:
        grouped[r.slug].append(r)
    out: list[EventSummary] = []
    for slug, rs in grouped.items():
        info = catalog.get(slug)
        best = min(rs, key=lambda r: r.finish_time_sec)
        out.append(
            EventSummary(
                slug=slug,
                name=(info.name if info else rs[0].event_name),
                country=info.country_name if info else None,
                iso2=info.iso2 if info else None,
                runs=len(rs),
                best_sec=best.finish_time_sec,
                best_date=best.run_date,
                first_date=min(r.run_date for r in rs),
                last_date=max(r.run_date for r in rs),
                lat=info.lat if info else None,
                lon=info.lon if info else None,
            )
        )
    p.events = sorted(out, key=lambda e: (-e.runs, e.name))


def _clubs(p: AthleteProfile) -> dict:
    adult_runs = p.total_runs - p.junior_runs
    return {
        "runs": clubs_progress(adult_runs, RUN_CLUBS),
        "junior": clubs_progress(p.junior_runs, JUNIOR_CLUBS) if p.junior_runs else None,
        "volunteer": clubs_progress(p.volunteer_credits, VOLUNTEER_CLUBS),
        "home": clubs_progress(p.home_runs, LOCATION_CLUBS) if p.home_runs else None,
    }


def _milestones(p: AthleteProfile) -> list[Milestone]:
    """Вехи истории: от новых к старым.

    Иерархия подавления гео-вех на один забег: новая страна важнее новой
    локации, но юбилейный номер пробивает подавление — иначе «сотая пробежка»,
    совпавшая с новой страной, потерялась бы.
    """
    out: list[Milestone] = []
    seen_events: set[str] = set()
    seen_countries: set[str] = set()
    best: int | None = None
    club_idx = 0
    adult_count = 0
    event_counts: dict[str, int] = defaultdict(int)

    for i, view in enumerate(p.history, start=1):
        r = view.run
        geo_kind: str | None = None
        detail: str | None = None

        if r.iso2 and r.iso2 not in seen_countries:
            seen_countries.add(r.iso2)
            info = catalog.get(r.slug)
            geo_kind = "new_country"
            detail = info.country_name if info else r.iso2.upper()
        if r.slug not in seen_events:
            seen_events.add(r.slug)
            if geo_kind is None:
                geo_kind = "new_location"
                detail = r.event_name

        if i == 1:
            out.append(Milestone("first_run", r.run_date, "First ever finish", r.event_name, r.slug, weight=100))
        elif geo_kind:
            weight = 80 if geo_kind == "new_country" else 30
            title = "New country" if geo_kind == "new_country" else "New location"
            out.append(Milestone(geo_kind, r.run_date, title, detail, r.slug, weight=weight))

        if not r.is_junior:
            adult_count += 1
            while club_idx < len(RUN_CLUBS) and adult_count >= RUN_CLUBS[club_idx]:
                out.append(
                    Milestone(
                        "run_club",
                        r.run_date,
                        f"{RUN_CLUBS[club_idx]} finishes",
                        r.event_name,
                        r.slug,
                        weight=90,
                    )
                )
                club_idx += 1
            if best is not None and r.finish_time_sec < best:
                out.append(
                    Milestone(
                        "pb",
                        r.run_date,
                        "Personal best",
                        f"−{best - r.finish_time_sec}s at {r.event_name}",
                        r.slug,
                        weight=70,
                    )
                )
            if best is None or r.finish_time_sec < best:
                best = r.finish_time_sec

        event_counts[r.slug] += 1
        n = event_counts[r.slug]
        if n in LOCATION_CLUBS:
            out.append(
                Milestone("location_club", r.run_date, f"{n} finishes at one event", r.event_name, r.slug, weight=60)
            )

        if r.position == 1:
            out.append(Milestone("win", r.run_date, "First across the line", r.event_name, r.slug, weight=75))

    # Стабильная сортировка: сперва по значимости, затем по дате по убыванию.
    out.sort(key=lambda m: -m.weight)
    out.sort(key=lambda m: m.when, reverse=True)
    return out


def on_this_day(p: AthleteProfile, today: date | None = None, window: int = 3) -> list[RunView]:
    """«В этот день»: окно ±3 дня, потому что точные совпадения дат в субботнем
    сообществе почти не встречаются. Герой — самая давняя пробежка."""
    today = today or date.today()
    hits: list[RunView] = []
    for view in p.history:
        d = view.run.run_date
        if d.year >= today.year:
            continue
        try:
            anniversary = d.replace(year=today.year)
        except ValueError:  # 29 февраля
            anniversary = d.replace(year=today.year, day=28)
        if abs((anniversary - today).days) <= window:
            hits.append(view)
    hits.sort(key=lambda v: v.run.run_date)
    return hits


def heatmap(p: AthleteProfile) -> dict:
    """Календарь суббот: год × неделя."""
    by_date = {v.run.run_date: v for v in p.history}
    if not by_date:
        return {"years": [], "cells": {}}
    years = sorted({d.year for d in by_date})
    cells: dict[int, list[dict]] = {}
    for y in years:
        row = []
        d = date(y, 1, 1)
        # первая суббота года
        d += timedelta(days=(5 - d.weekday()) % 7)
        while d.year == y:
            v = by_date.get(d)
            row.append(
                {
                    "date": d.isoformat(),
                    "state": "run" if v else "empty",
                    "slug": v.run.slug if v else None,
                    "time": v.run.finish_time_sec if v else None,
                }
            )
            d += timedelta(days=7)
        cells[y] = row
    return {"years": years, "cells": cells}


def time_histogram(p: AthleteProfile, bin_seconds: int | None = None) -> dict:
    """Гистограмма финишных времён с адаптивной шириной корзины."""
    times = [r.finish_time_sec for r in p.runs if not r.is_junior]
    if not times:
        return {"bins": [], "bin_seconds": 60}
    spread = max(times) - min(times)
    if bin_seconds is None:
        bin_seconds = 10 if spread <= 300 else 30 if spread <= 900 else 60 if spread <= 2400 else 120
    counter: Counter[int] = Counter(t // bin_seconds for t in times)
    lo, hi = min(counter), max(counter)
    best = min(times)
    return {
        "bin_seconds": bin_seconds,
        "best": best,
        "median": sorted(times)[len(times) // 2],
        "average": int(sum(times) / len(times)),
        "bins": [
            {
                "start": b * bin_seconds,
                "count": counter.get(b, 0),
                "is_best": b == best // bin_seconds,
            }
            for b in range(lo, hi + 1)
        ],
    }


def nearest_not_done(p: AthleteProfile, limit: int = 5) -> list[dict]:
    """NENDY — ближайшая площадка, где ещё не бегал.

    Точка отсчёта — домашняя локация. Указатель «куда дальше» для туриста;
    сервис, который это делал (Tourist Tool), давно мёртв.
    """
    home = p.home_event
    if home is None or home.lat is None or home.lon is None:
        return []
    done = {e.slug for e in p.events}
    out = []
    for e in catalog.active():
        if e.slug in done or e.lat is None or e.lon is None:
            continue
        # Юниорские старты — только для детей 4–14 лет: взрослому как «следующая
        # цель» они не годятся.
        if e.series == 2:
            continue
        out.append(
            {
                "slug": e.slug,
                "name": e.name,
                "country": e.country_name,
                "iso2": e.iso2,
                "series": e.series,
                "km": round(haversine_km(home.lat, home.lon, e.lat, e.lon), 1),
                "lat": e.lat,
                "lon": e.lon,
            }
        )
    out.sort(key=lambda x: x["km"])
    return out[:limit]


def farthest_horizons(p: AthleteProfile, limit: int = 3) -> list[dict]:
    """Самые дальние незакрытые площадки — «дерзкие» цели."""
    home = p.home_event
    if home is None or home.lat is None or home.lon is None:
        return []
    done = {e.slug for e in p.events}
    out = []
    for e in catalog.active():
        if e.slug in done or e.lat is None or e.lon is None or e.series == 2:
            continue
        out.append(
            {
                "slug": e.slug,
                "name": e.name,
                "country": e.country_name,
                "km": round(haversine_km(home.lat, home.lon, e.lat, e.lon), 0),
            }
        )
    out.sort(key=lambda x: -x["km"])
    return out[:limit]


def country_coverage(p: AthleteProfile) -> list[dict]:
    """Покрытие по странам: сколько площадок закрыто из доступных."""
    done_by_iso: dict[str, set[str]] = defaultdict(set)
    for e in p.events:
        if e.iso2:
            done_by_iso[e.iso2].add(e.slug)
    out = []
    for row in catalog.country_list():
        iso2 = row["iso2"]
        done = len(done_by_iso.get(iso2, set()))
        if not row["events"]:
            continue
        out.append(
            {
                "iso2": iso2,
                "name": row["name"],
                "done": done,
                "total": row["events"],
                "share": round(done / row["events"] * 100, 1) if row["events"] else 0.0,
            }
        )
    return sorted(out, key=lambda x: (-x["done"], x["name"]))


async def save_profile_cache(p: AthleteProfile) -> None:
    """Сохранить срез профиля — по нему строятся рейтинги."""
    if not p.exists:
        return
    ch = p.challenges
    async with session_scope() as db:
        await db.execute(
            text(
                """
                INSERT INTO athlete_profiles (
                    athlete_id, name, age_category, gender, total_runs, total_events, total_countries,
                    first_run_date, last_run_date, pb_sec, pb_slug, pb_date, best_age_grade, avg_age_grade,
                    volunteer_credits, volunteer_roles, p_index, v_index, wilson_index, wilson_floating,
                    tourist_quotient, longest_streak, current_streak, home_slug, home_runs, wins,
                    total_time_sec, junior_runs, computed_at
                ) VALUES (
                    :aid, :name, :cat, :gender, :runs, :events, :countries,
                    :first, :last, :pb, :pb_slug, :pb_date, :bag, :aag,
                    :vc, :vr, :p_index, :v_index, :wilson, :wilson_f,
                    :tq, :streak, :cstreak, :home, :home_runs, :wins,
                    :ttime, :jruns, now()
                )
                ON CONFLICT (athlete_id) DO UPDATE SET
                    name = EXCLUDED.name, age_category = EXCLUDED.age_category, gender = EXCLUDED.gender,
                    total_runs = EXCLUDED.total_runs, total_events = EXCLUDED.total_events,
                    total_countries = EXCLUDED.total_countries, first_run_date = EXCLUDED.first_run_date,
                    last_run_date = EXCLUDED.last_run_date, pb_sec = EXCLUDED.pb_sec,
                    pb_slug = EXCLUDED.pb_slug, pb_date = EXCLUDED.pb_date,
                    best_age_grade = EXCLUDED.best_age_grade, avg_age_grade = EXCLUDED.avg_age_grade,
                    volunteer_credits = EXCLUDED.volunteer_credits, volunteer_roles = EXCLUDED.volunteer_roles,
                    p_index = EXCLUDED.p_index, v_index = EXCLUDED.v_index,
                    wilson_index = EXCLUDED.wilson_index, wilson_floating = EXCLUDED.wilson_floating,
                    tourist_quotient = EXCLUDED.tourist_quotient, longest_streak = EXCLUDED.longest_streak,
                    current_streak = EXCLUDED.current_streak, home_slug = EXCLUDED.home_slug,
                    home_runs = EXCLUDED.home_runs, wins = EXCLUDED.wins,
                    total_time_sec = EXCLUDED.total_time_sec, junior_runs = EXCLUDED.junior_runs,
                    computed_at = now()
                """
            ),
            {
                "aid": p.athlete_id,
                "name": p.name,
                "cat": p.age_category,
                "gender": p.gender,
                "runs": p.total_runs,
                "events": p.total_events,
                "countries": p.total_countries,
                "first": p.first_run_date,
                "last": p.last_run_date,
                "pb": p.pb_sec,
                "pb_slug": p.pb_slug,
                "pb_date": p.pb_date,
                "bag": p.best_age_grade,
                "aag": p.avg_age_grade,
                "vc": p.volunteer_credits,
                "vr": len(p.volunteer_roles),
                "p_index": ch["p_index"].value if "p_index" in ch else 0,
                "v_index": ch["v_index"].value if "v_index" in ch else 0,
                "wilson": ch["wilson_index"].value if "wilson_index" in ch else 0,
                "wilson_f": ch["wilson_index"].detail.get("floating", 0) if "wilson_index" in ch else 0,
                "tq": round(p.total_events / p.total_runs, 4) if p.total_runs else None,
                "streak": ch["streak"].value if "streak" in ch else 0,
                "cstreak": ch["streak"].detail.get("current", 0) if "streak" in ch else 0,
                "home": p.home_slug,
                "home_runs": p.home_runs,
                "wins": p.wins,
                "ttime": p.total_time_sec,
                "jruns": p.junior_runs,
            },
        )
        await db.commit()


async def athlete_ranks(athlete_id: int) -> list[dict]:
    """Места этого бегуна во всех рейтингах, где он есть."""
    async with session_scope() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT r.metric, r.scope, r.gender, r.rank, r.value, r.value_text, m.total
                    FROM ranking_entries r
                    LEFT JOIN ranking_meta m
                           ON m.metric = r.metric AND m.scope = r.scope AND m.gender = r.gender
                    WHERE r.athlete_id = :aid
                    ORDER BY r.rank
                    """
                ),
                {"aid": athlete_id},
            )
        ).mappings().all()
    return [dict(r) for r in rows]


def recent_activity_window(p: AthleteProfile) -> datetime | None:
    if not p.last_run_date:
        return None
    return datetime.combine(p.last_run_date, datetime.min.time(), tzinfo=UTC)


def compare(a: AthleteProfile, b: AthleteProfile) -> dict:
    """Сравнение двух бегунов: сводка бок о бок + история общих стартов.

    Формулировки итога нейтральные («faster on the day», не «победа») — сюда
    приходят сравнивать себя с друзьями, обижать никого не нужно.
    """
    a_runs = {(v.run.slug, v.run.run_date): v for v in a.history}
    together: list[dict] = []
    a_faster = b_faster = level = 0
    for v in b.history:
        key = (v.run.slug, v.run.run_date)
        mine = a_runs.get(key)
        if mine is None:
            continue
        delta = mine.run.finish_time_sec - v.run.finish_time_sec
        if delta < 0:
            a_faster += 1
        elif delta > 0:
            b_faster += 1
        else:
            level += 1
        together.append(
            {
                "slug": v.run.slug,
                "event_name": v.run.event_name,
                "date": v.run.run_date,
                "a_time": mine.run.finish_time_sec,
                "b_time": v.run.finish_time_sec,
                "a_position": mine.run.position,
                "b_position": v.run.position,
                "delta": delta,
            }
        )
    together.sort(key=lambda x: x["date"], reverse=True)

    def row(label, va, vb, fmt="number", lower_wins=False):
        return {"label": label, "a": va, "b": vb, "format": fmt, "lower_wins": lower_wins}

    rows = [
        row("Finishes", a.total_runs, b.total_runs),
        row("Locations", a.total_events, b.total_events),
        row("Countries", a.total_countries, b.total_countries),
        row("Personal best", a.pb_sec, b.pb_sec, "time", lower_wins=True),
        row("Best age grade", a.best_age_grade, b.best_age_grade, "percent"),
        row("Volunteer shifts", a.volunteer_credits, b.volunteer_credits),
        row("Wins", a.wins, b.wins),
        row(
            "Longest streak",
            a.challenges["streak"].value if "streak" in a.challenges else None,
            b.challenges["streak"].value if "streak" in b.challenges else None,
        ),
        row(
            "p-index",
            a.challenges["p_index"].value if "p_index" in a.challenges else None,
            b.challenges["p_index"].value if "p_index" in b.challenges else None,
        ),
    ]

    # Из истории, а не из сводок по площадкам: история — первоисточник.
    shared_events = {v.run.slug for v in a.history} & {v.run.slug for v in b.history}

    return {
        "rows": rows,
        "together": together[:50],
        "together_total": len(together),
        "a_faster": a_faster,
        "b_faster": b_faster,
        "level": level,
        "shared_events": len(shared_events),
    }
