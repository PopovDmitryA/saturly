-- 004_aliases.sql — соответствие идентификаторов площадок.
--
-- В результатах идентификатор площадки производен от её названия
-- («Bushy Park» -> bushy-park), а в справочнике используется канонический
-- адресный идентификатор (bushy). Совпадают они далеко не всегда, поэтому
-- держим явную таблицу соответствий: она строится сопоставлением названий
-- и один раз проверяется глазами.

CREATE TABLE IF NOT EXISTS event_aliases (
    alias  text PRIMARY KEY,          -- как площадка названа в результатах
    slug   text NOT NULL REFERENCES events(slug) ON DELETE CASCADE,
    source text NOT NULL DEFAULT 'name_match'
);

CREATE INDEX IF NOT EXISTS ix_event_aliases_slug ON event_aliases (slug);
