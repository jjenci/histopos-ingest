-- Revierte el nivel subregión ONU (055).
DELETE FROM geo.nivel WHERE key = 'subregion';
UPDATE geo.nivel SET depth = -2 WHERE key = 'supranacional';

DROP MATERIALIZED VIEW IF EXISTS world.subregion_boundary;

DROP INDEX IF EXISTS world.ix_country_subregion;
UPDATE world.country SET continent = NULL, region_un = NULL, subregion = NULL;
ALTER TABLE world.country DROP COLUMN IF EXISTS subregion_code;

DROP TABLE IF EXISTS world.subregion;
