-- 001_core.sql — справочники и агрегаты площадок.
-- Заполняются ETL из источника результатов; приложение читает только отсюда,
-- чтобы страницы не ходили в таблицу на 114 млн строк.

CREATE TABLE IF NOT EXISTS countries (
    code        integer PRIMARY KEY,
    name        text NOT NULL,
    iso2        text,
    site_url    text,
    bounds      jsonb
);

CREATE TABLE IF NOT EXISTS events (
    slug                text PRIMARY KEY,
    name                text NOT NULL,
    short_name          text,
    location            text,
    country_code        integer REFERENCES countries(code),
    -- 1 = обычный 5 км, 2 = юниорский 2 км. Дистанции разные, смешивать статистику нельзя.
    series              smallint NOT NULL DEFAULT 1,
    lat                 double precision,
    lon                 double precision,
    -- active — есть в текущем справочнике площадок; historical — встречается только в истории результатов.
    status              text NOT NULL DEFAULT 'active',
    first_run_date      date,
    last_run_date       date,
    events_held         integer NOT NULL DEFAULT 0,
    total_finishes      bigint  NOT NULL DEFAULT 0,
    distinct_finishers  bigint  NOT NULL DEFAULT 0,
    avg_attendance      numeric(8, 1),
    max_attendance      integer,
    max_attendance_date date,
    median_time_sec     integer,
    updated_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_events_country ON events (country_code);
CREATE INDEX IF NOT EXISTS ix_events_series_status ON events (series, status);
CREATE INDEX IF NOT EXISTS ix_events_geo ON events (lat, lon) WHERE lat IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_events_name_trgm ON events USING gin (lower(name) gin_trgm_ops);

-- Зал славы площадки: топ-N результатов за всю историю, отдельно по полу.
CREATE TABLE IF NOT EXISTS event_top_times (
    slug            text NOT NULL REFERENCES events(slug) ON DELETE CASCADE,
    gender          char(1) NOT NULL,          -- M | W | A (all)
    rank            integer NOT NULL,
    athlete_id      bigint NOT NULL,
    athlete_name    text,
    finish_time_sec integer NOT NULL,
    age_grade       numeric(5, 2),
    run_date        date,
    PRIMARY KEY (slug, gender, rank)
);

-- Топ по возрастному рейтингу (age grade) — «зал славы» для не-элитных возрастов.
CREATE TABLE IF NOT EXISTS event_top_age_grade (
    slug            text NOT NULL REFERENCES events(slug) ON DELETE CASCADE,
    gender          char(1) NOT NULL,
    rank            integer NOT NULL,
    athlete_id      bigint NOT NULL,
    athlete_name    text,
    age_grade       numeric(5, 2) NOT NULL,
    finish_time_sec integer,
    run_date        date,
    PRIMARY KEY (slug, gender, rank)
);

-- Самые частые участники площадки (клуб завсегдатаев).
CREATE TABLE IF NOT EXISTS event_top_attendance (
    slug         text NOT NULL REFERENCES events(slug) ON DELETE CASCADE,
    rank         integer NOT NULL,
    athlete_id   bigint NOT NULL,
    athlete_name text,
    runs         integer NOT NULL,
    PRIMARY KEY (slug, rank)
);

-- Каждый состоявшийся старт площадки: посещаемость и времена.
CREATE TABLE IF NOT EXISTS event_days (
    slug        text NOT NULL REFERENCES events(slug) ON DELETE CASCADE,
    run_date    date NOT NULL,
    run_number  integer,
    finishers   integer NOT NULL,
    fastest_sec integer,
    median_sec  integer,
    PRIMARY KEY (slug, run_date)
);

CREATE INDEX IF NOT EXISTS ix_event_days_date ON event_days (run_date DESC);

-- Описания трасс (что за площадка, где, как бежать) — из публичных страниц площадок.
CREATE TABLE IF NOT EXISTS event_content (
    slug          text NOT NULL REFERENCES events(slug) ON DELETE CASCADE,
    section_key   text NOT NULL,
    heading       text,
    body          text,
    position      integer NOT NULL DEFAULT 0,
    PRIMARY KEY (slug, section_key)
);
