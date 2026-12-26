"""Личный кабинет."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import text

from ...db import session_scope
from ...domain.catalog import CHALLENGE_META
from ...services import athletes as svc
from ...services.auth import current_user, set_home
from ...services.catalog import catalog
from .. import templates as tpl

router = APIRouter()

# Пресеты целей на год: свободный ввод не нужен, а понятный список — нужен.
GOAL_PRESETS = {
    "runs": {"title": "Finishes this year", "unit": "runs", "default": 30},
    "new_locations": {"title": "New locations", "unit": "locations", "default": 5},
    "new_countries": {"title": "New countries", "unit": "countries", "default": 1},
    "volunteering": {"title": "Volunteer shifts", "unit": "shifts", "default": 3},
    "sub_time": {"title": "Break a time barrier", "unit": "seconds", "default": 1500},
    "streak": {"title": "Longest streak", "unit": "weeks", "default": 10},
}


@router.get("/me")
async def cabinet(request: Request, error: str | None = None):
    user = await current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/me", status_code=303)
    await catalog.ensure()

    if not user.athlete_id:
        return tpl.render(
            request,
            "cabinet/link.html",
            {"title": "Connect your profile", "error": error},
        )

    profile = await svc.load_profile(user.athlete_id)
    year = date.today().year

    async with session_scope() as db:
        goals = (
            await db.execute(
                text("SELECT kind, target FROM user_goals WHERE user_id = :u AND year = :y"),
                {"u": user.id, "y": year},
            )
        ).mappings().all()

    goal_rows = []
    for g in goals:
        preset = GOAL_PRESETS.get(g["kind"])
        if not preset:
            continue
        current = _goal_progress(profile, g["kind"], year)
        goal_rows.append(
            {
                "kind": g["kind"],
                "title": preset["title"],
                "unit": preset["unit"],
                "target": g["target"],
                "current": current,
                "share": min(1.0, current / g["target"]) if g["target"] else 0,
                "on_track": _on_track(current, g["target"]),
            }
        )

    # Ближайшие цели: до какого клуба и какого уровня осталось меньше всего.
    upcoming = []
    for code, ch in profile.challenges.items():
        target = ch.next_target
        meta = CHALLENGE_META.get(code)
        if target and meta and ch.value > 0:
            tier, level, threshold = target
            upcoming.append(
                {
                    "code": code,
                    "title": meta.title,
                    "level": level,
                    "tier": tier,
                    "value": ch.value,
                    "threshold": threshold,
                    "left": threshold - ch.value,
                    "share": ch.progress_to_next(),
                    "format": meta.format,
                }
            )
    upcoming.sort(key=lambda x: (x["left"], -x["share"]))

    return tpl.render(
        request,
        "cabinet/dashboard.html",
        {
            "title": "Your Saturday",
            "p": profile,
            "last": profile.history[-1] if profile.history else None,
            "on_this_day": svc.on_this_day(profile),
            "heatmap": svc.heatmap(profile),
            "histogram": svc.time_histogram(profile),
            "nendy": svc.nearest_not_done(profile, limit=5),
            "horizons": svc.farthest_horizons(profile),
            "coverage": svc.country_coverage(profile)[:8],
            "upcoming": upcoming[:6],
            "goals": goal_rows,
            "presets": GOAL_PRESETS,
            "year": year,
            "error": error,
        },
    )


def _goal_progress(profile: svc.AthleteProfile, kind: str, year: int) -> int:
    runs_this_year = [v for v in profile.history if v.run.run_date.year == year]
    if kind == "runs":
        return len(runs_this_year)
    if kind == "new_locations":
        seen_before = {v.run.slug for v in profile.history if v.run.run_date.year < year}
        return len({v.run.slug for v in runs_this_year} - seen_before)
    if kind == "new_countries":
        seen_before = {v.run.iso2 for v in profile.history if v.run.run_date.year < year}
        return len({v.run.iso2 for v in runs_this_year if v.run.iso2} - seen_before)
    if kind == "volunteering":
        return profile.volunteer_credits
    if kind == "sub_time":
        best = min((v.run.finish_time_sec for v in runs_this_year if not v.run.is_junior), default=None)
        return best or 0
    if kind == "streak":
        ch = profile.challenges.get("streak")
        return ch.detail.get("current", 0) if ch else 0
    return 0


def _on_track(current: int, target: int) -> bool | None:
    """Линейный прогноз: успеваешь ли к концу года при текущем темпе."""
    if not target:
        return None
    today = date.today()
    share_of_year = today.timetuple().tm_yday / 365
    if share_of_year <= 0:
        return None
    return (current / target) >= share_of_year * 0.95


@router.post("/me/goals")
async def save_goal(request: Request, kind: str = Form(...), target: int = Form(...)):
    user = await current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/me", status_code=303)
    if kind not in GOAL_PRESETS:
        return RedirectResponse("/me", status_code=303)
    async with session_scope() as db:
        await db.execute(
            text(
                """
                INSERT INTO user_goals (user_id, year, kind, target)
                VALUES (:u, :y, :k, :t)
                ON CONFLICT (user_id, year, kind) DO UPDATE SET target = EXCLUDED.target
                """
            ),
            {"u": user.id, "y": date.today().year, "k": kind, "t": max(1, target)},
        )
        await db.commit()
    return RedirectResponse("/me", status_code=303)


@router.post("/me/goals/{kind}/delete")
async def delete_goal(request: Request, kind: str):
    user = await current_user(request)
    if user:
        async with session_scope() as db:
            await db.execute(
                text("DELETE FROM user_goals WHERE user_id = :u AND year = :y AND kind = :k"),
                {"u": user.id, "y": date.today().year, "k": kind},
            )
            await db.commit()
    return RedirectResponse("/me", status_code=303)


@router.get("/me/settings")
async def settings_page(request: Request):
    user = await current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/me/settings", status_code=303)
    await catalog.ensure()
    return tpl.render(
        request,
        "cabinet/settings.html",
        {"title": "Settings", "home_event": catalog.get(user.home_slug) if user.home_slug else None},
    )


@router.post("/me/settings")
async def save_settings(request: Request, home_slug: str = Form("")):
    user = await current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    await set_home(user.id, home_slug.strip() or None)
    return RedirectResponse("/me/settings", status_code=303)
