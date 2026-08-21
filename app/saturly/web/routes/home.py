"""Главная страница и общие разделы."""

from __future__ import annotations

from fastapi import APIRouter, Request

from ...services import events as ev
from ...services.auth import current_user
from ...services.catalog import catalog
from .. import templates as tpl

router = APIRouter()


@router.get("/")
async def index(request: Request):
    await current_user(request)
    await catalog.ensure()
    snapshot = await ev.world_snapshot()
    biggest = await ev.recent_world_days(limit=8)
    milestones = await ev.milestones_this_week()

    delta = None
    if snapshot.get("prev_finishers"):
        delta = snapshot["finishers"] - snapshot["prev_finishers"]

    return tpl.render(
        request,
        "home.html",
        {
            "title": "Deep stats for your Saturday 5k",
            "snapshot": snapshot,
            "biggest": biggest,
            "milestones": milestones,
            "delta": delta,
            "countries": catalog.country_list()[:12],
        },
    )


@router.get("/coverage")
async def coverage(request: Request):
    await current_user(request)
    data = await ev.coverage()
    return tpl.render(
        request,
        "coverage.html",
        {"title": "Data coverage", "data": data, "countries": catalog.country_list()},
    )


@router.get("/about")
async def about(request: Request):
    await current_user(request)
    return tpl.render(request, "about.html", {"title": "About saturly"})


@router.get("/privacy")
async def privacy(request: Request):
    await current_user(request)
    return tpl.render(request, "privacy.html", {"title": "Privacy"})
