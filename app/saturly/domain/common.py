"""Базовые правила предметной области: время, возрастные группы, пол.

Держим их в одном месте — на них опираются и рейтинги, и достижения, и ETL.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

# Возрастная категория выглядит как SM30-34, VW55-59, JM11-14, SW18-19.
# Первая буква — стадия (S senior, V veteran, J junior), вторая — пол (M/W).
_AGE_CATEGORY_RE = re.compile(r"^(?P<stage>[SVJ])(?P<sex>[MW])(?P<band>[\d\-+]*)$")


def gender_from_age_category(age_category: str | None) -> str | None:
    """Пол из возрастной категории. None, если категории нет или она нераспознана.

    Важно: гендерные разрезы строим только по этому полю. Если категории нет,
    участник не попадает ни в мужской, ни в женский зачёт — иначе получаются
    фантомные «первые места среди мужчин» (грабли run5k.run).
    """
    if not age_category:
        return None
    m = _AGE_CATEGORY_RE.match(age_category.strip())
    if not m:
        return None
    return m.group("sex")


def age_band(age_category: str | None) -> str | None:
    """Возрастной диапазон без пола и стадии: SM30-34 -> 30-34."""
    if not age_category:
        return None
    m = _AGE_CATEGORY_RE.match(age_category.strip())
    if not m:
        return None
    return m.group("band") or None


def is_junior_category(age_category: str | None) -> bool:
    return bool(age_category) and age_category.strip().startswith("J")


def parse_age_grade(value: str | float | None) -> float | None:
    """'54.50%' -> 54.5. Пустое и мусорное -> None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = value.strip().rstrip("%")
    if not text:
        return None
    try:
        result = float(text)
    except ValueError:
        return None
    # Отсекаем заведомо невозможное: age grade выше 100% встречается у мировых
    # рекордсменов, но 200%+ — это ошибка разбора.
    if result <= 0 or result > 150:
        return None
    return result


def format_time(seconds: int | None) -> str:
    """Секунды -> 24:07 или 1:02:15."""
    if seconds is None or seconds < 0:
        return "—"
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def format_pace(seconds: int | None, distance_km: float = 5.0) -> str:
    """Темп на километр."""
    if not seconds or seconds <= 0:
        return "—"
    per_km = int(round(seconds / distance_km))
    minutes, secs = divmod(per_km, 60)
    return f"{minutes}:{secs:02d}"


def parse_time_to_seconds(text: str) -> int | None:
    """'24:07' или '1:02:15' -> секунды."""
    parts = text.strip().split(":")
    if not all(p.isdigit() for p in parts):
        return None
    try:
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except ValueError:
        return None
    return None


@dataclass(frozen=True, slots=True)
class Run:
    """Один финиш. Плоская структура — по ней считается вся личная статистика."""

    slug: str
    event_name: str
    run_date: date
    run_number: int | None
    position: int | None
    finish_time_sec: int
    age_grade: float | None
    series: int = 1
    country_code: int | None = None
    iso2: str | None = None

    @property
    def is_junior(self) -> bool:
        return self.series == 2

    @property
    def distance_km(self) -> float:
        return 2.0 if self.is_junior else 5.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Расстояние по большому кругу, км."""
    from math import asin, cos, radians, sin, sqrt

    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 6371.0088 * 2 * asin(sqrt(a))
