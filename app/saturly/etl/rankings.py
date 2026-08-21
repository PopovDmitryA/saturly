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
           count(*) FILTER (WHERE r.event_slug LIKE '%junior%')          AS junior_runs,
           min(r.run_date)                                                AS first_run_date,
           max(r.run_date)                                                AS last_run_date,
           min(r.finish_time_sec) FILTER (WHERE r.event_slug NOT LIKE '%junior%') AS pb_sec,
           sum(r.finish_time_sec)                                         AS total_time_sec,
           count(*) FILTER (WHERE r.position = 1)                         AS wins,
           max(nullif(rtrim(r.age_grade, '%'), '')::numeric)
               FILTER (WHERE r.age_grade ~ '^[0-9.]+%?$')                 AS best_age_grade,
           avg(nullif(rtrim(r.age_grade, '%'), '')::numeric)
               FILTER (WHERE r.age_grade ~ '^[0-9.]+%?$')                 AS avg_age_grade
    FROM runs r
    GROUP BY r.athlete_id
    HAVING count(*) >= {min_runs}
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


def warm_profiles(limit: int | None = None, min_runs: int = 1, batch: int = 50000) -> None:
    """Перелить агрегаты бегунов из источника в нашу базу.

    Потоковый режим: каждый запрос источника COPY-ится в свою staging-таблицу
    нашей базы курсором, наружу за раз едет только batch строк. Тяжёлый мёрж
    четырёх наборов по athlete_id делает уже наша база — там есть диск.
    Так прогон масштабируется на все 8,4 млн профилей без роста памяти клиента.

    limit — только для быстрой отладки (берёт первые N бегунов из базового
    запроса); для полного прогона не задавать.
    """
    print(f"агрегаты бегунов: минимум {min_runs} финишей (потоковый режим)")

    with app_db() as appconn, appconn.cursor() as acur:
        acur.execute(
            """
            CREATE UNLOGGED TABLE IF NOT EXISTS stg_base (
                athlete_id bigint PRIMARY KEY, total_runs int, junior_runs int,
                first_run_date date, last_run_date date, pb_sec int,
                total_time_sec bigint, wins int, best_age_grade numeric, avg_age_grade numeric
            );
            CREATE UNLOGGED TABLE IF NOT EXISTS stg_tour (
                athlete_id bigint PRIMARY KEY, total_events int, total_countries int,
                p_index int, home_slug text, home_runs int
            );
            CREATE UNLOGGED TABLE IF NOT EXISTS stg_vol (
                athlete_id bigint PRIMARY KEY, credits int, roles int, v_index int
            );
            CREATE UNLOGGED TABLE IF NOT EXISTS stg_names (
                athlete_id bigint PRIMARY KEY, name text, age_category text, gender char(1)
            );
            TRUNCATE stg_base, stg_tour, stg_vol, stg_names;
            """
        )
        appconn.commit()

        base_sql = _SQL_BASE.format(min_runs=int(min_runs))
        if limit:
            base_sql += f"\n    LIMIT {int(limit)}"

        n = _stream_copy(
            appconn, acur, base_sql,
            "COPY stg_base FROM STDIN",
            batch=batch,
        )
        print(f"  база: {n} бегунов")

        _stream_copy(appconn, acur, _SQL_TOURING, "COPY stg_tour FROM STDIN", batch=batch)
        print("  туризм готов")

        # v-index считаем на лету из массива счётчиков ролей.
        def vol_transform(row):
            aid, credits, roles, counts = row
            v = 0
            for i, c in enumerate(sorted(counts or [], reverse=True), start=1):
                if c >= i:
                    v = i
                else:
                    break
            return (aid, credits or 0, roles or 0, v)

        _stream_copy(appconn, acur, _SQL_VOLUNTEER, "COPY stg_vol FROM STDIN", batch=batch, transform=vol_transform)
        print("  волонтёрство готово")

        from ..domain.common import gender_from_age_category

        def name_transform(row):
            aid, name, cat = row
            cat = (cat or "").strip() or None
            return (aid, (name or "").strip() or None, cat, gender_from_age_category(cat))

        _stream_copy(appconn, acur, _SQL_NAMES, "COPY stg_names FROM STDIN", batch=batch, transform=name_transform)
        print("  имена готовы")

        # Мёрж в нашей базе: base — ведущая таблица, остальные подтягиваем слева.
        acur.execute("TRUNCATE athlete_profiles")
        acur.execute(
            """
            INSERT INTO athlete_profiles (
                athlete_id, name, age_category, gender, total_runs, junior_runs, total_events,
                total_countries, first_run_date, last_run_date, pb_sec, best_age_grade, avg_age_grade,
                volunteer_credits, volunteer_roles, p_index, v_index, home_slug, home_runs, wins,
                total_time_sec, tourist_quotient
            )
            SELECT b.athlete_id, n.name, n.age_category, n.gender,
                   b.total_runs, b.junior_runs, coalesce(t.total_events, 0),
                   coalesce(t.total_countries, 0), b.first_run_date, b.last_run_date,
                   b.pb_sec, b.best_age_grade, round(b.avg_age_grade, 2),
                   coalesce(v.credits, 0), coalesce(v.roles, 0), coalesce(t.p_index, 0),
                   coalesce(v.v_index, 0), t.home_slug, t.home_runs, b.wins,
                   b.total_time_sec,
                   CASE WHEN b.total_runs > 0
                        THEN round(coalesce(t.total_events, 0)::numeric / b.total_runs, 4)
                        ELSE NULL END
            FROM stg_base b
            LEFT JOIN stg_tour t ON t.athlete_id = b.athlete_id
            LEFT JOIN stg_vol v ON v.athlete_id = b.athlete_id
            LEFT JOIN stg_names n ON n.athlete_id = b.athlete_id
            """
        )
        written = acur.rowcount
        acur.execute("DROP TABLE stg_base, stg_tour, stg_vol, stg_names")
        appconn.commit()
    print(f"агрегаты записаны: {written}")


def _stream_copy(appconn, acur, source_sql: str, copy_sql: str, *, batch: int, transform=None) -> int:
    """Прочитать запрос источника серверным курсором и COPY его в нашу базу.

    Память — O(batch): строки не накапливаются, а сразу уходят в COPY.
    """
    total = 0
    with source_db() as sconn, sconn.cursor(name="stream") as scur:
        scur.itersize = batch
        scur.execute(source_sql)
        with acur.copy(copy_sql) as copy:
            for row in scur:
                copy.write_row(transform(row) if transform else row)
                total += 1
    appconn.commit()
    return total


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
