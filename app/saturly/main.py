"""Точка входа веб-приложения.

Рендер серверный (Jinja2), без одностраничного приложения. Причина простая:
основной канал прихода людей на такой сайт — поиск, а страницы площадок и
бегунов должны отдаваться поисковику готовым HTML. В run5k.run пришлось
городить пререндер по User-Agent поверх SPA; здесь этой проблемы нет по
устройству.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .config import settings
from .db import dispose_engines
from .domain.common import format_pace, format_time
from .services.catalog import catalog
from .web import templates as tpl
from .web.routes import api, athletes, auth, cabinet, challenges, events, home, maps, rankings, share


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await catalog.ensure()
    except Exception as exc:  # сайт должен подниматься даже с пустой базой
        print(f"каталог не загружен: {exc}")
    yield
    await dispose_engines()


app = FastAPI(
    title="saturly",
    docs_url="/api/docs" if settings.debug else None,
    openapi_url="/api/openapi.json" if settings.debug else None,
    lifespan=lifespan,
)

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    session_cookie=settings.session_cookie,
    max_age=settings.session_max_age,
    same_site="lax",
    https_only=not settings.debug,
)

app.mount("/static", StaticFiles(directory=str(tpl.STATIC_DIR)), name="static")

app.include_router(home.router)
app.include_router(events.router)
app.include_router(athletes.router)
app.include_router(rankings.router)
app.include_router(challenges.router)
app.include_router(maps.router)
app.include_router(cabinet.router)
app.include_router(auth.router)
app.include_router(api.router)
app.include_router(share.router)


@app.exception_handler(404)
async def not_found(request: Request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": "not_found"}, status_code=404)
    return tpl.render(request, "errors/404.html", {"title": "Page not found"}, status_code=404)


@app.get("/healthz", include_in_schema=False)
async def healthz():
    return {"status": "ok", "events": len(catalog.all())}


@app.get("/robots.txt", include_in_schema=False, response_class=HTMLResponse)
async def robots():
    body = f"User-agent: *\nAllow: /\nSitemap: {settings.base_url}/sitemap.xml\n"
    return HTMLResponse(body, media_type="text/plain")


@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap():
    await catalog.ensure()
    urls = [f"{settings.base_url}/", f"{settings.base_url}/events", f"{settings.base_url}/rankings"]
    urls += [f"{settings.base_url}/events/{e.slug}" for e in catalog.active()]
    body = "\n".join(f"  <url><loc>{u}</loc></url>" for u in urls)
    xml = f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{body}\n</urlset>'
    return HTMLResponse(xml, media_type="application/xml")


__all__ = ["app", "format_time", "format_pace", "date", "datetime"]
