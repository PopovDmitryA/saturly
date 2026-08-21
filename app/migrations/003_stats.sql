-- 003_stats.sql — кеш профилей, рейтинги, мировые сводки.

-- Профиль бегуна считается по запросу из источника и кладётся сюда.
-- Это позволяет не пересчитывать 5,5 млн профилей заранее, но иметь их для рейтингов.
CREATE TABLE IF NOT EXISTS athlete_profiles (
    athlete_id        bigint PRIMARY KEY,
    name              text,
    age_category      text,
    gender            char(1),                 -- M | W | NULL
    total_runs        integer NOT NULL DEFAULT 0,
    total_events      integer NOT NULL DEFAULT 0,
    total_countries   integer NOT NULL DEFAULT 0,
    first_run_date    date,
    last_run_date     date,
    pb_sec            integer,
    pb_slug           text,
    pb_date           date,
    best_age_grade    numeric(5, 2),
    avg_age_grade     numeric(5, 2),
    volunteer_credits integer NOT NULL DEFAULT 0,
    volunteer_roles   integer NOT NULL DEFAULT 0,
    p_index           integer NOT NULL DEFAULT 0,
    v_index           integer NOT NULL DEFAULT 0,
    wilson_index      integer NOT NULL DEFAULT 0,
    wilson_floating   integer NOT NULL DEFAULT 0,
    tourist_quotient  numeric(5, 4),
    longest_streak    integer NOT NULL DEFAULT 0,
    current_streak    integer NOT NULL DEFAULT 0,
    home_slug         text,
    home_runs         integer,
    wins              integer NOT NULL DEFAULT 0,
    total_time_sec    bigint NOT NULL DEFAULT 0,
    junior_runs       integer NOT NULL DEFAULT 0,
    computed_at       timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_profiles_computed ON athlete_profiles (computed_at);
CREATE INDEX IF NOT EXISTS ix_profiles_runs ON athlete_profiles (total_runs DESC);

-- Рейтинги. Строки лежат готовыми: витрина только читает нужный срез.
-- scope: world | country:<iso2> | event:<slug>
-- Место (rank) не уникально: при ничьей два бегуна делят место. Поэтому
-- первичный ключ — по бегуну, а место лежит обычной колонкой с индексом.
CREATE TABLE IF NOT EXISTS ranking_entries (
    metric       text NOT NULL,
    scope        text NOT NULL,
    gender       char(1) NOT NULL DEFAULT 'A',
    rank         integer NOT NULL,
    athlete_id   bigint NOT NULL,
    athlete_name text,
    value        numeric(14, 4) NOT NULL,
    value_text   text,
    extra        jsonb,
    PRIMARY KEY (metric, scope, gender, athlete_id)
);

CREATE INDEX IF NOT EXISTS ix_ranking_athlete ON ranking_entries (athlete_id);
CREATE INDEX IF NOT EXISTS ix_ranking_rank ON ranking_entries (metric, scope, gender, rank);

-- Метаданные рейтинга: когда собран, сколько всего участников, порог входа.
CREATE TABLE IF NOT EXISTS ranking_meta (
    metric      text NOT NULL,
    scope       text NOT NULL,
    gender      char(1) NOT NULL DEFAULT 'A',
    total       bigint NOT NULL DEFAULT 0,
    threshold   numeric(14, 4),
    built_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (metric, scope, gender)
);

-- Мировая сводка последней субботы и другие «живые» цифры.
CREATE TABLE IF NOT EXISTS world_snapshots (
    key        text PRIMARY KEY,
    payload    jsonb NOT NULL,
    built_at   timestamptz NOT NULL DEFAULT now()
);

-- Универсальный кеш (работает и без Redis).
CREATE TABLE IF NOT EXISTS cache_entries (
    key        text PRIMARY KEY,
    payload    jsonb NOT NULL,
    expires_at timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_cache_expires ON cache_entries (expires_at);

-- Покрытие данных: честная страница «сколько у нас собрано».
CREATE TABLE IF NOT EXISTS coverage_stats (
    key        text PRIMARY KEY,
    value      bigint NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
