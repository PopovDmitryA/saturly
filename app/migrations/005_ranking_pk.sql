-- 005_ranking_pk.sql — первичный ключ рейтинга по бегуну, а не по месту.
--
-- Место (rank) считается функцией RANK(): при ничьей два бегуна получают одно
-- и то же место (так и должно быть — ничьи делят место, следующее пропускается).
-- Значит rank НЕ уникален и не может быть частью первичного ключа. Уникален
-- бегун в пределах (метрика, срез, пол).

ALTER TABLE ranking_entries DROP CONSTRAINT IF EXISTS ranking_entries_pkey;
ALTER TABLE ranking_entries
    ADD CONSTRAINT ranking_entries_pkey PRIMARY KEY (metric, scope, gender, athlete_id);

CREATE INDEX IF NOT EXISTS ix_ranking_rank ON ranking_entries (metric, scope, gender, rank);
