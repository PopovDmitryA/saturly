"""Витринные описания челленджей: заголовки, подписи, единицы, иконки.

Тексты интерфейса — английские: продукт международный. Комментарии в коде
русские, как в остальных проектах автора.

Названия по возможности совпадают со словарём сообщества (Cowell Club, Wilson
index, p-index, Alphabeteer, Stopwatch Bingo) — их знают наизусть, придумывать
свои синонимы значит терять узнаваемость.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ChallengeMeta:
    code: str
    title: str
    tagline: str            # одна строка для карточки
    description: str        # объяснение правила
    unit: str               # что считаем: "locations", "cells"…
    icon: str
    group: str              # running | touring | volunteering | curiosities
    format: str = "number"  # number | time | percent


CHALLENGE_META: dict[str, ChallengeMeta] = {
    "location_collector": ChallengeMeta(
        code="location_collector",
        title="Location Collector",
        tagline="Different events you have finished",
        description=(
            "Every new event counts once. Twenty locations makes you a tourist; "
            "one hundred puts you in Cowell Club territory."
        ),
        unit="locations",
        icon="pin",
        group="touring",
    ),
    "stopwatch_bingo": ChallengeMeta(
        code="stopwatch_bingo",
        title="Stopwatch Bingo",
        tagline="Collect all 60 finishing seconds",
        description=(
            "Only the seconds of your finish time matter — 24:07 fills square 07. "
            "Speed is irrelevant, which makes this the most inclusive collection there is. "
            "Expect roughly 225 runs to fill the card."
        ),
        unit="seconds",
        icon="stopwatch",
        group="curiosities",
    ),
    "p_index": ChallengeMeta(
        code="p_index",
        title="p-index",
        tagline="P locations visited at least P times each",
        description=(
            "Rewards breadth with depth: visiting fifty events once leaves you at 1, "
            "and running one event five hundred times does too."
        ),
        unit="index",
        icon="layers",
        group="touring",
    ),
    "traveller": ChallengeMeta(
        code="traveller",
        title="Traveller",
        tagline="Countries where you have finished",
        description="One flag for every country you have run in.",
        unit="countries",
        icon="globe",
        group="touring",
    ),
    "alphabeteer": ChallengeMeta(
        code="alphabeteer",
        title="Alphabeteer",
        tagline="An event for every letter of the alphabet",
        description=(
            "First letter of the event name fills the square. X is excluded — "
            "no event has ever started with it."
        ),
        unit="letters",
        icon="alphabet",
        group="touring",
    ),
    "streak": ChallengeMeta(
        code="streak",
        title="Streak",
        tagline="Longest run of consecutive Saturdays",
        description="Consecutive weeks with a finish. One missed Saturday resets the count.",
        unit="weeks",
        icon="flame",
        group="running",
    ),
    "age_grade": ChallengeMeta(
        code="age_grade",
        title="Age Grade Club",
        tagline="Your best age-graded score",
        description=(
            "Age grading compares your time to the world best for your age and gender, "
            "so a 70-year-old and a 25-year-old can be measured on the same scale."
        ),
        unit="%",
        icon="medal",
        group="running",
        format="percent",
    ),
    "sub_x": ChallengeMeta(
        code="sub_x",
        title="Speed Clubs",
        tagline="Breaking the round-number barriers",
        description="Sub-40, sub-30, sub-25, sub-22 — each barrier joined the day you first broke it.",
        unit="time",
        icon="bolt",
        group="running",
        format="time",
    ),
    "position_bingo": ChallengeMeta(
        code="position_bingo",
        title="Position Bingo",
        tagline="Collect finishing positions 0–99",
        description="Position N fills square N mod 100, so finishing 118th fills square 18.",
        unit="squares",
        icon="grid",
        group="curiosities",
    ),
    "volunteer_credits": ChallengeMeta(
        code="volunteer_credits",
        title="Volunteer",
        tagline="Shifts you have volunteered",
        description="Every shift counts once, whatever roles you covered on the day.",
        unit="credits",
        icon="hands",
        group="volunteering",
    ),
    "v_index": ChallengeMeta(
        code="v_index",
        title="v-index",
        tagline="V roles performed at least V times each",
        description="The volunteering twin of the p-index: rewards range, not repetition of one favourite job.",
        unit="index",
        icon="layers",
        group="volunteering",
    ),
    "all_rounder": ChallengeMeta(
        code="all_rounder",
        title="All-Rounder",
        tagline="Try every job on the roster",
        description="One tick for each core volunteer role you have done at least once.",
        unit="roles",
        icon="check",
        group="volunteering",
    ),
    "wilson_index": ChallengeMeta(
        code="wilson_index",
        title="Wilson Index",
        tagline="Event numbers 1, 2, 3 … N in an unbroken chain",
        description=(
            "The classic index counts upward from event number 1. "
            "The floating variant takes your longest consecutive chain wherever it starts."
        ),
        unit="index",
        icon="chain",
        group="touring",
    ),
    "numerator": ChallengeMeta(
        code="numerator",
        title="Numerator",
        tagline="Collect event numbers 1 to 200",
        description="Any event anywhere in the world fills the square for its number.",
        unit="numbers",
        icon="hash",
        group="curiosities",
    ),
    "best_year": ChallengeMeta(
        code="best_year",
        title="Best Year",
        tagline="Most finishes in a single calendar year",
        description="Your busiest year, not your lifetime total.",
        unit="runs",
        icon="calendar",
        group="running",
    ),
    "months": ChallengeMeta(
        code="months",
        title="Twelve Months",
        tagline="Finish in every month of the year",
        description="January to December, across your whole history.",
        unit="months",
        icon="calendar",
        group="running",
    ),
    "home_keeper": ChallengeMeta(
        code="home_keeper",
        title="Home Keeper",
        tagline="Finishes at your home event",
        description=(
            "Being a regular is its own achievement. This is the counterpart to touring, "
            "not its lesser version."
        ),
        unit="runs",
        icon="home",
        group="running",
    ),
    "minute_range": ChallengeMeta(
        code="minute_range",
        title="Minute Range",
        tagline="How wide is your span of finishing minutes",
        description=(
            "Each whole minute you have ever finished in counts once. "
            "A fast day widens the range downward, walking with a child widens it upward — "
            "both are worth the same here."
        ),
        unit="minutes",
        icon="range",
        group="curiosities",
    ),
    "palindrome": ChallengeMeta(
        code="palindrome",
        title="Palindrome",
        tagline="Finish times that read the same backwards",
        description="25:52, 31:13, 24:42 — pure luck, entirely uncontrollable.",
        unit="times",
        icon="mirror",
        group="curiosities",
    ),
    "deja_vu": ChallengeMeta(
        code="deja_vu",
        title="Déjà Vu",
        tagline="Repeating a finish time you have run before",
        description="Same time to the second, any two events.",
        unit="repeats",
        icon="repeat",
        group="curiosities",
    ),
    "jubilee": ChallengeMeta(
        code="jubilee",
        title="Jubilee",
        tagline="Finishing at a milestone edition of an event",
        description="Event number 50, 100, 150 and every round hundred after.",
        unit="editions",
        icon="cake",
        group="curiosities",
    ),
    "number_match": ChallengeMeta(
        code="number_match",
        title="Number Match",
        tagline="Your Nth run at event number N",
        description="Your 47th finish happening to fall on the 47th edition of an event.",
        unit="matches",
        icon="target",
        group="curiosities",
    ),
    "primes": ChallengeMeta(
        code="primes",
        title="Primes",
        tagline="Finishes at prime-numbered editions",
        description="Editions 2, 3, 5, 7, 11 and onward.",
        unit="finishes",
        icon="hash",
        group="curiosities",
    ),
    "fibonacci": ChallengeMeta(
        code="fibonacci",
        title="Fibonacci",
        tagline="Editions from the Fibonacci sequence",
        description=(
            "1, 2, 3, 5, 8, 13, 21, 34 … the higher numbers get rarer and rarer, "
            "which is what makes the late ones collectable."
        ),
        unit="editions",
        icon="spiral",
        group="curiosities",
    ),
    "nelson": ChallengeMeta(
        code="nelson",
        title="Nelson",
        tagline="Editions that are multiples of 111",
        description="111, 222, 333 and so on. Counted from your history only.",
        unit="editions",
        icon="hash",
        group="curiosities",
    ),
    "compass_club": ChallengeMeta(
        code="compass_club",
        title="Compass Club",
        tagline="North, South, East and West in event names",
        description="Collect all four points of the compass from the names of events you have run.",
        unit="directions",
        icon="compass",
        group="touring",
    ),
    "early_bird": ChallengeMeta(
        code="early_bird",
        title="Early Bird",
        tagline="Running an event in its first 25 editions",
        description=(
            "Support for new events when they are at their most fragile. "
            "Counted retrospectively from your history."
        ),
        unit="events",
        icon="sunrise",
        group="touring",
    ),
    "comeback": ChallengeMeta(
        code="comeback",
        title="Comeback",
        tagline="Returning after a long break",
        description=(
            "Six months, a year, two years away — and then a finish line again. "
            "This one rewards coming back, not speed or streaks."
        ),
        unit="returns",
        icon="return",
        group="running",
    ),
    "groundhog": ChallengeMeta(
        code="groundhog",
        title="Groundhog Day",
        tagline="Identical time on consecutive visits to one event",
        description=(
            "Two visits in a row to the same event, finishing on exactly the same second. "
            "Almost impossible to plan — one of the rarest things in the data."
        ),
        unit="repeats",
        icon="clock",
        group="curiosities",
    ),
}

GROUP_TITLES = {
    "running": "Running",
    "touring": "Touring",
    "volunteering": "Volunteering",
    "curiosities": "Curiosities",
}

TIER_TITLES = {
    "easy": "Starter",
    "medium": "Regular",
    "hard": "Veteran",
    "solo": "All levels",
}

LEVEL_TITLES = {"bronze": "Bronze", "silver": "Silver", "gold": "Gold"}

# Титулы, которые сообщество использует само — показываем их рядом с медалью,
# чтобы достижение опознавалось с первого взгляда.
CLUB_TITLES = {
    ("location_collector", 20): "Tourist",
    ("location_collector", 100): "Cowell Club",
    ("location_collector", 250): "Quarter Millennium",
    ("home_keeper", 100): "Single-Ton",
    ("home_keeper", 250): "Double-Ton",
}


def meta(code: str) -> ChallengeMeta:
    return CHALLENGE_META[code]
