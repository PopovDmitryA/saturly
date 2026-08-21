"""Достижения и челленджи.

Три принципа, унаследованные от run5k.run и подтверждённые на его проде:

1. Ничего не храним. Всё считается на лету из сырых финишей, поэтому правка
   порога не требует ни миграции, ни бэкфилла.
2. У каждого челленджа три тира сложности, в каждом бронза/серебро/золото.
   Пороги монотонно растут сквозь тиры, поэтому «лучшее» достижение
   определяется однозначно.
3. Дата берётся у КАЖДОГО уровня, а не только у текущего: метрика
   пересчитывается хронологически, и фиксируется первая дата пересечения порога.

Никаких недостижимых клеток: если коллекция физически меньше золотого порога,
челлендж показывается одним тиром solo с реальным знаменателем.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date

from .common import Run

LEVELS = ("bronze", "silver", "gold")
TIER_ORDER = ("easy", "medium", "hard", "solo")

# --- Пороги ------------------------------------------------------------------
# Ключ верхнего уровня — тир сложности, значение — (бронза, серебро, золото).
# Тир solo означает «не режем на сложности» (у челленджа один набор медалей).
# Пороги для мира откалиброваны по ориентирам сообщества: Tourist = 20 локаций,
# Cowell Club = 100, рекорд по локациям — 766; клубы parkrun 25/50/100/250/500/1000.
TIERS: dict[str, dict[str, tuple[int, int, int]]] = {
    "stopwatch_bingo": {"easy": (10, 20, 30), "medium": (35, 45, 50), "hard": (54, 57, 60)},
    "position_bingo": {"easy": (15, 30, 45), "medium": (55, 70, 85), "hard": (92, 96, 100)},
    "alphabeteer": {"easy": (5, 8, 12), "medium": (15, 18, 21), "hard": (23, 24, 25)},
    "location_collector": {"easy": (3, 10, 20), "medium": (30, 50, 100), "hard": (150, 250, 500)},
    "traveller": {"easy": (2, 3, 4), "medium": (5, 7, 10), "hard": (13, 16, 20)},
    "p_index": {"easy": (3, 5, 7), "medium": (9, 12, 15), "hard": (18, 22, 26)},
    "v_index": {"easy": (2, 3, 4), "medium": (5, 6, 8), "hard": (10, 12, 15)},
    "palindrome": {"easy": (1, 3, 5), "medium": (8, 12, 18), "hard": (25, 35, 50)},
    "deja_vu": {"easy": (3, 8, 15), "medium": (25, 40, 60), "hard": (80, 110, 150)},
    "number_match": {"easy": (1, 2, 3), "medium": (5, 8, 12), "hard": (16, 22, 30)},
    "jubilee": {"easy": (1, 3, 6), "medium": (10, 16, 24), "hard": (32, 45, 60)},
    "streak": {"easy": (4, 8, 12), "medium": (20, 30, 45), "hard": (60, 85, 120)},
    "best_year": {"easy": (10, 20, 30), "medium": (35, 40, 45), "hard": (48, 50, 52)},
    "wilson_index": {"easy": (2, 4, 6), "medium": (8, 11, 14), "hard": (18, 22, 26)},
    "numerator": {"easy": (20, 50, 80), "medium": (110, 140, 170), "hard": (185, 195, 200)},
    "months": {"solo": (4, 8, 12)},
    "compass_club": {"solo": (1, 2, 4)},
    "nelson": {"solo": (1, 3, 6)},
    "fibonacci": {"solo": (3, 6, 10)},
    "primes": {"easy": (3, 8, 15), "medium": (25, 40, 60), "hard": (80, 110, 150)},
    "age_grade": {"solo": (60, 70, 80)},
    "sub_x": {"easy": (2400, 2100, 1800), "medium": (1680, 1560, 1500), "hard": (1440, 1380, 1320)},
    "all_rounder": {"solo": (3, 6, 10)},
    "volunteer_credits": {"easy": (5, 10, 25), "medium": (50, 100, 150), "hard": (250, 500, 1000)},
    "home_keeper": {"easy": (10, 25, 50), "medium": (100, 150, 250), "hard": (350, 500, 750)},
    "minute_range": {"solo": (3, 6, 10)},
    "comeback": {"solo": (1, 2, 3)},
    "groundhog": {"solo": (1, 2, 3)},
    "early_bird": {"easy": (1, 3, 5), "medium": (8, 12, 18), "hard": (25, 35, 50)},
}

# Клубы вех — не челлендж, отдельная лестница. Официальные пороги parkrun
# плюс мягкий вход на 10.
RUN_CLUBS = (10, 25, 50, 100, 250, 500, 1000)
JUNIOR_CLUBS = (11, 21, 50, 100, 250)
VOLUNTEER_CLUBS = (10, 25, 50, 100, 250, 500, 1000)
LOCATION_CLUBS = (10, 25, 50, 100, 250, 500)

# Ключевые волонтёрские роли для All-Rounder. Названия приходят из источника
# как есть, поэтому сверяем по нормализованной подстроке.
KEY_VOLUNTEER_ROLES = (
    "marshal",
    "timekeeper",
    "barcode",
    "funnel",
    "tail",
    "run director",
    "volunteer coordinator",
    "finish token",
    "results processor",
    "pre-event setup",
    "post-event close",
    "communications",
    "photographer",
    "pacer",
    "first timers",
    "car park",
    "token sort",
    "warm up",
    "sign language",
    "equipment",
)

COMPASS_WORDS = ("north", "south", "east", "west")

_FIB = {1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144, 233, 377, 610, 987, 1597, 2584}


def _is_prime(n: int) -> bool:
    if n < 2:
        return False
    if n < 4:
        return True
    if n % 2 == 0:
        return False
    i = 3
    while i * i <= n:
        if n % i == 0:
            return False
        i += 2
    return True


@dataclass(slots=True)
class EventRef:
    slug: str
    name: str
    country_code: int | None = None
    iso2: str | None = None
    series: int = 1
    lat: float | None = None
    lon: float | None = None


@dataclass(slots=True)
class AthleteContext:
    """Всё, что нужно движку достижений про одного человека."""

    athlete_id: int
    runs: list[Run]                       # отсортированы по дате по возрастанию
    volunteer_roles: dict[str, int] = field(default_factory=dict)
    volunteer_credits: int = 0
    events: dict[str, EventRef] = field(default_factory=dict)
    alphabet_total: int = 25              # сколько букв реально доступно в каталоге

    def event(self, slug: str) -> EventRef | None:
        return self.events.get(slug)


@dataclass(slots=True)
class Challenge:
    """Итог по одному челленджу для витрины."""

    code: str
    kind: str                              # coverage | counter | value
    value: int
    total: int | None
    tiers: dict[str, tuple[int, int, int]]
    level_dates: dict[str, date]           # "easy:bronze" -> дата
    best_tier: str | None
    best_level: str | None
    detail: dict = field(default_factory=dict)

    @property
    def next_target(self) -> tuple[str, str, int] | None:
        """Ближайшая непокорённая ступень: (тир, уровень, порог)."""
        for tier in TIER_ORDER:
            thresholds = self.tiers.get(tier)
            if not thresholds:
                continue
            for level, threshold in zip(LEVELS, thresholds, strict=True):
                if f"{tier}:{level}" not in self.level_dates:
                    return tier, level, threshold
        return None

    @property
    def is_complete(self) -> bool:
        return self.next_target is None

    def progress_to_next(self) -> float:
        target = self.next_target
        if target is None:
            return 1.0
        threshold = target[2]
        if threshold <= 0:
            return 1.0
        return min(1.0, max(0.0, self.value / threshold))


def _levels_from_timeline(
    timeline: Iterable[tuple[date, int]],
    tiers: dict[str, tuple[int, int, int]],
    *,
    lower_is_better: bool = False,
) -> dict[str, date]:
    """Первая дата, когда метрика пересекла каждый порог.

    Хронологический реплей: идём по забегам и фиксируем, когда значение впервые
    достигло порога. Отдельный режим для метрик «чем меньше, тем лучше» (время).
    """
    result: dict[str, date] = {}
    for when, value in timeline:
        for tier, thresholds in tiers.items():
            for level, threshold in zip(LEVELS, thresholds, strict=True):
                key = f"{tier}:{level}"
                if key in result:
                    continue
                reached = value <= threshold if lower_is_better else value >= threshold
                if reached:
                    result[key] = when
    return result


def _best(level_dates: dict[str, date], tiers: dict[str, tuple[int, int, int]]) -> tuple[str | None, str | None]:
    """Лучший взятый уровень. Пороги монотонны, поэтому обходим от сложного к лёгкому."""
    for tier in reversed(TIER_ORDER):
        if tier not in tiers:
            continue
        for level in reversed(LEVELS):
            if f"{tier}:{level}" in level_dates:
                return tier, level
    return None, None


def _shrink_tiers(
    code: str,
    total: int | None,
) -> dict[str, tuple[int, int, int]]:
    """Подгонка порогов под реальный размер коллекции.

    Если клеток меньше золотого порога, три тира не укладываются — отдаём один
    тир solo, где золото равно физически достижимому максимуму. Так на витрине
    не появляется клеток, которые невозможно закрыть.
    """
    tiers = TIERS[code]
    if total is None:
        return tiers
    hardest = max(t[2] for t in tiers.values())
    if total >= hardest:
        return tiers
    if total < 9:
        return {"solo": (max(1, total // 3), max(2, (2 * total) // 3), total)}
    ratio = total / hardest
    shrunk: dict[str, tuple[int, int, int]] = {}
    for tier, thresholds in tiers.items():
        scaled = tuple(max(1, min(total, round(t * ratio))) for t in thresholds)
        shrunk[tier] = (scaled[0], scaled[1], total if tier == max(tiers) else scaled[2])
    return shrunk


def _build(
    code: str,
    kind: str,
    timeline: list[tuple[date, int]],
    *,
    total: int | None = None,
    detail: dict | None = None,
    lower_is_better: bool = False,
    final_value: int | None = None,
) -> Challenge:
    tiers = _shrink_tiers(code, total) if kind == "coverage" else TIERS[code]
    level_dates = _levels_from_timeline(timeline, tiers, lower_is_better=lower_is_better)
    best_tier, best_level = _best(level_dates, tiers)
    value = final_value if final_value is not None else (timeline[-1][1] if timeline else 0)
    return Challenge(
        code=code,
        kind=kind,
        value=value,
        total=total,
        tiers=tiers,
        level_dates=level_dates,
        best_tier=best_tier,
        best_level=best_level,
        detail=detail or {},
    )


# --- Отдельные челленджи -----------------------------------------------------


def stopwatch_bingo(ctx: AthleteContext) -> Challenge:
    """Все 60 значений секунд в финишном времени. Минуты не важны.

    Самый инклюзивный челлендж: не зависит от скорости вообще. Матожидание
    закрытия — около 225 финишей (задача о собирателе купонов).
    """
    seen: set[int] = set()
    timeline: list[tuple[date, int]] = []
    first_seen: dict[int, tuple[date, str]] = {}
    for run in ctx.runs:
        sec = run.finish_time_sec % 60
        if sec not in seen:
            seen.add(sec)
            first_seen[sec] = (run.run_date, run.slug)
        timeline.append((run.run_date, len(seen)))
    detail = {
        "cells": [
            {"n": n, "done": n in seen, "date": first_seen.get(n, (None, None))[0], "slug": first_seen.get(n, (None, None))[1]}
            for n in range(60)
        ],
        "missing": sorted(set(range(60)) - seen),
    }
    return _build("stopwatch_bingo", "coverage", timeline, total=60, detail=detail, final_value=len(seen))


def position_bingo(ctx: AthleteContext) -> Challenge:
    """Позиции 0–99: место N закрывает клетку N mod 100 (118-е закрывает 18)."""
    seen: set[int] = set()
    timeline: list[tuple[date, int]] = []
    first_seen: dict[int, tuple[date, int]] = {}
    for run in ctx.runs:
        if run.position is None:
            timeline.append((run.run_date, len(seen)))
            continue
        cell = run.position % 100
        if cell not in seen:
            seen.add(cell)
            first_seen[cell] = (run.run_date, run.position)
        timeline.append((run.run_date, len(seen)))
    detail = {
        "cells": [
            {"n": n, "done": n in seen, "date": first_seen.get(n, (None, None))[0], "position": first_seen.get(n, (None, None))[1]}
            for n in range(100)
        ],
        "missing": sorted(set(range(100)) - seen),
    }
    return _build("position_bingo", "coverage", timeline, total=100, detail=detail, final_value=len(seen))


def alphabeteer(ctx: AthleteContext) -> Challenge:
    """Локации на каждую букву алфавита. X исключается — таких площадок нет."""
    letters: set[str] = set()
    timeline: list[tuple[date, int]] = []
    first_seen: dict[str, tuple[date, str]] = {}
    for run in ctx.runs:
        ev = ctx.event(run.slug)
        name = (ev.name if ev else run.event_name) or ""
        letter = name.strip()[:1].upper()
        if letter.isalpha() and letter != "X":
            if letter not in letters:
                letters.add(letter)
                first_seen[letter] = (run.run_date, run.slug)
        timeline.append((run.run_date, len(letters)))
    alphabet = [c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if c != "X"]
    detail = {
        "cells": [
            {"letter": c, "done": c in letters, "date": first_seen.get(c, (None, None))[0], "slug": first_seen.get(c, (None, None))[1]}
            for c in alphabet
        ],
        "missing": [c for c in alphabet if c not in letters],
    }
    return _build("alphabeteer", "coverage", timeline, total=ctx.alphabet_total, detail=detail, final_value=len(letters))


def location_collector(ctx: AthleteContext) -> Challenge:
    """Число разных локаций. Бронза ≈ Tourist (20), серебро ≈ Cowell Club (100)."""
    seen: set[str] = set()
    timeline: list[tuple[date, int]] = []
    for run in ctx.runs:
        seen.add(run.slug)
        timeline.append((run.run_date, len(seen)))
    return _build("location_collector", "value", timeline, detail={"events": sorted(seen)}, final_value=len(seen))


def traveller(ctx: AthleteContext) -> Challenge:
    """Число стран, где были финиши."""
    seen: set[str] = set()
    timeline: list[tuple[date, int]] = []
    first_seen: dict[str, date] = {}
    for run in ctx.runs:
        ev = ctx.event(run.slug)
        iso2 = (ev.iso2 if ev else run.iso2) or None
        if iso2:
            if iso2 not in seen:
                seen.add(iso2)
                first_seen[iso2] = run.run_date
        timeline.append((run.run_date, len(seen)))
    detail = {"countries": sorted(seen), "first_seen": dict(first_seen)}
    return _build("traveller", "value", timeline, detail=detail, final_value=len(seen))


def p_index(ctx: AthleteContext) -> Challenge:
    """Максимальное P: P локаций посещены не менее P раз каждая.

    Индекс туризма с глубиной: и чистый домосед, и чистый «однопроходец»
    получают низкое значение — нужен баланс.
    """
    counts: dict[str, int] = {}
    timeline: list[tuple[date, int]] = []
    current = 0
    for run in ctx.runs:
        counts[run.slug] = counts.get(run.slug, 0) + 1
        # P растёт максимум на 1 за забег, поэтому проверяем только следующий шаг.
        if sum(1 for c in counts.values() if c >= current + 1) >= current + 1:
            current += 1
        timeline.append((run.run_date, current))
    top = sorted(counts.items(), key=lambda kv: -kv[1])[:40]
    # Сколько финишей осталось до следующего значения индекса.
    need = current + 1
    deficit = sum(max(0, need - c) for _, c in sorted(counts.items(), key=lambda kv: -kv[1])[:need])
    deficit += max(0, need - len(counts)) * need
    detail = {"top": top, "to_next": deficit}
    return _build("p_index", "value", timeline, detail=detail, final_value=current)


def v_index(ctx: AthleteContext) -> Challenge:
    """Максимальное V: V разных ролей выполнены не менее V раз каждая.

    Дат волонтёрств в источнике нет — только роль и счётчик, поэтому у уровней
    этого челленджа нет дат взятия.
    """
    counts = sorted(ctx.volunteer_roles.values(), reverse=True)
    value = 0
    for i, c in enumerate(counts, start=1):
        if c >= i:
            value = i
        else:
            break
    tiers = TIERS["v_index"]
    level_dates: dict[str, date] = {}
    best_tier = best_level = None
    for tier in TIER_ORDER:
        if tier not in tiers:
            continue
        for level, threshold in zip(LEVELS, tiers[tier], strict=True):
            if value >= threshold:
                best_tier, best_level = tier, level
    detail = {"roles": sorted(ctx.volunteer_roles.items(), key=lambda kv: -kv[1])}
    return Challenge(
        code="v_index",
        kind="value",
        value=value,
        total=None,
        tiers=tiers,
        level_dates=level_dates,
        best_tier=best_tier,
        best_level=best_level,
        detail=detail,
    )


def all_rounder(ctx: AthleteContext) -> Challenge:
    """Сколько ключевых волонтёрских ролей закрыто хотя бы раз."""
    normalized = {r.lower() for r in ctx.volunteer_roles}
    done = [role for role in KEY_VOLUNTEER_ROLES if any(role in n for n in normalized)]
    value = len(done)
    tiers = TIERS["all_rounder"]
    best_tier = best_level = None
    for tier in TIER_ORDER:
        if tier not in tiers:
            continue
        for level, threshold in zip(LEVELS, tiers[tier], strict=True):
            if value >= threshold:
                best_tier, best_level = tier, level
    detail = {
        "roles": [{"role": r, "done": r in done} for r in KEY_VOLUNTEER_ROLES],
        "missing": [r for r in KEY_VOLUNTEER_ROLES if r not in done],
    }
    return Challenge(
        code="all_rounder",
        kind="coverage",
        value=value,
        total=len(KEY_VOLUNTEER_ROLES),
        tiers=tiers,
        level_dates={},
        best_tier=best_tier,
        best_level=best_level,
        detail=detail,
    )


def palindrome(ctx: AthleteContext) -> Challenge:
    """Финишное время-палиндром: 25:52, 31:13."""
    hits: list[dict] = []
    timeline: list[tuple[date, int]] = []
    for run in ctx.runs:
        mm, ss = divmod(run.finish_time_sec, 60)
        text = f"{mm}{ss:02d}"
        if len(text) >= 3 and text == text[::-1]:
            hits.append({"date": run.run_date, "slug": run.slug, "time": run.finish_time_sec})
        timeline.append((run.run_date, len(hits)))
    return _build("palindrome", "counter", timeline, detail={"hits": hits[-30:]}, final_value=len(hits))


def deja_vu(ctx: AthleteContext) -> Challenge:
    """Повтор уже случавшегося у тебя финишного времени."""
    seen: dict[int, tuple[date, str]] = {}
    hits: list[dict] = []
    timeline: list[tuple[date, int]] = []
    for run in ctx.runs:
        t = run.finish_time_sec
        if t in seen:
            prev_date, prev_slug = seen[t]
            hits.append(
                {
                    "time": t,
                    "first_date": prev_date,
                    "first_slug": prev_slug,
                    "date": run.run_date,
                    "slug": run.slug,
                }
            )
        else:
            seen[t] = (run.run_date, run.slug)
        timeline.append((run.run_date, len(hits)))
    return _build("deja_vu", "counter", timeline, detail={"hits": hits[-30:]}, final_value=len(hits))


def number_match(ctx: AthleteContext) -> Challenge:
    """Номер старта совпал с порядковым номером твоей пробежки."""
    hits: list[dict] = []
    timeline: list[tuple[date, int]] = []
    for i, run in enumerate(ctx.runs, start=1):
        if run.run_number is not None and run.run_number == i:
            hits.append({"date": run.run_date, "slug": run.slug, "n": i})
        timeline.append((run.run_date, len(hits)))
    return _build("number_match", "counter", timeline, detail={"hits": hits}, final_value=len(hits))


def jubilee(ctx: AthleteContext) -> Challenge:
    """Финиш на старте с круглым номером: 50, 100, 150…"""
    hits: list[dict] = []
    timeline: list[tuple[date, int]] = []
    for run in ctx.runs:
        if run.run_number and run.run_number % 50 == 0:
            hits.append({"date": run.run_date, "slug": run.slug, "n": run.run_number})
        timeline.append((run.run_date, len(hits)))
    return _build("jubilee", "counter", timeline, detail={"hits": hits[-30:]}, final_value=len(hits))


def numerator(ctx: AthleteContext) -> Challenge:
    """Номера стартов 1–200: клетка N закрывается стартом с этим номером в любой точке мира."""
    seen: dict[int, tuple[date, str]] = {}
    timeline: list[tuple[date, int]] = []
    for run in ctx.runs:
        n = run.run_number
        if n and 1 <= n <= 200 and n not in seen:
            seen[n] = (run.run_date, run.slug)
        timeline.append((run.run_date, len(seen)))
    detail = {
        "cells": [
            {"n": n, "done": n in seen, "date": seen.get(n, (None, None))[0], "slug": seen.get(n, (None, None))[1]}
            for n in range(1, 201)
        ]
    }
    return _build("numerator", "coverage", timeline, total=200, detail=detail, final_value=len(seen))


def wilson_index(ctx: AthleteContext) -> Challenge:
    """Максимальное N: посещены старты с номерами 1, 2, …, N.

    Считаем обе вариации: классическую (цепочка обязана начинаться с №1) и
    плавающую (самая длинная цепочка подряд идущих номеров с любого места).
    """
    numbers = {r.run_number for r in ctx.runs if r.run_number}
    timeline: list[tuple[date, int]] = []
    acc: set[int] = set()
    current = 0
    for run in ctx.runs:
        if run.run_number:
            acc.add(run.run_number)
        while current + 1 in acc:
            current += 1
        timeline.append((run.run_date, current))
    # Плавающая вариация — по финальному набору.
    floating = 0
    if numbers:
        best = run_len = 0
        prev = None
        for n in sorted(numbers):
            run_len = run_len + 1 if prev is not None and n == prev + 1 else 1
            best = max(best, run_len)
            prev = n
        floating = best
    detail = {"classic": current, "floating": floating, "missing_next": current + 1}
    return _build("wilson_index", "value", timeline, detail=detail, final_value=current)


def streak(ctx: AthleteContext) -> Challenge:
    """Максимальная серия подряд идущих суббот с финишем."""
    dates = sorted({r.run_date for r in ctx.runs})
    timeline: list[tuple[date, int]] = []
    best = 0
    current = 0
    prev: date | None = None
    for d in dates:
        if prev is not None and (d - prev).days == 7:
            current += 1
        else:
            current = 1
        best = max(best, current)
        prev = d
        timeline.append((d, best))
    detail = {"best": best, "current": current, "last_date": prev}
    return _build("streak", "value", timeline, detail=detail, final_value=best)


def best_year(ctx: AthleteContext) -> Challenge:
    """Лучший календарный год по числу финишей."""
    per_year: dict[int, int] = {}
    timeline: list[tuple[date, int]] = []
    best = 0
    for run in ctx.runs:
        y = run.run_date.year
        per_year[y] = per_year.get(y, 0) + 1
        best = max(best, per_year[y])
        timeline.append((run.run_date, best))
    detail = {"per_year": dict(sorted(per_year.items()))}
    return _build("best_year", "value", timeline, detail=detail, final_value=best)


def months_collection(ctx: AthleteContext) -> Challenge:
    """Финиш в каждом из 12 месяцев (за всю историю)."""
    seen: set[int] = set()
    timeline: list[tuple[date, int]] = []
    first: dict[int, date] = {}
    for run in ctx.runs:
        m = run.run_date.month
        if m not in seen:
            seen.add(m)
            first[m] = run.run_date
        timeline.append((run.run_date, len(seen)))
    detail = {"cells": [{"month": m, "done": m in seen, "date": first.get(m)} for m in range(1, 13)]}
    return _build("months", "coverage", timeline, total=12, detail=detail, final_value=len(seen))


def compass_club(ctx: AthleteContext) -> Challenge:
    """Локации со всеми четырьмя сторонами света в названии."""
    seen: dict[str, tuple[date, str]] = {}
    timeline: list[tuple[date, int]] = []
    for run in ctx.runs:
        ev = ctx.event(run.slug)
        name = ((ev.name if ev else run.event_name) or "").lower()
        for word in COMPASS_WORDS:
            if word in name and word not in seen:
                seen[word] = (run.run_date, run.slug)
        timeline.append((run.run_date, len(seen)))
    detail = {
        "cells": [
            {"word": w, "done": w in seen, "date": seen.get(w, (None, None))[0], "slug": seen.get(w, (None, None))[1]}
            for w in COMPASS_WORDS
        ]
    }
    return _build("compass_club", "coverage", timeline, total=4, detail=detail, final_value=len(seen))


def nelson(ctx: AthleteContext) -> Challenge:
    """Старты с номерами, кратными 111.

    Считаем строго ретроспективно и не анонсируем будущие даты: в 2023 году
    parkrun просил убрать челленджи, гоняющие людей на конкретный старт.
    """
    hits: list[dict] = []
    timeline: list[tuple[date, int]] = []
    for run in ctx.runs:
        if run.run_number and run.run_number % 111 == 0:
            hits.append({"date": run.run_date, "slug": run.slug, "n": run.run_number})
        timeline.append((run.run_date, len(hits)))
    return _build("nelson", "counter", timeline, detail={"hits": hits}, final_value=len(hits))


def fibonacci(ctx: AthleteContext) -> Challenge:
    """Старты с номерами из ряда Фибоначчи. Тоже только ретроспективно."""
    seen: dict[int, tuple[date, str]] = {}
    timeline: list[tuple[date, int]] = []
    for run in ctx.runs:
        n = run.run_number
        if n and n in _FIB and n not in seen:
            seen[n] = (run.run_date, run.slug)
        timeline.append((run.run_date, len(seen)))
    detail = {
        "cells": [
            {"n": n, "done": n in seen, "date": seen.get(n, (None, None))[0]}
            for n in sorted(_FIB)
            if n <= 2584
        ]
    }
    return _build("fibonacci", "coverage", timeline, total=len(_FIB), detail=detail, final_value=len(seen))


def primes(ctx: AthleteContext) -> Challenge:
    """Финиши на стартах с простыми номерами."""
    hits = 0
    timeline: list[tuple[date, int]] = []
    for run in ctx.runs:
        if run.run_number and _is_prime(run.run_number):
            hits += 1
        timeline.append((run.run_date, hits))
    share = round(hits / len(ctx.runs) * 100, 1) if ctx.runs else 0.0
    return _build("primes", "counter", timeline, detail={"share": share}, final_value=hits)


def age_grade_club(ctx: AthleteContext) -> Challenge:
    """Лучший возрастной рейтинг: 60 / 70 / 80 %.

    Age grade публикует сам источник результатов, подделать его нельзя —
    поэтому это честная метрика, уравнивающая возрасты.
    """
    best = 0.0
    timeline: list[tuple[date, int]] = []
    best_run: dict | None = None
    for run in ctx.runs:
        if run.age_grade and run.age_grade > best:
            best = run.age_grade
            best_run = {"date": run.run_date, "slug": run.slug, "age_grade": run.age_grade, "time": run.finish_time_sec}
        timeline.append((run.run_date, int(best)))
    return _build("age_grade", "value", timeline, detail={"best_run": best_run, "best": best}, final_value=int(best))


def sub_x_club(ctx: AthleteContext) -> Challenge:
    """Клубы скорости: первое время, пробившее порог (40/35/30/28/26/25/24/23/22 мин)."""
    best: int | None = None
    timeline: list[tuple[date, int]] = []
    best_run: dict | None = None
    for run in ctx.runs:
        if run.is_junior:
            continue
        if best is None or run.finish_time_sec < best:
            best = run.finish_time_sec
            best_run = {"date": run.run_date, "slug": run.slug, "time": run.finish_time_sec}
        if best is not None:
            timeline.append((run.run_date, best))
    value = best if best is not None else 10**6
    ch = _build("sub_x", "value", timeline, detail={"best_run": best_run}, lower_is_better=True, final_value=value)
    return ch


def home_keeper(ctx: AthleteContext) -> Challenge:
    """Финиши на домашней локации — «хранитель домашнего парка»."""
    counts: dict[str, int] = {}
    timeline: list[tuple[date, int]] = []
    best = 0
    for run in ctx.runs:
        counts[run.slug] = counts.get(run.slug, 0) + 1
        best = max(best, counts[run.slug])
        timeline.append((run.run_date, best))
    home = max(counts.items(), key=lambda kv: kv[1])[0] if counts else None
    away = len(ctx.runs) - (counts.get(home, 0) if home else 0)
    share = round(away / len(ctx.runs) * 100, 1) if ctx.runs else 0.0
    detail = {"home": home, "home_runs": counts.get(home, 0) if home else 0, "away_share": share}
    return _build("home_keeper", "value", timeline, detail=detail, final_value=best)


def minute_range(ctx: AthleteContext) -> Challenge:
    """Размах собственного диапазона в минутных корзинах.

    Сознательно не фиксированная сетка «19:xx…45:xx»: у неё большинство клеток
    физически недостижимо. Здесь рамка растёт в обе стороны — и быстрый забег,
    и прогулка с ребёнком одинаково расширяют коллекцию.
    """
    buckets: set[int] = set()
    timeline: list[tuple[date, int]] = []
    for run in ctx.runs:
        if run.is_junior:
            continue
        buckets.add(run.finish_time_sec // 60)
        timeline.append((run.run_date, len(buckets)))
    lo = min(buckets) if buckets else None
    hi = max(buckets) if buckets else None
    detail = {"low": lo, "high": hi, "buckets": sorted(buckets)}
    return _build("minute_range", "value", timeline, detail=detail, final_value=len(buckets))


def comeback(ctx: AthleteContext) -> Challenge:
    """Возвращение после долгого перерыва: полгода / год / два года."""
    hits: list[dict] = []
    timeline: list[tuple[date, int]] = []
    prev: date | None = None
    for run in ctx.runs:
        if prev is not None:
            gap = (run.run_date - prev).days
            if gap >= 180:
                hits.append({"date": run.run_date, "slug": run.slug, "gap_days": gap})
        prev = run.run_date
        timeline.append((run.run_date, len(hits)))
    longest = max((h["gap_days"] for h in hits), default=0)
    return _build("comeback", "counter", timeline, detail={"hits": hits[-10:], "longest_gap": longest}, final_value=len(hits))


def groundhog(ctx: AthleteContext) -> Challenge:
    """Два одинаковых времени подряд на одной и той же локации.

    Одно из самых редких достижений сообщества — спланировать почти невозможно.
    """
    last_at_event: dict[str, int] = {}
    hits: list[dict] = []
    timeline: list[tuple[date, int]] = []
    for run in ctx.runs:
        prev = last_at_event.get(run.slug)
        if prev is not None and prev == run.finish_time_sec:
            hits.append({"date": run.run_date, "slug": run.slug, "time": run.finish_time_sec})
        last_at_event[run.slug] = run.finish_time_sec
        timeline.append((run.run_date, len(hits)))
    return _build("groundhog", "counter", timeline, detail={"hits": hits}, final_value=len(hits))


def early_bird(ctx: AthleteContext) -> Challenge:
    """Финиши на молодых стартах — в первые 25 запусков локации."""
    hits: list[dict] = []
    timeline: list[tuple[date, int]] = []
    for run in ctx.runs:
        if run.run_number and run.run_number <= 25:
            hits.append({"date": run.run_date, "slug": run.slug, "n": run.run_number})
        timeline.append((run.run_date, len(hits)))
    return _build("early_bird", "counter", timeline, detail={"hits": hits[-20:]}, final_value=len(hits))


def volunteer_credits(ctx: AthleteContext) -> Challenge:
    """Волонтёрские смены. Берём готовый общий счётчик: суммировать роли нельзя —
    одна смена даёт кредит нескольким ролям сразу."""
    value = ctx.volunteer_credits
    tiers = TIERS["volunteer_credits"]
    best_tier = best_level = None
    for tier in TIER_ORDER:
        if tier not in tiers:
            continue
        for level, threshold in zip(LEVELS, tiers[tier], strict=True):
            if value >= threshold:
                best_tier, best_level = tier, level
    return Challenge(
        code="volunteer_credits",
        kind="value",
        value=value,
        total=None,
        tiers=tiers,
        level_dates={},
        best_tier=best_tier,
        best_level=best_level,
        detail={"roles": sorted(ctx.volunteer_roles.items(), key=lambda kv: -kv[1])},
    )


ALL_CHALLENGES: dict[str, Callable[[AthleteContext], Challenge]] = {
    "stopwatch_bingo": stopwatch_bingo,
    "position_bingo": position_bingo,
    "alphabeteer": alphabeteer,
    "location_collector": location_collector,
    "traveller": traveller,
    "p_index": p_index,
    "v_index": v_index,
    "all_rounder": all_rounder,
    "palindrome": palindrome,
    "deja_vu": deja_vu,
    "number_match": number_match,
    "jubilee": jubilee,
    "numerator": numerator,
    "wilson_index": wilson_index,
    "streak": streak,
    "best_year": best_year,
    "months": months_collection,
    "compass_club": compass_club,
    "nelson": nelson,
    "fibonacci": fibonacci,
    "primes": primes,
    "age_grade": age_grade_club,
    "sub_x": sub_x_club,
    "home_keeper": home_keeper,
    "minute_range": minute_range,
    "comeback": comeback,
    "groundhog": groundhog,
    "early_bird": early_bird,
    "volunteer_credits": volunteer_credits,
}

# Порядок вывода на витрине: сначала массовые и понятные, потом редкие.
SHOWCASE_ORDER = (
    "location_collector",
    "stopwatch_bingo",
    "p_index",
    "traveller",
    "alphabeteer",
    "streak",
    "age_grade",
    "sub_x",
    "position_bingo",
    "volunteer_credits",
    "v_index",
    "all_rounder",
    "wilson_index",
    "numerator",
    "best_year",
    "months",
    "home_keeper",
    "minute_range",
    "palindrome",
    "deja_vu",
    "jubilee",
    "number_match",
    "primes",
    "fibonacci",
    "nelson",
    "compass_club",
    "early_bird",
    "comeback",
    "groundhog",
)


def compute_all(ctx: AthleteContext, codes: Iterable[str] | None = None) -> dict[str, Challenge]:
    """Посчитать челленджи. Один проход по забегам на каждый — история короткая."""
    wanted = list(codes) if codes else list(SHOWCASE_ORDER)
    result: dict[str, Challenge] = {}
    for code in wanted:
        fn = ALL_CHALLENGES.get(code)
        if fn is None:
            continue
        try:
            result[code] = fn(ctx)
        except Exception:  # челлендж не должен ронять страницу профиля
            continue
    return result


def clubs_progress(total: int, thresholds: Iterable[int]) -> dict:
    """Прогресс по лестнице клубов: достигнутое и следующая ступень."""
    reached = [t for t in thresholds if total >= t]
    remaining = [t for t in thresholds if total < t]
    nxt = remaining[0] if remaining else None
    return {
        "reached": reached,
        "current": reached[-1] if reached else None,
        "next": nxt,
        "to_next": (nxt - total) if nxt else None,
        "progress": (total / nxt) if nxt else 1.0,
    }
