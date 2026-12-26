"""Карты: мировая и личная."""

from __future__ import annotations

from fastapi import APIRouter, Request

from ...services import athletes as svc
from ...services.auth import current_user
from ...services.catalog import catalog
from .. import templates as tpl

router = APIRouter()


@router.get("/map")
async def world_map(request: Request):
    user = await current_user(request)
    await catalog.ensure()

    visited: set[str] = set()
    if user and user.athlete_id:
        profile = await svc.load_profile(user.athlete_id, with_challenges=False)
        visited = {e.slug for e in profile.events}

    return tpl.render(
        request,
        "map.html",
        {
            "title": "World map",
            "countries": catalog.country_list(),
            "visited_count": len(visited),
            "has_profile": bool(user and user.athlete_id),
        },
    )
