"""Картинки для превью ссылок и «Поделиться».

Кеш на диске: карточка площадки рендерится раз в сутки, профиль — по версии
последнего забега. Соцсети дёргают og:image на каждый разворот ссылки,
рендерить каждый раз было бы расточительно.
"""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import text

from ...db import session_scope
from ...domain.common import format_time
from ...services import athletes as asvc
from ...services.catalog import catalog
from ...share import render

router = APIRouter()

CACHE_DIR = Path("data/og")
CACHE_HEADERS = {"Cache-Control": "public, max-age=21600"}


def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _cached(key: str, builder) -> bytes:
    path = CACHE_DIR / f"{key}.png"
    if path.exists():
        return path.read_bytes()
    payload = _png(builder())
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return payload


def _compact(n) -> str:
    if n is None:
        return "—"
    n = int(n)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
    if n >= 10_000:
        return f"{n / 1000:.0f}k"
    return f"{n:,}".replace(",", " ")


@router.get("/og/default.png")
async def og_default():
    payload = _cached("default", render.og_default)
    return Response(payload, media_type="image/png", headers=CACHE_HEADERS)


@router.get("/og/event/{slug}.png")
async def og_event(slug: str):
    await catalog.ensure()
    info = catalog.get(slug)
    if info is None:
        raise HTTPException(status_code=404)

    async with session_scope() as db:
        rec = (
            await db.execute(
                text(
                    """
                    SELECT gender, athlete_name, finish_time_sec
                    FROM event_top_times WHERE slug = :s AND gender IN ('M','W') AND rank = 1
                    """
                ),
                {"s": slug},
            )
        ).mappings().all()
    records = {r["gender"]: r for r in rec}

    def build():
        tiles = [
            (_compact(info.total_finishes), "finishes"),
            (str(info.events_held), "events held"),
            (str(int(info.avg_attendance)) if info.avg_attendance else "—", "avg turnout"),
        ]
        if "M" in records or "W" in records:
            best = min(records.values(), key=lambda r: r["finish_time_sec"])
            tiles.append((format_time(best["finish_time_sec"]), "course record"))
        else:
            tiles.append((format_time(info.median_time_sec), "median time"))
        since = f"since {info.first_run_date.strftime('%b %Y')}" if info.first_run_date else None
        return render.og_event(
            {
                "name": info.name,
                "location": info.location,
                "country": info.country_name,
                "tiles": tiles,
                "footer": " · ".join(x for x in (since, "saturly.run") if x),
            }
        )

    # Версия в ключе — дата последнего старта: после нового протокола карточка перерисуется.
    version = info.last_run_date.isoformat() if info.last_run_date else "0"
    payload = _cached(f"event-{slug}-{version}", build)
    return Response(payload, media_type="image/png", headers=CACHE_HEADERS)


@router.get("/og/athlete/{athlete_id}.png")
async def og_athlete(athlete_id: int):
    async with session_scope() as db:
        opted_out = (
            await db.execute(
                text("SELECT 1 FROM athlete_optouts WHERE athlete_id = :a"), {"a": athlete_id}
            )
        ).first()
    if opted_out:
        raise HTTPException(status_code=404)

    profile = await asvc.load_profile(athlete_id, with_challenges=False)
    if not profile.exists:
        raise HTTPException(status_code=404)

    def build():
        tiles = [
            (str(profile.total_runs), "finishes"),
            (str(profile.total_events), "locations"),
            (format_time(profile.pb_sec), "personal best"),
            (
                f"{profile.best_age_grade:.1f}%" if profile.best_age_grade else str(profile.total_countries),
                "best age grade" if profile.best_age_grade else "countries",
            ),
        ]
        since = f"running since {profile.first_run_date.year}" if profile.first_run_date else None
        return render.og_athlete(
            {
                "name": profile.display_name,
                "category": profile.age_category,
                "since": since,
                "tiles": tiles,
            }
        )

    version = profile.last_run_date.isoformat() if profile.last_run_date else "0"
    payload = _cached(f"athlete-{athlete_id}-{version}", build)
    return Response(payload, media_type="image/png", headers=CACHE_HEADERS)


@router.get("/share/athlete/{athlete_id}.png")
async def share_athlete(athlete_id: int):
    """Карточка 9:16 для сторис — то, что человек шлёт сам."""
    async with session_scope() as db:
        opted_out = (
            await db.execute(
                text("SELECT 1 FROM athlete_optouts WHERE athlete_id = :a"), {"a": athlete_id}
            )
        ).first()
    if opted_out:
        raise HTTPException(status_code=404)

    profile = await asvc.load_profile(athlete_id)
    if not profile.exists:
        raise HTTPException(status_code=404)

    def build():
        home = profile.home_event
        tiles = [
            (str(profile.total_runs), "finishes"),
            (str(profile.total_events), "locations"),
            (format_time(profile.pb_sec), "personal best"),
            (f"{profile.best_age_grade:.1f}%" if profile.best_age_grade else "—", "best age grade"),
            (str(profile.total_countries), "countries"),
            (str(profile.volunteer_credits), "volunteer shifts"),
        ]
        highlight = None
        medals = [
            (code, ch) for code, ch in profile.challenges.items() if ch.best_level == "gold"
        ]
        if medals:
            from ...domain.catalog import CHALLENGE_META

            code, ch = medals[0]
            meta = CHALLENGE_META.get(code)
            if meta:
                highlight = (f"Gold · {meta.title}", meta.tagline)
        subtitle_parts = []
        if profile.first_run_date:
            subtitle_parts.append(f"running since {profile.first_run_date.year}")
        if home:
            subtitle_parts.append(f"home: {home.name}")
        return render.story_athlete(
            {
                "name": profile.display_name,
                "subtitle": " · ".join(subtitle_parts) or None,
                "tiles": tiles,
                "highlight": highlight,
            }
        )

    version = profile.last_run_date.isoformat() if profile.last_run_date else "0"
    payload = _cached(f"story-{athlete_id}-{version}-{date.today().isoformat()}", build)
    return Response(
        payload,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600", "Content-Disposition": "inline; filename=saturly.png"},
    )


# Плашки-акценты по видам вех. Текст короткий и капсом — это шапка карточки.
_MILESTONE_BADGES = {
    "first_run": "FIRST FINISH",
    "run_club": "NEW CLUB",
    "location_club": "LOCAL LEGEND",
    "new_country": "NEW COUNTRY",
    "new_location": "NEW LOCATION",
    "pb": "PERSONAL BEST",
    "win": "FIRST FINISHER",
}


@router.get("/share/athlete/{athlete_id}/milestone.png")
async def share_milestone(athlete_id: int, kind: str, when: str):
    """Карточка конкретной вехи. Веха адресуется парой (вид, дата) —
    стабильного идентификатора у неё нет, она пересчитывается из истории."""
    async with session_scope() as db:
        opted_out = (
            await db.execute(
                text("SELECT 1 FROM athlete_optouts WHERE athlete_id = :a"), {"a": athlete_id}
            )
        ).first()
    if opted_out:
        raise HTTPException(status_code=404)

    profile = await asvc.load_profile(athlete_id, with_challenges=False)
    if not profile.exists:
        raise HTTPException(status_code=404)

    try:
        target_date = date.fromisoformat(when)
    except ValueError:
        raise HTTPException(status_code=400) from None

    milestone = next(
        (m for m in profile.milestones if m.kind == kind and m.when == target_date), None
    )
    if milestone is None:
        raise HTTPException(status_code=404)

    def build():
        # Масштаб на день вехи: сколько финишей/локаций/стран было К ЭТОМУ моменту.
        upto = [v for v in profile.history if v.run.run_date <= target_date]
        events_upto = len({v.run.slug for v in upto})
        countries_upto = len({v.run.iso2 for v in upto if v.run.iso2})
        best_upto = min((v.run.finish_time_sec for v in upto if not v.run.is_junior), default=None)
        # У гео-вех и клубов заголовок — сама суть (страна, площадка, «250 finishes»),
        # иначе он дублирует плашку сверху.
        if kind in ("new_country", "new_location") and milestone.detail:
            title, detail = milestone.detail, None
        else:
            title, detail = milestone.title, milestone.detail
        return render.story_milestone(
            {
                "badge": _MILESTONE_BADGES.get(kind, "MILESTONE"),
                "title": title,
                "detail": detail,
                "when": target_date.strftime("%-d %B %Y"),
                "name": profile.display_name,
                "tiles": [
                    (str(len(upto)), "finishes"),
                    (str(events_upto), "locations"),
                    (format_time(best_upto), "best time"),
                    (str(countries_upto), "countries"),
                ],
            }
        )

    payload = _cached(f"milestone-{athlete_id}-{kind}-{when}", build)
    return Response(
        payload,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400", "Content-Disposition": "inline; filename=saturly.png"},
    )
