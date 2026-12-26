"""Тесты движка достижений: чистые функции, без базы."""

from __future__ import annotations

from datetime import date, timedelta

from saturly.domain.challenges import (
    TIER_ORDER,
    TIERS,
    AthleteContext,
    EventRef,
    alphabeteer,
    clubs_progress,
    compute_all,
    deja_vu,
    groundhog,
    p_index,
    palindrome,
    position_bingo,
    stopwatch_bingo,
    streak,
    v_index,
    wilson_index,
)
from saturly.domain.common import Run, gender_from_age_category, parse_age_grade


def mk_run(i: int, slug: str = "alpha", seconds: int = 1500, position: int | None = 10,
           run_number: int | None = None, days_step: int = 7) -> Run:
    return Run(
        slug=slug,
        event_name=slug.title(),
        run_date=date(2020, 1, 4) + timedelta(days=days_step * i),
        run_number=run_number,
        position=position,
        finish_time_sec=seconds,
        age_grade=None,
    )


def ctx_of(runs: list[Run], **kw) -> AthleteContext:
    events = {r.slug: EventRef(slug=r.slug, name=r.event_name) for r in runs}
    return AthleteContext(athlete_id=1, runs=runs, events=events, **kw)


class TestTierStructure:
    def test_thresholds_monotonic_within_and_across_tiers(self):
        """Пороги строго растут сквозь тиры — на этом держится выбор лучшей медали."""
        for code, tiers in TIERS.items():
            if code == "sub_x":  # у времени меньше = лучше, проверяем отдельно
                continue
            flat = []
            for tier in TIER_ORDER:
                if tier in tiers:
                    flat.extend(tiers[tier])
            assert flat == sorted(flat), f"{code}: пороги не монотонны {flat}"

    def test_sub_x_decreasing(self):
        flat = []
        for tier in TIER_ORDER:
            if tier in TIERS["sub_x"]:
                flat.extend(TIERS["sub_x"][tier])
        assert flat == sorted(flat, reverse=True)


class TestStopwatchBingo:
    def test_counts_unique_seconds(self):
        runs = [mk_run(i, seconds=1500 + i) for i in range(10)]  # секунды 0..9 → 10 клеток
        ch = stopwatch_bingo(ctx_of(runs))
        assert ch.value == 10
        assert ch.total == 60

    def test_duplicate_seconds_do_not_count(self):
        runs = [mk_run(i, seconds=1500) for i in range(5)]
        ch = stopwatch_bingo(ctx_of(runs))
        assert ch.value == 1

    def test_level_dates_chronological(self):
        runs = [mk_run(i, seconds=1500 + i) for i in range(40)]
        ch = stopwatch_bingo(ctx_of(runs))
        d_bronze = ch.level_dates.get("easy:bronze")
        d_gold = ch.level_dates.get("easy:gold")
        assert d_bronze is not None and d_gold is not None and d_bronze < d_gold


class TestPositionBingo:
    def test_mod_100(self):
        """118-е место закрывает клетку 18."""
        runs = [mk_run(0, position=118)]
        ch = position_bingo(ctx_of(runs))
        cells = {c["n"]: c["done"] for c in ch.detail["cells"]}
        assert cells[18] is True
        assert ch.value == 1

    def test_position_none_skipped(self):
        runs = [mk_run(0, position=None)]
        ch = position_bingo(ctx_of(runs))
        assert ch.value == 0


class TestAlphabeteer:
    def test_x_excluded_and_letters_counted(self):
        runs = [mk_run(0, slug="alpha"), mk_run(1, slug="bravo"), mk_run(2, slug="alpha")]
        ch = alphabeteer(ctx_of(runs))
        assert ch.value == 2  # A и B, повтор не считается
        letters = [c["letter"] for c in ch.detail["cells"]]
        assert "X" not in letters and len(letters) == 25


class TestPIndex:
    def test_needs_breadth_and_depth(self):
        # 3 площадки по 3 визита → p = 3
        runs = []
        i = 0
        for slug in ("a", "b", "c"):
            for _ in range(3):
                runs.append(mk_run(i, slug=slug))
                i += 1
        ch = p_index(ctx_of(runs))
        assert ch.value == 3

    def test_one_event_many_runs_is_one(self):
        runs = [mk_run(i, slug="home") for i in range(50)]
        assert p_index(ctx_of(runs)).value == 1


class TestVIndex:
    def test_v_index(self):
        ctx = ctx_of([], volunteer_roles={"marshal": 5, "timer": 3, "scan": 2, "tail": 1})
        # 1: marshal≥1 ✓; 2: timer≥2 ✓; 3: scan... roles sorted desc: 5,3,2,1 → v=2? проверим: i=3: 2>=3 нет → v=2
        assert v_index(ctx).value == 2


class TestWilson:
    def test_classic_needs_number_one(self):
        runs = [mk_run(i, run_number=n) for i, n in enumerate([2, 3, 4])]
        ch = wilson_index(ctx_of(runs))
        assert ch.value == 0
        assert ch.detail["floating"] == 3

    def test_classic_chain(self):
        runs = [mk_run(i, run_number=n) for i, n in enumerate([3, 1, 2, 7])]
        ch = wilson_index(ctx_of(runs))
        assert ch.value == 3


class TestStreak:
    def test_consecutive_saturdays(self):
        runs = [mk_run(i) for i in range(5)]  # 5 суббот подряд
        ch = streak(ctx_of(runs))
        assert ch.value == 5

    def test_gap_resets(self):
        runs = [mk_run(0), mk_run(1), mk_run(4), mk_run(5), mk_run(6)]
        ch = streak(ctx_of(runs))
        assert ch.value == 3
        assert ch.detail["current"] == 3


class TestCuriosities:
    def test_palindrome(self):
        # 31:13 и 25:52 — оба палиндромы (канонические примеры сообщества); 24:07 — нет
        runs = [
            mk_run(0, seconds=31 * 60 + 13),
            mk_run(1, seconds=25 * 60 + 52),
            mk_run(2, seconds=24 * 60 + 7),
        ]
        ch = palindrome(ctx_of(runs))
        assert ch.value == 2

    def test_deja_vu(self):
        runs = [mk_run(0, seconds=1500), mk_run(1, seconds=1501), mk_run(2, seconds=1500)]
        ch = deja_vu(ctx_of(runs))
        assert ch.value == 1

    def test_groundhog_same_event_consecutive(self):
        runs = [
            mk_run(0, slug="a", seconds=1500),
            mk_run(1, slug="b", seconds=1500),  # другая площадка — не в счёт
            mk_run(2, slug="a", seconds=1500),  # тот же результат на «a» подряд → есть
        ]
        ch = groundhog(ctx_of(runs))
        assert ch.value == 1


class TestShrink:
    def test_small_collection_becomes_solo(self):
        """Если клеток мало, тиры схлопываются и золото равно достижимому максимуму."""
        runs = [mk_run(0, slug="alpha")]
        ctx = ctx_of(runs)
        ctx.alphabet_total = 5
        ch = alphabeteer(ctx)
        assert list(ch.tiers) == ["solo"]
        assert ch.tiers["solo"][2] == 5


class TestClubs:
    def test_progress(self):
        c = clubs_progress(120, (10, 25, 50, 100, 250, 500, 1000))
        assert c["current"] == 100 and c["next"] == 250 and c["to_next"] == 130

    def test_zero(self):
        c = clubs_progress(0, (10, 25))
        assert c["current"] is None and c["next"] == 10


class TestComputeAll:
    def test_smoke_no_crash(self):
        runs = [mk_run(i, slug=f"ev{i % 7}", seconds=1400 + (i * 37) % 600,
                       position=(i * 13) % 250 + 1, run_number=i + 1) for i in range(120)]
        result = compute_all(ctx_of(runs, volunteer_roles={"marshal": 4}, volunteer_credits=4))
        assert len(result) >= 25
        for code, ch in result.items():
            assert ch.value >= 0, code


class TestCommon:
    def test_gender_from_category(self):
        assert gender_from_age_category("SM30-34") == "M"
        assert gender_from_age_category("VW55-59") == "W"
        assert gender_from_age_category("JM11-14") == "M"
        assert gender_from_age_category("") is None
        assert gender_from_age_category(None) is None
        assert gender_from_age_category("XX99") is None

    def test_parse_age_grade(self):
        assert parse_age_grade("54.50%") == 54.5
        assert parse_age_grade("") is None
        assert parse_age_grade("999%") is None  # мусор отсекается
