"""ETL рейтингов.

Устройство в два шага:

1. Один тяжёлый проход по источнику собирает агрегаты по КАЖДОМУ бегуну и
   складывает их в нашу базу (athlete_profiles).
2. Все рейтинги строятся уже локально оконными функциями по своей таблице.

Почему так, а не «топ-1000 запросом к источнику»: местная таблица позволяет
показать человеку его настоящее место, даже если он на 19 460-й строке, и
пересчитать рейтинг под фильтр (страна, пол, серия) без похода в источник.
"""

from __future__ import annotations

from psycopg.rows import dict_row

from .db import app_db, source_db

# --- Шаг 1: агрегаты бегунов ------------------------------------------------

# Простые агрегаты: одна группа на бегуна, состояние маленькое.
# Юниорскую дистанцию (2 км) исключаем из времён — она несопоставима с 5 км.
_SQL_BASE = """
    SELECT r.athlete_id,
           count(*)                                                       AS total_runs,
           count(*) FILTER (WHERE r.event_slug LIKE '%%junior%%')          AS junior_runs,
           min(r.run_date)                                                AS first_run_date,
           max(r.run_date)                                                AS last_run_date,
           min(r.finish_time_sec) FILTER (WHERE r.event_slug NOT LIKE '%%junior%%') AS pb_sec,
           sum(r.finish_time_sec)                                         AS total_time_sec,
           count(*) FILTER (WHERE r.position = 1)                         AS wins,
           max(nullif(regexp_replace(r.age_grade, '[^0-9.]', '', 'g'), '')::numeric)
               FILTER (WHERE r.age_grade IS NOT NULL)                     AS best_age_grade,
           avg(nullif(regexp_replace(r.age_grade, '[^0-9.]', '', 'g'), '')::numeric)
               FILTER (WHERE r.age_grade IS NOT NULL)                     AS avg_age_grade
    FROM runs r
    GROUP BY r.athlete_id
    HAVING count(*) >= %s
"""

# Туристические метрики. Считаются по производной таблице «бегун × площадка»
# (около 40 млн строк вместо 114 млн), поэтому DISTINCT здесь недорогой.
_SQL_TOURING = """
    WITH ae AS (
        SELECT r.athlete_id, r.event_slug, count(*) AS c, min(r.run_date) AS first_date
        FROM runs r
        GROUP BY 1, 2
    ), ranked AS (
        SELECT ae.athlete_id, ae.event_slug, ae.c, ae.first_date, ec.iso2,
               row_number() OVER (PARTITION BY ae.athlete_id ORDER BY ae.c DESC, ae.first_date) AS rn
        FROM ae
        LEFT JOIN event_country ec ON ec.slug = ae.event_slug
    )
    SELECT athlete_id,
           count(*)                                   AS total_events,
           count(DISTINCT iso2)                       AS total_countries,
           max(rn) FILTER (WHERE c >= rn)             AS p_index,
           (array_agg(event_slug ORDER BY c DESC, first_date))[1] AS home_slug,
           max(c)                                     AS home_runs
    FROM ranked
    GROUP BY athlete_id
    HAVING count(*) >= 1
"""

_SQL_VOLUNTEER = """
    SELECT vs.athlete_id, vs.total_credits,
           coalesce(count(vd.role), 0) AS roles,
           coalesce(array_agg(vd.occasions ORDER BY vd.occasions DESC) FILTER (WHERE vd.role IS NOT NULL), '{}') AS counts
    FROM volunteer_summary vs
    LEFT JOIN volunteer_detail vd ON vd.athlete_id = vs.athlete_id
    GROUP BY vs.athlete_id, vs.total_credits
"""

_SQL_NAMES = "SELECT athlete_id, name, age_category FROM athletes WHERE status = 'ok'"


def warm_profiles(limit: int | None = None, min_runs: int = 1, batch: int = 20000) -> None:
    """Перелить агрегаты бегунов из источника в нашу базу."""
    from ..domain.common import gender_from_age_category

    print(f"агрегаты бегунов: минимум {min_runs} финишей")
    base: dict[int, dict] = {}

    with source_db() as sconn:
        with sconn.cursor(name="base") as cur:
            cur.itersize = batch
            cur.execute(_SQL_BASE, (min_runs,))
            for row in cur:
                (aid, runs, jruns, first, last, pb, ttime, wins, bag, aag) = row
                base[aid] = {
                    "total_runs": runs,
                    "junior_runs": jruns,
                    "first_run_date": first,
                    "last_run_date": last,
                    "pb_sec": pb,
                    "total_time_sec": ttime,
                    "wins": wins,
                    "best_age_grade": float(bag) if bag is not None else None,
                    "avg_age_grade": round(float(aag), 2) if aag is not None else None,
                }
                if limit and len(base) >= limit:
                    break
        print(f"  база: {len(base)} бегунов")

        with sconn.cursor(name="touring") as cur:
            cur.itersize = batch
            cur.execute(_SQL_TOURING)
            touched = 0
            for aid, events, countries, p_index, home, home_runs in cur:
                rec = base.get(aid)
                if rec is None:
                    continue
                rec.update(
                    total_events=events,
                    total_countries=countries or 0,
                    p_index=p_index or 0,
                    home_slug=home,
                    home_runs=home_runs,
                )
                touched += 1
        print(f"  туризм: {touched} бегунов")

        with sconn.cursor(name="vol") as cur:
            cur.itersize = batch
            cur.execute(_SQL_VOLUNTEER)
            for aid, credits, roles, counts in cur:
                rec = base.get(aid)
                if rec is None:
                    continue
                v_index = 0
                for i, c in enumerate(sorted(counts or [], reverse=True), start=1):
                    if c >= i:
                        v_index = i
                    else:
                        break
                rec.update(volunteer_credits=credits or 0, volunteer_roles=roles or 0, v_index=v_index)

        with sconn.cursor(name="names") as cur:
            cur.itersize = batch
            cur.execute(_SQL_NAMES)
            for aid, name, cat in cur:
                rec = base.get(aid)
                if rec is None:
                    continue
                rec["name"] = (name or "").strip() or None
                rec["age_category"] = (cat or "").strip() or None
                rec["gender"] = gender_from_age_category(cat)

    print(f"  запись {len(base)} строк")
    with app_db() as conn, conn.cursor() as cur:
        cur.execute("TRUNCATE athlete_profiles")
        with cur.copy(
            """COPY athlete_profiles (
                   athlete_id, name, age_category, gender, total_runs, junior_runs, total_events,
                   total_countries, first_run_date, last_run_date, pb_sec, best_age_grade, avg_age_grade,
                   volunteer_credits, volunteer_roles, p_index, v_index, home_slug, home_runs, wins,
                   total_time_sec, tourist_quotient
               ) FROM STDIN"""
        ) as copy:
            for aid, rec in base.items():
                events = rec.get("total_events", 0) or 0
                runs = rec.get("total_runs", 0) or 0
                copy.write_row(
                    (
                        aid,
                        rec.get("name"),
                        rec.get("age_category"),
                        rec.get("gender"),
                        runs,
                        rec.get("junior_runs", 0),
                        events,
                        rec.get("total_countries", 0),
                        rec.get("first_run_date"),
                        rec.get("last_run_date"),
                        rec.get("pb_sec"),
                        rec.get("best_age_grade"),
                        rec.get("avg_age_grade"),
                        rec.get("volunteer_credits", 0),
                        rec.get("volunteer_roles", 0),
                        rec.get("p_index", 0),
                        rec.get("v_index", 0),
                        rec.get("home_slug"),
                        rec.get("home_runs"),
                        rec.get("wins", 0),
                        rec.get("total_time_sec", 0),
                        round(events / runs, 4) if runs else None,
                    )
                )
        conn.commit()
    print(f"агрегаты записаны: {len(base)}")


# --- Шаг 2: сами рейтинги ---------------------------------------------------

# Метрика -> (SQL-выражение значения, направление, минимальный порог, формат)
METRICS: dict[str, dict] = {
    "runs": {
        "title": "Most finishes",
        "expr": "total_runs",
        "desc": True,
        "min": "total_runs >= 1",
        "format": "number",
    },
    "locations": {
        "title": "Most locations",
        "expr": "total_events",
        "desc": True,
        "min": "total_events >= 2",
        "format": "number",
    },
    "countries": {
        "title": "Most countries",
        "expr": "total_countries",
        "desc": True,
        "min": "total_countries >= 2",
        "format": "number",
    },
    "fastest": {
        "title": "Fastest times",
        "expr": "pb_sec",
        "desc": False,
        "min": "pb_sec IS NOT NULL AND pb_sec >= 720",
        "format": "time",
    },
    "age_grade": {
        "title": "Best age grade",
        "expr": "best_age_grade",
        "desc": True,
        "min": "best_age_grade IS NOT NULL AND best_age_grade <= 150",
        "format": "percent",
    },
    "volunteering": {
        "title": "Most volunteering",
        "expr": "volunteer_credits",
        "desc": True,
        "min": "volunteer_credits >= 1",
        "format": "number",
    },
    "volunteer_roles": {
        "title": "Most volunteer roles",
        "expr": "volunteer_roles",
        "desc": True,
        "min": "volunteer_roles >= 2",
        "format": "number",
    },
    "v_index": {
        "title": "v-index",
        "expr": "v_index",
        "desc": True,
        "min": "v_index >= 2",
        "format": "number",
    },
    "p_index": {
        "title": "p-index",
        "expr": "p_index",
        "desc": True,
        "min": "p_index >= 2",
        "format": "number",
    },
    "wins": {
        "title": "Most wins",
        "expr": "wins",
        "desc": True,
        "min": "wins >= 1",
        "format": "number",
    },
    "total_distance": {
        "title": "Most distance",
        "expr": "(total_runs - junior_runs) * 5 + junior_runs * 2",
        "desc": True,
        "min": "total_runs >= 10",
        "format": "km",
    },
}

# Пол в срезах берём только из материализованного поля: у части бегунов
# возрастной категории нет, и без этого условия появляются фантомные лидеры.
GENDERS = ("A", "M", "W")


def rebuild_all(limit: int = 1000, countries: list[str] | None = None) -> None:
    with app_db() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM ranking_entries")
            cur.execute("DELETE FROM ranking_meta")
        conn.commit()

        for metric in METRICS:
            for gender in GENDERS:
                _build_metric(conn, metric, "world", gender, limit)
            print(f"  рейтинг {metric} готов")

        # Страновые срезы — только по общему зачёту, иначе таблица разрастается.
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.iso2, count(*) AS n
                FROM athlete_profiles p
                JOIN events e ON e.slug = p.home_slug
                JOIN countries c ON c.code = e.country_code
                WHERE c.iso2 IS NOT NULL
                GROUP BY c.iso2 HAVING count(*) >= 50
                ORDER BY n DESC
                """
            )
            iso_list = [r[0] for r in cur.fetchall()]
        if countries:
            iso_list = [i for i in iso_list if i in countries]
        for iso2 in iso_list:
            for metric in ("runs", "locations", "fastest", "age_grade", "volunteering", "p_index"):
                _build_metric(conn, metric, f"country:{iso2}", "A", limit)
        print(f"  страновые срезы: {len(iso_list)}")
    print("рейтинги перестроены")


def _build_metric(conn, metric: str, scope: str, gender: str, limit: int) -> None:
    spec = METRICS[metric]
    order = "DESC" if spec["desc"] else "ASC"
    where = [spec["min"]]
    params: list = []

    if gender != "A":
        where.append("p.gender = %s")
        params.append(gender)
    if scope.startswith("country:"):
        where.append("c.iso2 = %s")
        params.append(scope.split(":", 1)[1])

    # Скрытые по просьбе бегуны не попадают в публичные витрины.
    where.append("NOT EXISTS (SELECT 1 FROM athlete_optouts o WHERE o.athlete_id = p.athlete_id)")
    where_sql = " AND ".join(f"({w})" for w in where)

    sql = f"""
        WITH pool AS (
            SELECT p.athlete_id, p.name, ({spec['expr']}) AS value
            FROM athlete_profiles p
            LEFT JOIN events e ON e.slug = p.home_slug
            LEFT JOIN countries c ON c.code = e.country_code
            WHERE {where_sql}
        ), ranked AS (
            SELECT athlete_id, name, value,
                   rank() OVER (ORDER BY value {order}) AS rnk
            FROM pool
        )
        INSERT INTO ranking_entries (metric, scope, gender, rank, athlete_id, athlete_name, value)
        SELECT %s, %s, %s, rnk, athlete_id, name, value FROM ranked WHERE rnk <= %s
    """
    with conn.cursor() as cur:
        cur.execute(sql, [*params, metric, scope, gender, limit])
        cur.execute(
            f"""
            SELECT count(*) FROM athlete_profiles p
            LEFT JOIN events e ON e.slug = p.home_slug
            LEFT JOIN countries c ON c.code = e.country_code
            WHERE {where_sql}
            """,
            params,
        )
        total = cur.fetchone()[0]
        cur.execute(
            """
            INSERT INTO ranking_meta (metric, scope, gender, total, built_at)
            VALUES (%s, %s, %s, %s, now())
            ON CONFLICT (metric, scope, gender) DO UPDATE
               SET total = EXCLUDED.total, built_at = now()
            """,
            (metric, scope, gender, total),
        )
    conn.commit()


def athlete_rank(metric: str, athlete_id: int, scope: str = "world", gender: str = "A") -> dict | None:
    """Точное место конкретного бегуна — считается по своей базе, быстро."""
    spec = METRICS.get(metric)
    if spec is None:
        return None
    where = [spec["min"]]
    params: list = []
    if gender != "A":
        where.append("p.gender = %s")
        params.append(gender)
    if scope.startswith("country:"):
        where.append("c.iso2 = %s")
        params.append(scope.split(":", 1)[1])
    where_sql = " AND ".join(f"({w})" for w in where)

    with app_db() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""
            WITH pool AS (
                SELECT p.athlete_id, ({spec['expr']}) AS value
                FROM athlete_profiles p
                LEFT JOIN events e ON e.slug = p.home_slug
                LEFT JOIN countries c ON c.code = e.country_code
                WHERE {where_sql}
            )
            SELECT (SELECT count(*) FROM pool) AS total,
                   (SELECT count(*) + 1 FROM pool
                     WHERE value {'>' if spec['desc'] else '<'} (SELECT value FROM pool WHERE athlete_id = %s)
                   ) AS rank,
                   (SELECT value FROM pool WHERE athlete_id = %s) AS value
            """,
            [*params, athlete_id, athlete_id],
        )
        row = cur.fetchone()
    if row is None or row["value"] is None:
        return None
    return {"metric": metric, "rank": row["rank"], "total": row["total"], "value": row["value"]}
