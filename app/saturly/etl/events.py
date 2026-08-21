"""ETL площадок: каталог, агрегаты, залы славы, описания трасс.

Устройство: тяжёлые группировки выполняются НА СТОРОНЕ источника, наружу едут
только готовые строки. Через сеть не гоняем 114 млн записей.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row

from ..domain.common import gender_from_age_category
from .db import app_db, source_db

# Публичный справочник площадок с координатами и серией (5 км / юниорский 2 км).
EVENTS_JSON_PATH = os.environ.get("EVENTS_JSON_PATH", "data/events.json")


# --- 1. Каталог -------------------------------------------------------------


def load_catalog(path: str | Path | None = None) -> None:
    """Страны и площадки из справочника + добор исторических из источника."""
    src = Path(path or EVENTS_JSON_PATH)
    if not src.exists():
        raise SystemExit(f"нет файла справочника: {src}")
    data = json.loads(src.read_text(encoding="utf-8"))

    countries: list[tuple] = []
    for code, meta in data.get("countries", {}).items():
        url = meta.get("url")
        countries.append((int(code), url, json.dumps(meta.get("bounds"))))

    features = data["events"]["features"]
    events: list[tuple] = []
    for f in features:
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"]
        events.append(
            (
                p["eventname"],
                p.get("EventLongName") or p["eventname"],
                p.get("EventShortName"),
                p.get("EventLocation"),
                p.get("countrycode"),
                int(p.get("seriesid") or 1),
                lat,
                lon,
                "active",
            )
        )

    with app_db() as conn, conn.cursor() as cur:
        # Названия стран берём из источника: там они уже нормализованы.
        with source_db() as sconn, sconn.cursor() as scur:
            scur.execute(
                "SELECT DISTINCT country_code, country_name, iso2 FROM event_country WHERE country_code IS NOT NULL"
            )
            names = {r[0]: (r[1], r[2]) for r in scur.fetchall()}

        # Справочник стран в events.json неполон: часть площадок ссылается на
        # коды, которых в нём нет. Собираем объединение всех встреченных кодов,
        # иначе вставка площадок падает на внешнем ключе.
        known_codes = {c[0] for c in countries}
        referenced = {row[4] for row in events if row[4] is not None}
        for code in sorted((referenced | set(names)) - known_codes):
            countries.append((int(code), None, None))

        for code, url, bounds in countries:
            name, iso2 = names.get(code, (f"Country {code}", None))
            cur.execute(
                """
                INSERT INTO countries (code, name, iso2, site_url, bounds)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (code) DO UPDATE
                   SET name = EXCLUDED.name, iso2 = EXCLUDED.iso2,
                       site_url = EXCLUDED.site_url, bounds = EXCLUDED.bounds
                """,
                (code, name, iso2, url, bounds),
            )

        cur.executemany(
            """
            INSERT INTO events (slug, name, short_name, location, country_code, series, lat, lon, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (slug) DO UPDATE
               SET name = EXCLUDED.name, short_name = EXCLUDED.short_name,
                   location = EXCLUDED.location, country_code = EXCLUDED.country_code,
                   series = EXCLUDED.series, lat = EXCLUDED.lat, lon = EXCLUDED.lon,
                   status = 'active', updated_at = now()
            """,
            events,
        )
        conn.commit()
        print(f"каталог: {len(countries)} стран, {len(events)} действующих площадок")

    build_aliases(features)


def _norm(text: str | None) -> str:
    """Название к сравнимому виду: без диакритики, регистра и знаков."""
    import re
    import unicodedata

    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower().replace("’", "").replace("'", "")
    return re.sub(r"[^a-z0-9]+", "", s)


def build_aliases(features: list[dict]) -> None:
    """Связать идентификаторы из результатов с каноническими.

    Сопоставление идёт по короткому названию площадки: «Bushy Park» в
    результатах — это площадка bushy в справочнике, по идентификаторам они бы
    никогда не сошлись. Что не сопоставилось — это закрытые площадки
    (проверено 21.08.2026: 471 штука, 4 млн финишей, 3,5% истории).
    """
    by_short: dict[str, str] = {}
    by_long: dict[str, str] = {}
    by_slug: dict[str, str] = {}
    for f in features:
        p = f["properties"]
        slug = p["eventname"]
        by_slug.setdefault(_norm(slug), slug)
        by_short.setdefault(_norm(p.get("EventShortName")), slug)
        long_name = (p.get("EventLongName") or "").replace(" parkrun", "").replace("parkrun ", "")
        by_long.setdefault(_norm(long_name), slug)

    with source_db() as sconn, sconn.cursor() as scur:
        scur.execute(
            """
            SELECT r.event_slug, min(r.event_name) AS name, min(ec.country_code) AS country_code
            FROM runs r
            LEFT JOIN event_country ec ON ec.slug = r.event_slug
            GROUP BY r.event_slug
            """
        )
        rows = scur.fetchall()

    aliases: list[tuple] = []
    historical: list[tuple] = []
    for alias, name, country_code in rows:
        n_name, n_slug = _norm(name), _norm(alias)
        canon = by_short.get(n_name) or by_long.get(n_name) or by_slug.get(n_slug) or by_short.get(n_slug)
        if canon:
            aliases.append((alias, canon, "name_match"))
        else:
            historical.append((alias, name or alias, country_code, 2 if "junior" in alias else 1))

    with app_db() as conn, conn.cursor() as cur:
        if historical:
            cur.executemany(
                """
                INSERT INTO events (slug, name, country_code, series, status)
                VALUES (%s, %s, %s, %s, 'historical')
                ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name
                """,
                historical,
            )
            aliases.extend((h[0], h[0], "historical") for h in historical)
        cur.execute("DELETE FROM event_aliases")
        cur.executemany(
            "INSERT INTO event_aliases (alias, slug, source) VALUES (%s,%s,%s) ON CONFLICT (alias) DO NOTHING",
            aliases,
        )
        conn.commit()
    print(f"соответствия: {len(aliases)} идентификаторов, из них закрытых площадок {len(historical)}")


def alias_map() -> dict[str, str]:
    with app_db() as conn, conn.cursor() as cur:
        cur.execute("SELECT alias, slug FROM event_aliases")
        return dict(cur.fetchall())


# --- 2. Дни проведения и сводные цифры --------------------------------------

# Медиану здесь СОЗНАТЕЛЬНО не считаем: percentile_disc — ordered-set агрегат,
# на 114 млн строк и миллионе групп он потребовал бы сортировку каждой группы и
# десятки гигабайт временных файлов. Медиана по площадке считается позже
# отдельным запросом с индексом (проход целиком — 117 с, замер 21.08.2026).
_SQL_EVENT_DAYS = """
    SELECT event_slug,
           run_date,
           max(run_number)               AS run_number,
           count(*)                      AS finishers,
           min(finish_time_sec)          AS fastest_sec
    FROM runs
    GROUP BY event_slug, run_date
"""


def load_event_days(batch: int = 50000) -> None:
    """Один проход по источнику: посещаемость каждого состоявшегося старта.

    Строки складываются во временную таблицу как есть, а схлопывание по
    каноническому идентификатору делает уже база — иначе пришлось бы держать
    в памяти миллион групп и вручную объединять площадки-двойники.
    """
    total = 0
    with app_db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            CREATE TEMP TABLE days_raw (
                alias text, run_date date, run_number int, finishers int, fastest_sec int
            ) ON COMMIT PRESERVE ROWS
            """
        )
        with source_db() as sconn, sconn.cursor(name="event_days") as scur:
            scur.itersize = batch
            scur.execute(_SQL_EVENT_DAYS)
            buf: list[tuple] = []
            for row in scur:
                buf.append(row)
                if len(buf) >= batch:
                    total += _flush_days(cur, buf)
                    buf.clear()
            if buf:
                total += _flush_days(cur, buf)

        cur.execute("CREATE INDEX ON days_raw (alias)")
        cur.execute("TRUNCATE event_days")
        cur.execute(
            """
            INSERT INTO event_days (slug, run_date, run_number, finishers, fastest_sec)
            SELECT a.slug, d.run_date, max(d.run_number), sum(d.finishers), min(d.fastest_sec)
            FROM days_raw d
            JOIN event_aliases a ON a.alias = d.alias
            GROUP BY a.slug, d.run_date
            """
        )
        inserted = cur.rowcount
        cur.execute("DROP TABLE days_raw")
        conn.commit()
    print(f"дни проведения: прочитано {total}, записано {inserted}")


def _flush_days(cur, rows: list[tuple]) -> int:
    with cur.copy("COPY days_raw (alias, run_date, run_number, finishers, fastest_sec) FROM STDIN") as copy:
        for row in rows:
            copy.write_row(row)
    return len(rows)


def rebuild_event_stats() -> None:
    """Сводные цифры площадок — целиком из уже загруженных дней проведения."""
    with app_db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            WITH agg AS (
                SELECT slug,
                       min(run_date)  AS first_run_date,
                       max(run_date)  AS last_run_date,
                       count(*)       AS events_held,
                       sum(finishers) AS total_finishes,
                       round(avg(finishers), 1) AS avg_attendance,
                       max(finishers) AS max_attendance
                FROM event_days
                GROUP BY slug
            ), peak AS (
                SELECT DISTINCT ON (d.slug) d.slug, d.run_date
                FROM event_days d
                JOIN agg a ON a.slug = d.slug AND a.max_attendance = d.finishers
                ORDER BY d.slug, d.run_date
            )
            UPDATE events e
               SET first_run_date = a.first_run_date,
                   last_run_date  = a.last_run_date,
                   events_held    = a.events_held,
                   total_finishes = a.total_finishes,
                   avg_attendance = a.avg_attendance,
                   max_attendance = a.max_attendance,
                   max_attendance_date = p.run_date,
                   updated_at = now()
              FROM agg a
              LEFT JOIN peak p ON p.slug = a.slug
             WHERE e.slug = a.slug
            """
        )
        updated = cur.rowcount
        # Площадка без стартов больше 120 дней считается неработающей.
        cur.execute(
            """
            UPDATE events
               SET status = CASE
                     WHEN last_run_date IS NULL THEN 'unknown'
                     WHEN last_run_date < current_date - INTERVAL '120 days' THEN 'historical'
                     ELSE 'active'
                   END
             WHERE status <> 'active' OR last_run_date < current_date - INTERVAL '120 days'
            """
        )
        conn.commit()
    print(f"сводные цифры пересчитаны: {updated} площадок")


# --- 3. Уникальные участники, залы славы ------------------------------------

# Уникальные участники и медиана времени по одной площадке: индексный доступ,
# ~30 тысяч строк — быстро и не нагружает источник.
_SQL_EVENT_FACTS = """
    SELECT count(DISTINCT athlete_id) AS distinct_finishers,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY finish_time_sec) AS median_sec
    FROM runs WHERE event_slug = ANY(%s)
"""

_SQL_TOP_TIMES = """
    WITH best AS (
        SELECT DISTINCT ON (r.athlete_id)
               r.athlete_id, r.finish_time_sec, r.run_date, r.age_grade
        FROM runs r
        WHERE r.event_slug = ANY(%s)
        ORDER BY r.athlete_id, r.finish_time_sec, r.run_date
    )
    SELECT b.athlete_id, b.finish_time_sec, b.run_date, b.age_grade, a.name, a.age_category
    FROM best b
    JOIN athletes a ON a.athlete_id = b.athlete_id
    ORDER BY b.finish_time_sec
    LIMIT %s
"""

_SQL_TOP_AGE_GRADE = """
    WITH best AS (
        SELECT DISTINCT ON (r.athlete_id)
               r.athlete_id, r.finish_time_sec, r.run_date,
               nullif(regexp_replace(r.age_grade, '[^0-9.]', '', 'g'), '')::numeric AS ag
        FROM runs r
        WHERE r.event_slug = ANY(%s) AND r.age_grade IS NOT NULL AND r.age_grade <> ''
        ORDER BY r.athlete_id, nullif(regexp_replace(r.age_grade, '[^0-9.]', '', 'g'), '')::numeric DESC NULLS LAST
    )
    SELECT b.athlete_id, b.ag, b.finish_time_sec, b.run_date, a.name, a.age_category
    FROM best b
    JOIN athletes a ON a.athlete_id = b.athlete_id
    WHERE b.ag IS NOT NULL AND b.ag <= 150
    ORDER BY b.ag DESC
    LIMIT %s
"""

_SQL_TOP_ATTENDANCE = """
    SELECT r.athlete_id, count(*) AS runs, a.name
    FROM runs r
    JOIN athletes a ON a.athlete_id = r.athlete_id
    WHERE r.event_slug = ANY(%s)
    GROUP BY r.athlete_id, a.name
    ORDER BY runs DESC, r.athlete_id
    LIMIT %s
"""


def load_event_halls(limit_events: int | None = None, top: int = 100, only_missing: bool = False) -> None:
    """Залы славы: лучшие времена, лучший age grade, самые частые участники.

    Идём по площадкам по очереди: каждый запрос — индексный доступ по одной
    площадке, источник не задыхается, задача перезапускаема.
    """
    with app_db() as conn, conn.cursor() as cur:
        if only_missing:
            cur.execute(
                """
                SELECT e.slug FROM events e
                LEFT JOIN event_top_times t ON t.slug = e.slug
                WHERE e.events_held > 0 AND t.slug IS NULL
                ORDER BY e.total_finishes DESC NULLS LAST
                """
            )
        else:
            cur.execute(
                "SELECT slug FROM events WHERE events_held > 0 ORDER BY total_finishes DESC NULLS LAST"
            )
        slugs = [r[0] for r in cur.fetchall()]
        cur.execute("SELECT slug, alias FROM event_aliases")
        by_slug: dict[str, list[str]] = {}
        for canon, alias in cur.fetchall():
            by_slug.setdefault(canon, []).append(alias)
    if limit_events:
        slugs = slugs[:limit_events]

    print(f"залы славы: {len(slugs)} площадок")
    done = 0
    with app_db() as conn:
        # Соединение с источником живёт через SSH-туннель и может оборваться
        # посреди многочасового прогона. Держим его в переменной и при обрыве
        # пересоздаём, повторяя ту же площадку — прогон доезжает до конца сам.
        source_cm = source_db()
        sconn = source_cm.__enter__()
        try:
            for slug in slugs:
                for attempt in (1, 2, 3):
                    try:
                        _hall_for_event(sconn, conn, slug, by_slug.get(slug, [slug]), top)
                        done += 1
                        break
                    except Exception as exc:
                        conn.rollback()
                        message = str(exc).lower()
                        broken = "closed" in message or "eof" in message or "terminat" in message
                        if broken and attempt < 3:
                            print(f"  {slug}: соединение оборвалось, переподключаюсь ({attempt})")
                            try:
                                source_cm.__exit__(None, None, None)
                            except Exception:
                                pass
                            import time as _time

                            _time.sleep(5 * attempt)
                            source_cm = source_db()
                            sconn = source_cm.__enter__()
                            continue
                        print(f"  {slug}: пропущена ({exc})")
                        break
                if done and done % 100 == 0:
                    print(f"  обработано {done}/{len(slugs)}")
        finally:
            try:
                source_cm.__exit__(None, None, None)
            except Exception:
                pass
    print(f"залы славы готовы: {done} площадок")


def _hall_for_event(sconn, conn, slug: str, aliases: list[str], top: int) -> None:
    with sconn.cursor(row_factory=dict_row) as scur:
        scur.execute(_SQL_EVENT_FACTS, (aliases,))
        facts = scur.fetchone()
        distinct = facts["distinct_finishers"]
        median_sec = facts["median_sec"]

        scur.execute(_SQL_TOP_TIMES, (aliases, top * 3))
        times = scur.fetchall()

        scur.execute(_SQL_TOP_AGE_GRADE, (aliases, top * 3))
        grades = scur.fetchall()

        scur.execute(_SQL_TOP_ATTENDANCE, (aliases, top))
        attendance = scur.fetchall()

    time_rows: list[tuple] = []
    for gender in ("A", "M", "W"):
        rank = 0
        for row in times:
            g = gender_from_age_category(row["age_category"])
            if gender != "A" and g != gender:
                continue
            rank += 1
            if rank > top:
                break
            ag = row["age_grade"]
            ag_num = None
            if ag:
                cleaned = "".join(c for c in ag if c.isdigit() or c == ".")
                ag_num = float(cleaned) if cleaned else None
                if ag_num is not None and ag_num > 150:
                    ag_num = None
            time_rows.append(
                (slug, gender, rank, row["athlete_id"], row["name"], row["finish_time_sec"], ag_num, row["run_date"])
            )

    grade_rows: list[tuple] = []
    for gender in ("A", "M", "W"):
        rank = 0
        for row in grades:
            g = gender_from_age_category(row["age_category"])
            if gender != "A" and g != gender:
                continue
            rank += 1
            if rank > top:
                break
            grade_rows.append(
                (slug, gender, rank, row["athlete_id"], row["name"], float(row["ag"]), row["finish_time_sec"], row["run_date"])
            )

    att_rows = [
        (slug, i, row["athlete_id"], row["name"], row["runs"])
        for i, row in enumerate(attendance, start=1)
    ]

    with conn.cursor() as cur:
        cur.execute(
            "UPDATE events SET distinct_finishers = %s, median_time_sec = %s WHERE slug = %s",
            (distinct, median_sec, slug),
        )
        cur.execute("DELETE FROM event_top_times WHERE slug = %s", (slug,))
        cur.execute("DELETE FROM event_top_age_grade WHERE slug = %s", (slug,))
        cur.execute("DELETE FROM event_top_attendance WHERE slug = %s", (slug,))
        if time_rows:
            cur.executemany(
                """INSERT INTO event_top_times
                   (slug, gender, rank, athlete_id, athlete_name, finish_time_sec, age_grade, run_date)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                time_rows,
            )
        if grade_rows:
            cur.executemany(
                """INSERT INTO event_top_age_grade
                   (slug, gender, rank, athlete_id, athlete_name, age_grade, finish_time_sec, run_date)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                grade_rows,
            )
        if att_rows:
            cur.executemany(
                """INSERT INTO event_top_attendance (slug, rank, athlete_id, athlete_name, runs)
                   VALUES (%s,%s,%s,%s,%s)""",
                att_rows,
            )
    conn.commit()


# --- 4. Описания трасс ------------------------------------------------------

# Разделы страниц площадок, которые несут смысл для нашей карточки.
CONTENT_KEYS = (
    "what_is",
    "when",
    "where",
    "course_intro",
    "course_description",
    "facilities",
    "pace",
    "cost",
    "friendly",
    "volunteer",
)


def load_event_content() -> None:
    """Описания трасс: что за площадка, где, как бежать."""
    with source_db() as sconn, sconn.cursor(row_factory=dict_row) as scur:
        scur.execute(
            """
            SELECT slug, canonical_key, heading, content_text, position
            FROM event_sections
            WHERE canonical_key = ANY(%s) AND content_text IS NOT NULL AND content_text <> ''
            """,
            (list(CONTENT_KEYS),),
        )
        rows = scur.fetchall()

    with app_db() as conn, conn.cursor() as cur:
        cur.execute("SELECT slug FROM events")
        known = {r[0] for r in cur.fetchall()}
        payload = [
            (r["slug"], r["canonical_key"], r["heading"], r["content_text"].strip(), r["position"])
            for r in rows
            if r["slug"] in known
        ]
        cur.executemany(
            """
            INSERT INTO event_content (slug, section_key, heading, body, position)
            VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT (slug, section_key) DO UPDATE
               SET heading = EXCLUDED.heading, body = EXCLUDED.body, position = EXCLUDED.position
            """,
            payload,
        )
        conn.commit()
    print(f"описания трасс: {len(payload)} разделов")


# --- 5. Мировая сводка ------------------------------------------------------


def last_complete_saturday(cur) -> Any:
    """Последняя суббота, по которой данные собраны ПОЛНОСТЬЮ.

    История наполняется постепенно, поэтому у самых свежих суббот в базе лежит
    лишь часть финишей. Показывать их как итог недели нельзя: цифра будет
    занижена вдвое и люди решат, что сайт врёт. Берём последнюю субботу, у
    которой число финишей не меньше 95% от медианы восьми предыдущих:
    при 85% в сводку попадала суббота, собранная на девять десятых, и дельта
    к прошлой неделе выглядела как обвал посещаемости.
    """
    cur.execute(
        """
        SELECT run_date, sum(finishers) AS finishers
        FROM event_days
        WHERE extract(dow FROM run_date) = 6
        GROUP BY run_date
        ORDER BY run_date DESC
        LIMIT 16
        """
    )
    rows = cur.fetchall()
    if not rows:
        return None
    for i, row in enumerate(rows):
        window = [r["finishers"] for r in rows[i + 1 : i + 9]]
        if not window:
            continue
        window.sort()
        median = window[len(window) // 2]
        if median and row["finishers"] >= median * 0.95:
            return row["run_date"]
    return rows[-1]["run_date"]


def rebuild_world_snapshot() -> None:
    """Сводка последней полной субботы и общие цифры мира — для главной."""
    with app_db() as conn, conn.cursor(row_factory=dict_row) as cur:
        last_date = last_complete_saturday(cur)
        if last_date is None:
            print("нет данных для сводки")
            return

        cur.execute(
            """
            SELECT count(*) AS events, sum(finishers) AS finishers,
                   min(fastest_sec) AS fastest
            FROM event_days WHERE run_date = %s
            """,
            (last_date,),
        )
        last = cur.fetchone()

        cur.execute(
            """
            SELECT d.slug, e.name, c.name AS country, d.finishers, d.fastest_sec, d.run_number
            FROM event_days d
            JOIN events e ON e.slug = d.slug
            LEFT JOIN countries c ON c.code = e.country_code
            WHERE d.run_date = %s
            ORDER BY d.finishers DESC
            LIMIT 10
            """,
            (last_date,),
        )
        biggest = cur.fetchall()

        cur.execute(
            """
            SELECT count(*) FILTER (WHERE status = 'active') AS active_events,
                   count(*) AS total_events,
                   sum(total_finishes) AS total_finishes,
                   count(DISTINCT country_code) AS countries
            FROM events
            """
        )
        totals = cur.fetchone()

        cur.execute("SELECT min(first_run_date) AS d FROM events WHERE first_run_date IS NOT NULL")
        since = cur.fetchone()["d"]

        cur.execute("SELECT max(run_date) AS d FROM event_days")
        data_through = cur.fetchone()["d"]

        # Предыдущая суббота — для дельты.
        cur.execute(
            "SELECT sum(finishers) AS finishers, count(*) AS events FROM event_days WHERE run_date = %s",
            (last_date - __import__("datetime").timedelta(days=7),),
        )
        prev = cur.fetchone()

        payload: dict[str, Any] = {
            "last_date": last_date.isoformat(),
            "events": last["events"],
            "finishers": int(last["finishers"] or 0),
            "fastest": last["fastest"],
            "prev_finishers": int(prev["finishers"] or 0) if prev else 0,
            "prev_events": prev["events"] if prev else 0,
            "biggest": [dict(b) for b in biggest],
            "active_events": totals["active_events"],
            "total_events": totals["total_events"],
            "total_finishes": int(totals["total_finishes"] or 0),
            "countries": totals["countries"],
            "since": since.isoformat() if since else None,
            "data_through": data_through.isoformat() if data_through else None,
        }
        cur.execute(
            """
            INSERT INTO world_snapshots (key, payload, built_at)
            VALUES ('home', %s, now())
            ON CONFLICT (key) DO UPDATE SET payload = EXCLUDED.payload, built_at = now()
            """,
            (json.dumps(payload),),
        )
        conn.commit()
    print(f"мировая сводка: {payload['finishers']} финишей на {payload['events']} площадках {payload['last_date']}")
