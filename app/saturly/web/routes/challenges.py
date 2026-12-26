"""Каталог достижений и челленджей."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ...domain.catalog import CHALLENGE_META, GROUP_TITLES
from ...domain.challenges import LEVELS, TIER_ORDER, TIERS
from ...services import athletes as svc
from ...services.auth import current_user
from .. import templates as tpl

router = APIRouter()


@router.get("/challenges")
async def index(request: Request):
    user = await current_user(request)

    mine = {}
    if user and user.athlete_id:
        profile = await svc.load_profile(user.athlete_id)
        mine = profile.challenges

    grouped: dict[str, list] = {g: [] for g in GROUP_TITLES}
    for code, meta in CHALLENGE_META.items():
        grouped[meta.group].append({"meta": meta, "tiers": TIERS.get(code, {}), "mine": mine.get(code)})

    return tpl.render(
        request,
        "challenges/index.html",
        {
            "title": "Achievements and challenges",
            "grouped": grouped,
            "has_profile": bool(user and user.athlete_id),
            "levels": LEVELS,
            "tier_order": TIER_ORDER,
        },
    )


@router.get("/challenges/{code}")
async def detail(request: Request, code: str):
    user = await current_user(request)
    meta = CHALLENGE_META.get(code)
    if meta is None:
        raise HTTPException(status_code=404)

    mine = None
    profile = None
    if user and user.athlete_id:
        profile = await svc.load_profile(user.athlete_id)
        mine = profile.challenges.get(code)

    return tpl.render(
        request,
        "challenges/detail.html",
        {
            "title": meta.title,
            "meta": meta,
            "tiers": TIERS.get(code, {}),
            "mine": mine,
            "p": profile,
            "levels": LEVELS,
            "tier_order": TIER_ORDER,
        },
    )
