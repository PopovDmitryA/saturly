"""Тесты доменных утилит: форматирование, парсинг, расстояния."""

from __future__ import annotations

from datetime import date

from saturly.domain.common import (
    Run,
    age_band,
    format_pace,
    format_time,
    haversine_km,
    is_junior_category,
    parse_time_to_seconds,
)


class TestFormatTime:
    def test_minutes_seconds(self):
        assert format_time(1447) == "24:07"
        assert format_time(600) == "10:00"

    def test_hours(self):
        assert format_time(3735) == "1:02:15"

    def test_none_and_negative(self):
        assert format_time(None) == "—"
        assert format_time(-5) == "—"


class TestPace:
    def test_5k_pace(self):
        # 25:00 на 5 км = 5:00 / км
        assert format_pace(1500, 5.0) == "5:00"

    def test_junior_2k(self):
        # 12:00 на 2 км = 6:00 / км
        assert format_pace(720, 2.0) == "6:00"

    def test_zero(self):
        assert format_pace(0) == "—"


class TestParseTime:
    def test_roundtrip(self):
        assert parse_time_to_seconds("24:07") == 1447
        assert parse_time_to_seconds("1:02:15") == 3735

    def test_garbage(self):
        assert parse_time_to_seconds("abc") is None
        assert parse_time_to_seconds("") is None


class TestAgeCategory:
    def test_band(self):
        assert age_band("SM30-34") == "30-34"
        assert age_band("VW55-59") == "55-59"
        assert age_band(None) is None

    def test_junior(self):
        assert is_junior_category("JM11-14") is True
        assert is_junior_category("SW25-29") is False


class TestHaversine:
    def test_known_distance(self):
        # Лондон — Париж ≈ 344 км
        d = haversine_km(51.5074, -0.1278, 48.8566, 2.3522)
        assert 330 < d < 360

    def test_same_point(self):
        assert haversine_km(50.0, 10.0, 50.0, 10.0) == 0.0


class TestRun:
    def test_junior_distance(self):
        r = Run(slug="x-juniors", event_name="X juniors", run_date=date(2024, 1, 1),
                run_number=1, position=1, finish_time_sec=600, age_grade=None, series=2)
        assert r.is_junior is True
        assert r.distance_km == 2.0

    def test_adult_distance(self):
        r = Run(slug="x", event_name="X", run_date=date(2024, 1, 1),
                run_number=1, position=1, finish_time_sec=1500, age_grade=None, series=1)
        assert r.is_junior is False
        assert r.distance_km == 5.0


class TestCompare:
    def test_head_to_head_score(self):
        from datetime import date as d

        from saturly.services.athletes import AthleteProfile, RunView, compare

        def prof(aid, runs_spec):
            p = AthleteProfile(athlete_id=aid, name=f"A{aid}", age_category=None, gender=None)
            for i, (slug, day, sec) in enumerate(runs_spec, start=1):
                r = Run(slug=slug, event_name=slug, run_date=day, run_number=None,
                        position=None, finish_time_sec=sec, age_grade=None)
                p.history.append(RunView(run=r, index=i, is_pb=False, is_course_pb=False,
                                         visit_number=1, delta_prev_sec=None))
            return p

        a = prof(1, [("x", d(2024, 1, 6), 1500), ("x", d(2024, 1, 13), 1500), ("y", d(2024, 1, 20), 1400)])
        b = prof(2, [("x", d(2024, 1, 6), 1600), ("x", d(2024, 1, 13), 1500), ("z", d(2024, 1, 20), 1400)])
        result = compare(a, b)
        # Общих стартов два: 6 янв (a быстрее) и 13 янв (вровень)
        assert result["together_total"] == 2
        assert result["a_faster"] == 1
        assert result["level"] == 1
        assert result["b_faster"] == 0
        assert result["shared_events"] == 1  # только «x»
