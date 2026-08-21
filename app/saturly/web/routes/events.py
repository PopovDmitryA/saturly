"""Каталог площадок и страница площадки."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from ...services import events as ev
from ...services.auth import current_user
from ...services.catalog import catalog
from .. import templates as tpl

router = APIRouter()


@router.get("/events")
async def catalog_page(
    request: Request,
    q: str | None = None,
    country: str | None = None,
    series: int | None = None,
    status: str = "active",
    sort: str = "name",
    page: int = Query(1, ge=1),
):
    await current_user(request)
    data = await ev.catalog_page(
        query=q, country=country, series=series, status=status, sort=sort, page=page
    )
    return tpl.render(
        request,
        "events/index.html",
        {
            "title": "Every event in the world",
            "data": data,
            "filters": {"q": q or "", "country": country, "series": series, "status": status, "sort": sort},
        },
    )


@router.get("/events/{slug}")
async def event_page(request: Request, slug: str):
    user = await current_user(request)
    page = await ev.load_event(slug)
    if page is None:
        raise HTTPException(status_code=404)

    # Личный срез по этой площадке — только для привязанного профиля.
    mine = None
    if user and user.athlete_id:
        from ...services.athletes import load_profile

        profile = await load_profile(user.athlete_id, with_challenges=False)
        here = [v for v in profile.history if v.run.slug == slug]
        if here:
            best = min(here, key=lambda v: v.run.finish_time_sec)
            mine = {
                "runs": len(here),
                "best": best.run.finish_time_sec,
                "best_date": best.run.run_date,
                "first": here[0].run.run_date,
                "last": here[-1].run.run_date,
                "share": round(len(here) / max(1, profile.total_runs) * 100, 1),
            }

    return tpl.render(
        request,
        "events/event.html",
        {
            "title": page.info.name,
            "page": page,
            "e": page.info,
            "mine": mine,
        },
    )


@router.get("/events/{slug}/results")
async def event_results(request: Request, slug: str):
    await current_user(request)
    info = catalog.get(slug)
    if info is None:
        raise HTTPException(status_code=404)
    rows = await ev.last_saturday_results(slug, limit=200)
    return tpl.render(
        request,
        "events/results.html",
        {"title": f"{info.name} — latest results", "e": info, "rows": rows},
    )


@router.get("/events/{slug}/hall")
async def event_hall(request: Request, slug: str, kind: str = "time", gender: str = "A"):
    await current_user(request)
    page = await ev.load_event(slug, hall_size=100)
    if page is None:
        raise HTTPException(status_code=404)
    return tpl.render(
        request,
        "events/hall.html",
        {
            "title": f"{page.info.name} — hall of fame",
            "page": page,
            "e": page.info,
            "kind": kind,
            "gender": gender,
        },
    )
