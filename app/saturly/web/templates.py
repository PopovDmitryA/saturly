"""Настройка шаблонов и фильтров представления."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates

from ..config import settings
from ..domain.catalog import CHALLENGE_META, GROUP_TITLES, LEVEL_TITLES, TIER_TITLES
from ..domain.common import format_pace, format_time

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def thousands(value: Any) -> str:
    """12345 -> 12 345. Узкий пробел, чтобы числа не слипались и не переносились."""
    try:
        return f"{int(value):,}".replace(",", " ")
    except (TypeError, ValueError):
        return "—"


def compact(value: Any) -> str:
    """Большие числа коротко: 114 703 681 -> 114.7M."""
    try:
        n = float(value)
    except (TypeError, ValueError):
        return "—"
    for limit, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if abs(n) >= limit:
            trimmed = n / limit
            return f"{trimmed:.1f}".rstrip("0").rstrip(".") + suffix
    return str(int(n))


def date_fmt(value: date | datetime | str | None, style: str = "medium") -> str:
    if value is None:
        return "—"
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value[:10])
        except ValueError:
            return value
    if isinstance(value, datetime):
        value = value.date()
    if style == "short":
        return value.strftime("%d %b %Y").lstrip("0")
    if style == "iso":
        return value.isoformat()
    if style == "month":
        return value.strftime("%b %Y")
    return value.strftime("%-d %B %Y")


def ago(value: date | datetime | None) -> str:
    if value is None:
        return "—"
    if isinstance(value, datetime):
        value = value.date()
    days = (date.today() - value).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 14:
        return f"{days} days ago"
    if days < 60:
        return f"{days // 7} weeks ago"
    if days < 730:
        return f"{days // 30} months ago"
    return f"{days // 365} years ago"


def plural(count: int, one: str, many: str | None = None) -> str:
    """Английская плюрализация: одна форма или другая.

    Отдельная функция, а не конкатенация в шаблоне: когда появятся другие
    языки, правила CLDR подключатся здесь, и переписывать шаблоны не придётся.
    """
    many = many or f"{one}s"
    return one if abs(count) == 1 else many


def flag_emoji(iso2: str | None) -> str:
    if not iso2 or len(iso2) != 2 or not iso2.isalpha():
        return ""
    return "".join(chr(0x1F1E6 + ord(c) - ord("a")) for c in iso2.lower())


def delta_fmt(seconds: int | None) -> str:
    if seconds is None:
        return ""
    if seconds == 0:
        return "±0"
    sign = "−" if seconds < 0 else "+"
    return f"{sign}{format_time(abs(seconds))}"


def pct(value: Any, digits: int = 1) -> str:
    try:
        return f"{float(value):.{digits}f}%"
    except (TypeError, ValueError):
        return "—"


templates.env.filters.update(
    thousands=thousands,
    compact=compact,
    time_fmt=format_time,
    pace=format_pace,
    date_fmt=date_fmt,
    ago=ago,
    plural=plural,
    flag=flag_emoji,
    delta=delta_fmt,
    pct=pct,
)

templates.env.globals.update(
    challenge_meta=CHALLENGE_META,
    group_titles=GROUP_TITLES,
    tier_titles=TIER_TITLES,
    level_titles=LEVEL_TITLES,
    site_name="saturly",
    base_url=settings.base_url,
    now=datetime.now,
    today=date.today,
)


def render(request: Request, template: str, context: dict | None = None, status_code: int = 200):
    ctx = dict(context or {})
    ctx.setdefault("user", getattr(request.state, "user", None))
    return templates.TemplateResponse(request, template, ctx, status_code=status_code)
