"""Публичный профиль бегуна."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import text

from ...config import settings
from ...db import session_scope
from ...services import athletes as svc
from ...services.auth import current_user
from .. import templates as tpl

router = APIRouter()


async def _is_opted_out(athlete_id: int) -> bool:
    async with session_scope() as db:
        row = (
            await db.execute(
                text("SELECT 1 FROM athlete_optouts WHERE athlete_id = :a"), {"a": athlete_id}
            )
        ).first()
    return row is not None


@router.get("/athletes/{athlete_id}")
async def athlete_page(request: Request, athlete_id: int):
    user = await current_user(request)
    is_me = bool(user and user.athlete_id == athlete_id)

    if await _is_opted_out(athlete_id) and not is_me:
        return tpl.render(request, "athletes/hidden.html", {"title": "Profile hidden"}, status_code=404)

    profile = await svc.load_profile(athlete_id)
    if not profile.exists:
        raise HTTPException(status_code=404)

    # Режим приватности: в claimed_only глубокая статистика доступна только
    # владельцу подтверждённого профиля, остальным — обзорные цифры.
    deep = is_me or settings.public_profile_mode == "open"

    ranks = await svc.athlete_ranks(athlete_id) if deep else []
    context = {
        "title": profile.display_name,
        "p": profile,
        "is_me": is_me,
        "deep": deep,
        "ranks": ranks,
        "on_this_day": svc.on_this_day(profile) if deep else [],
        "heatmap": svc.heatmap(profile) if deep else None,
        "histogram": svc.time_histogram(profile) if deep else None,
        "nendy": svc.nearest_not_done(profile) if deep else [],
        "coverage": svc.country_coverage(profile) if deep else [],
    }
    return tpl.render(request, "athletes/profile.html", context)


@router.get("/athletes/{athlete_id}/runs")
async def athlete_runs(request: Request, athlete_id: int, sort: str = "date", order: str = "desc"):
    user = await current_user(request)
    is_me = bool(user and user.athlete_id == athlete_id)
    if await _is_opted_out(athlete_id) and not is_me:
        raise HTTPException(status_code=404)

    profile = await svc.load_profile(athlete_id, with_challenges=False)
    if not profile.exists:
        raise HTTPException(status_code=404)

    rows = list(profile.history)
    keys = {
        "date": lambda v: v.run.run_date,
        "time": lambda v: v.run.finish_time_sec,
        "event": lambda v: v.run.event_name.lower(),
        "position": lambda v: v.run.position or 10**6,
        "age_grade": lambda v: v.run.age_grade or 0,
    }
    rows.sort(key=keys.get(sort, keys["date"]), reverse=(order == "desc"))

    return tpl.render(
        request,
        "athletes/runs.html",
        {
            "title": f"{profile.display_name} — all runs",
            "p": profile,
            "rows": rows,
            "sort": sort,
            "order": order,
            "is_me": is_me,
        },
    )


@router.get("/athletes/{athlete_id}/challenges")
async def athlete_challenges(request: Request, athlete_id: int):
    user = await current_user(request)
    is_me = bool(user and user.athlete_id == athlete_id)
    if await _is_opted_out(athlete_id) and not is_me:
        raise HTTPException(status_code=404)

    profile = await svc.load_profile(athlete_id)
    if not profile.exists:
        raise HTTPException(status_code=404)

    from ...domain.catalog import CHALLENGE_META, GROUP_TITLES

    grouped: dict[str, list] = {g: [] for g in GROUP_TITLES}
    for code, ch in profile.challenges.items():
        meta = CHALLENGE_META.get(code)
        if meta:
            grouped[meta.group].append((meta, ch))

    return tpl.render(
        request,
        "athletes/challenges.html",
        {
            "title": f"{profile.display_name} — achievements",
            "p": profile,
            "grouped": grouped,
            "is_me": is_me,
        },
    )


@router.get("/athletes/{athlete_id}/map")
async def athlete_map(request: Request, athlete_id: int):
    user = await current_user(request)
    is_me = bool(user and user.athlete_id == athlete_id)
    profile = await svc.load_profile(athlete_id, with_challenges=False)
    if not profile.exists:
        raise HTTPException(status_code=404)
    return tpl.render(
        request,
        "athletes/map.html",
        {
            "title": f"{profile.display_name} — map",
            "p": profile,
            "is_me": is_me,
            "coverage": svc.country_coverage(profile),
            "nendy": svc.nearest_not_done(profile, limit=10),
            "horizons": svc.farthest_horizons(profile),
        },
    )


@router.get("/compare")
async def compare_page(request: Request, a: int, b: int):
    """Head-to-head. Вход — только по прямой ссылке или «Compare with me»:
    публичного поиска участников по имени на сайте сознательно нет."""
    user = await current_user(request)
    for athlete_id in (a, b):
        me = bool(user and user.athlete_id == athlete_id)
        if await _is_opted_out(athlete_id) and not me:
            raise HTTPException(status_code=404)

    pa = await svc.load_profile(a)
    pb = await svc.load_profile(b)
    if not pa.exists or not pb.exists:
        raise HTTPException(status_code=404)

    return tpl.render(
        request,
        "athletes/compare.html",
        {
            "title": f"{pa.display_name} vs {pb.display_name}",
            "a": pa,
            "b": pb,
            "cmp": svc.compare(pa, pb),
        },
    )
