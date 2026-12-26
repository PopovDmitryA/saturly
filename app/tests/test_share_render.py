"""Тесты рендера карточек: размеры, устойчивость к пустым данным."""

from __future__ import annotations

from saturly.share import render


class TestOgEvent:
    def test_full_data(self):
        img = render.og_event(
            {
                "name": "Bushy parkrun",
                "location": "Bushy Park, Teddington",
                "country": "United Kingdom",
                "tiles": [("875k", "finishes"), ("1103", "events held"), ("793", "avg turnout"), ("13:48", "course record")],
                "footer": "since Oct 2004 · saturly.run",
            }
        )
        assert img.size == render.OG_SIZE

    def test_empty_data_does_not_crash(self):
        img = render.og_event({"name": "", "tiles": []})
        assert img.size == render.OG_SIZE

    def test_long_name_fits(self):
        img = render.og_event(
            {"name": "Extraordinarily Long Event Name That Never Ends parkrun, Somewhere", "tiles": []}
        )
        assert img.size == render.OG_SIZE


class TestOgAthlete:
    def test_render(self):
        img = render.og_athlete(
            {
                "name": "Libby CREES",
                "category": "VW55-59",
                "since": "running since 2008",
                "tiles": [("326", "finishes"), ("53", "locations"), ("18:53", "personal best"), ("82.7%", "best age grade")],
            }
        )
        assert img.size == render.OG_SIZE


class TestStory:
    def test_render_with_highlight(self):
        img = render.story_athlete(
            {
                "name": "Libby CREES",
                "subtitle": "running since 2008 · home: Cardiff parkrun",
                "tiles": [("326", "finishes"), ("53", "locations"), ("18:53", "pb"), ("82.7%", "age grade"), ("6", "countries"), ("18", "shifts")],
                "highlight": ("Gold · Stopwatch Bingo", "Collect all 60 finishing seconds"),
            }
        )
        assert img.size == render.STORY_SIZE

    def test_no_highlight(self):
        img = render.story_athlete({"name": "X", "tiles": [("1", "finish")]})
        assert img.size == render.STORY_SIZE


class TestDefault:
    def test_render(self):
        assert render.og_default().size == render.OG_SIZE
