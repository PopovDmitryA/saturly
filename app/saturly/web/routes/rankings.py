"""Рейтинги: хаб и страница отдельной метрики."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import text

from ...db import session_scope
from ...etl.rankings import METRICS
from ...services.auth import current_user
from ...services.catalog import catalog
from .. import templates as tpl

router = APIRouter()

# Порядок карточек в хабе: сначала то, что понятно каждому.
HUB_ORDER = (
    "runs",
    "locations",
    "fastest",
    "age_grade",
    "volunteering",
    "p_index",
    "countries",
    "v_index",
    "wins",
    "volunteer_roles",
    "total_distance",
)

GROUPS = {
    "runs": "Running",
    "fastest": "Running",
    "age_grade": "Running",
    "total_distance": "Running",
    "locations": "Touring",
    "countries": "Touring",
    "p_index": "Touring",
    "wins": "Running",
    "volunteering": "Volunteering",
    "volunteer_roles": "Volunteering",
    "v_index": "Volunteering",
}


async def _top(metric: str, scope: str, gender: str, limit: int) -> list[dict]:
    async with session_scope() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT rank, athlete_id, athlete_name, value
                    FROM ranking_entries
                    WHERE metric = :m AND scope = :s AND gender = :g AND rank <= :n
                    ORDER BY rank
                    """
                ),
                {"m": metric, "s": scope, "g": gender, "n": limit},
            )
        ).mappings().all()
    return [dict(r) for r in rows]


async def _meta(metric: str, scope: str, gender: str) -> dict:
    async with session_scope() as db:
        row = (
            await db.execute(
                text(
                    "SELECT total, built_at FROM ranking_meta WHERE metric = :m AND scope = :s AND gender = :g"
                ),
                {"m": metric, "s": scope, "g": gender},
            )
        ).mappings().first()
    return dict(row) if row else {"total": 0, "built_at": None}


@router.get("/rankings")
async def hub(request: Request, country: str | None = None):
    await current_user(request)
    await catalog.ensure()
    scope = f"country:{country}" if country else "world"

    cards = []
    for metric in HUB_ORDER:
        spec = METRICS.get(metric)
        if not spec:
            continue
        top = await _top(metric, scope, "A", 3)
        if not top:
            continue
        meta = await _meta(metric, scope, "A")
        cards.append(
            {
                "metric": metric,
                "title": spec["title"],
                "format": spec["format"],
                "group": GROUPS.get(metric, "Other"),
                "top": top,
                "total": meta["total"],
            }
        )

    groups: dict[str, list] = {}
    for card in cards:
        groups.setdefault(card["group"], []).append(card)

    return tpl.render(
        request,
        "rankings/hub.html",
        {
            "title": "Rankings",
            "groups": groups,
            "country": country,
            "countries": catalog.country_list(),
        },
    )


@router.get("/rankings/{metric}")
async def metric_page(
    request: Request,
    metric: str,
    gender: str = "A",
    country: str | None = None,
    limit: int = Query(200, ge=10, le=1000),
):
    user = await current_user(request)
    spec = METRICS.get(metric)
    if spec is None:
        raise HTTPException(status_code=404)
    await catalog.ensure()

    scope = f"country:{country}" if country else "world"
    rows = await _top(metric, scope, gender, limit)
    meta = await _meta(metric, scope, gender)

    me = None
    if user and user.athlete_id:
        from ...etl.rankings import athlete_rank

        try:
            me = athlete_rank(metric, user.athlete_id, scope=scope, gender=gender)
        except Exception:
            me = None

    return tpl.render(
        request,
        "rankings/metric.html",
        {
            "title": spec["title"],
            "metric": metric,
            "spec": spec,
            "rows": rows,
            "meta": meta,
            "gender": gender,
            "country": country,
            "countries": catalog.country_list(),
            "me": me,
            "limit": limit,
        },
    )
