"""JSON-эндпоинты для интерактивных частей страниц и внешних инструментов."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from ...db import session_scope, source_scope
from ...services import athletes as svc
from ...services.auth import current_user
from ...services.catalog import catalog

router = APIRouter(prefix="/api")


@router.get("/search")
async def search(q: str = Query(..., min_length=1), limit: int = 8):
    """Поиск по площадкам и по номеру бегуна."""
    await catalog.ensure()
    events = [
        {
            "slug": e.slug,
            "name": e.name,
            "location": e.location,
            "iso2": e.iso2,
            "country": e.country_name,
            "series": e.series,
            "status": e.status,
        }
        for e in catalog.search(q, limit=limit)
    ]
    athlete = None
    digits = "".join(c for c in q if c.isdigit())
    if digits and len(digits) >= 3:
        athlete = {"athlete_id": int(digits)}
    return {"events": events, "athlete": athlete}


@router.get("/events.geojson")
async def events_geojson(
    country: str | None = None,
    series: int | None = None,
    status: str = "active",
    visited_for: int | None = None,
):
    """Точки для карты. Формат GeoJSON, чтобы карта строилась одним слоем."""
    await catalog.ensure()
    visited: set[str] = set()
    if visited_for:
        profile = await svc.load_profile(visited_for, with_challenges=False)
        visited = {e.slug for e in profile.events}

    features = []
    for e in catalog.all():
        if e.lat is None or e.lon is None:
            continue
        if status != "all" and e.status != status:
            continue
        if country and e.iso2 != country:
            continue
        if series and e.series != series:
            continue
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [e.lon, e.lat]},
                "properties": {
                    "slug": e.slug,
                    "name": e.name,
                    "country": e.country_name,
                    "iso2": e.iso2,
                    "series": e.series,
                    "runs": e.events_held,
                    "attendance": e.avg_attendance,
                    "visited": e.slug in visited,
                },
            }
        )
    return JSONResponse({"type": "FeatureCollection", "features": features})


@router.get("/events/{slug}/attendance")
async def attendance(slug: str, limit: int = 260):
    async with session_scope() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT run_date, run_number, finishers, fastest_sec
                    FROM event_days WHERE slug = :s ORDER BY run_date DESC LIMIT :n
                    """
                ),
                {"s": slug, "n": limit},
            )
        ).mappings().all()
    return {"slug": slug, "days": [dict(r) | {"run_date": r["run_date"].isoformat()} for r in reversed(rows)]}


@router.get("/athletes/{athlete_id}/summary")
async def athlete_summary(athlete_id: int):
    profile = await svc.load_profile(athlete_id, with_challenges=False)
    if not profile.exists:
        raise HTTPException(status_code=404)
    return {
        "athlete_id": profile.athlete_id,
        "name": profile.display_name,
        "runs": profile.total_runs,
        "events": profile.total_events,
        "countries": profile.total_countries,
        "pb_sec": profile.pb_sec,
        "best_age_grade": profile.best_age_grade,
        "volunteer_credits": profile.volunteer_credits,
        "first_run": profile.first_run_date.isoformat() if profile.first_run_date else None,
        "last_run": profile.last_run_date.isoformat() if profile.last_run_date else None,
        "home": profile.home_slug,
    }


@router.get("/athletes/{athlete_id}/heatmap")
async def athlete_heatmap(athlete_id: int):
    profile = await svc.load_profile(athlete_id, with_challenges=False)
    if not profile.exists:
        raise HTTPException(status_code=404)
    return svc.heatmap(profile)


@router.get("/athletes/{athlete_id}/histogram")
async def athlete_histogram(athlete_id: int, bin: int | None = None):
    profile = await svc.load_profile(athlete_id, with_challenges=False)
    if not profile.exists:
        raise HTTPException(status_code=404)
    return svc.time_histogram(profile, bin_seconds=bin)


@router.get("/athletes/{athlete_id}/visited.geojson")
async def athlete_visited(athlete_id: int):
    profile = await svc.load_profile(athlete_id, with_challenges=False)
    if not profile.exists:
        raise HTTPException(status_code=404)
    await catalog.ensure()
    done = {e.slug: e for e in profile.events}
    features = []
    for e in catalog.all():
        if e.lat is None or e.lon is None:
            continue
        mine = done.get(e.slug)
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [e.lon, e.lat]},
                "properties": {
                    "slug": e.slug,
                    "name": e.name,
                    "iso2": e.iso2,
                    "series": e.series,
                    "visited": mine is not None,
                    "runs": mine.runs if mine else 0,
                    "best": mine.best_sec if mine else None,
                },
            }
        )
    return JSONResponse({"type": "FeatureCollection", "features": features})


@router.get("/athlete-preview/{athlete_id}")
async def athlete_preview(request: Request, athlete_id: int):
    """Превью перед привязкой профиля: «это точно вы?»"""
    await current_user(request)
    async with source_scope() as conn:
        row = (
            await conn.execute(
                text("SELECT athlete_id, name, age_category, total_runs FROM athletes WHERE athlete_id = :a"),
                {"a": athlete_id},
            )
        ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="No athlete with that number")

    profile = await svc.load_profile(athlete_id, with_challenges=False)
    return {
        "athlete_id": athlete_id,
        "name": row["name"],
        "age_category": row["age_category"],
        "runs": profile.total_runs,
        "events": profile.total_events,
        "home": profile.home_slug,
        "home_name": catalog.get(profile.home_slug).name if profile.home_slug and catalog.get(profile.home_slug) else None,
        "first_run": profile.first_run_date.isoformat() if profile.first_run_date else None,
        "last_run": profile.last_run_date.isoformat() if profile.last_run_date else None,
        "pb_sec": profile.pb_sec,
    }
