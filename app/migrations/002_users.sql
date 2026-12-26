-- 002_users.sql — учётные записи, привязка профиля бегуна, приватность.

CREATE TABLE IF NOT EXISTS users (
    id            bigserial PRIMARY KEY,
    email         text UNIQUE,
    display_name  text,
    avatar_url    text,
    locale        text NOT NULL DEFAULT 'en',
    units         text NOT NULL DEFAULT 'metric',
    home_slug     text,
    is_admin      boolean NOT NULL DEFAULT false,
    profile_private boolean NOT NULL DEFAULT false,
    created_at    timestamptz NOT NULL DEFAULT now(),
    last_seen_at  timestamptz
);

-- Несколько способов входа на один аккаунт (google, email, strava).
CREATE TABLE IF NOT EXISTS auth_identities (
    id          bigserial PRIMARY KEY,
    user_id     bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider    text NOT NULL,
    provider_uid text NOT NULL,
    email       text,
    profile     jsonb,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider, provider_uid)
);

CREATE INDEX IF NOT EXISTS ix_auth_identities_user ON auth_identities (user_id);

-- Одноразовые ссылки для входа по почте.
CREATE TABLE IF NOT EXISTS magic_tokens (
    token_hash  text PRIMARY KEY,
    email       text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz NOT NULL,
    used_at     timestamptz,
    ip          text
);

CREATE INDEX IF NOT EXISTS ix_magic_tokens_expires ON magic_tokens (expires_at);

-- Сессии. Держим в базе, а не только в Redis: сайт должен подниматься без Redis.
CREATE TABLE IF NOT EXISTS sessions (
    id          text PRIMARY KEY,
    user_id     bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz NOT NULL,
    user_agent  text
);

CREATE INDEX IF NOT EXISTS ix_sessions_user ON sessions (user_id);
CREATE INDEX IF NOT EXISTS ix_sessions_expires ON sessions (expires_at);

-- Привязка профиля бегуна. Один профиль — один аккаунт, один аккаунт — один профиль.
CREATE TABLE IF NOT EXISTS athlete_links (
    user_id     bigint PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    athlete_id  bigint NOT NULL UNIQUE,
    -- claimed — введён вручную (как у всех конкурентов);
    -- strava — подтверждён совпадением активностей, даёт бейдж Verified runner.
    verified_by text NOT NULL DEFAULT 'claimed',
    verified_at timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- Подключение Strava для верификации и автопривязки.
CREATE TABLE IF NOT EXISTS strava_accounts (
    user_id       bigint PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    strava_id     bigint NOT NULL UNIQUE,
    access_token  text,
    refresh_token text,
    expires_at    timestamptz,
    scope         text,
    athlete_name  text,
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- Цели на год.
CREATE TABLE IF NOT EXISTS user_goals (
    id         bigserial PRIMARY KEY,
    user_id    bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    year       integer NOT NULL,
    kind       text NOT NULL,
    target     integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, year, kind)
);

-- Приватные заметки к своим стартам.
CREATE TABLE IF NOT EXISTS run_notes (
    user_id    bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    slug       text NOT NULL,
    run_date   date NOT NULL,
    note       text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, slug, run_date)
);

-- Подписка на запуск (переезжает с посадочной страницы).
CREATE TABLE IF NOT EXISTS subscribers (
    email      text PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    country    text,
    source     text
);

-- Запросы на скрытие из публичных разделов (GDPR: право на возражение).
CREATE TABLE IF NOT EXISTS privacy_requests (
    id         bigserial PRIMARY KEY,
    athlete_id bigint,
    email      text,
    kind       text NOT NULL DEFAULT 'opt_out',
    status     text NOT NULL DEFAULT 'new',
    note       text,
    created_at timestamptz NOT NULL DEFAULT now(),
    handled_at timestamptz
);

-- Атлеты, скрытые из публичных витрин по их просьбе.
CREATE TABLE IF NOT EXISTS athlete_optouts (
    athlete_id bigint PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now()
);
