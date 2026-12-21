-- Reversa de 054: vuelve a world.region (ADM1) + world.subregion (ADM2), la forma que
-- creó la migración 025. Los niveles ADM3..ADM5 no tienen destino en el modelo antiguo:
-- se pierden.

CREATE TABLE IF NOT EXISTS world.region (
    id          serial PRIMARY KEY,
    country_id  smallint REFERENCES world.country(id) ON DELETE SET NULL,
    source_id   text NOT NULL REFERENCES world.source(source_id) ON DELETE CASCADE,
    source_code text NOT NULL,
    iso_3166_2  text,
    name        text NOT NULL,
    geom        geometry(MultiPolygon, 4326) NOT NULL,
    creado_en   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_id, source_code)
);

CREATE TABLE IF NOT EXISTS world.subregion (
    id          serial PRIMARY KEY,
    country_id  smallint REFERENCES world.country(id) ON DELETE SET NULL,
    region_id   integer  REFERENCES world.region(id) ON DELETE SET NULL,
    source_id   text NOT NULL REFERENCES world.source(source_id) ON DELETE CASCADE,
    source_code text NOT NULL,
    name        text NOT NULL,
    geom        geometry(MultiPolygon, 4326) NOT NULL,
    creado_en   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_id, source_code)
);

INSERT INTO world.region
    (country_id, source_id, source_code, iso_3166_2, name, geom, creado_en)
SELECT a.country_id, a.source_id, a.source_code, a.iso_3166_2, a.name, a.geom, a.creado_en
FROM world.admin_area a
WHERE a.level = 1
ON CONFLICT (source_id, source_code) DO NOTHING;

INSERT INTO world.subregion
    (country_id, region_id, source_id, source_code, name, geom, creado_en)
SELECT a.country_id, r.id, a.source_id, a.source_code, a.name, a.geom, a.creado_en
FROM world.admin_area a
LEFT JOIN world.admin_area p ON p.id = a.parent_id
LEFT JOIN world.region r ON r.source_id = p.source_id AND r.source_code = p.source_code
WHERE a.level = 2
ON CONFLICT (source_id, source_code) DO NOTHING;

CREATE INDEX IF NOT EXISTS ix_region_geom       ON world.region    USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_subregion_geom    ON world.subregion USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_region_country    ON world.region    (country_id);
CREATE INDEX IF NOT EXISTS ix_subregion_country ON world.subregion (country_id);
CREATE INDEX IF NOT EXISTS ix_subregion_region  ON world.subregion (region_id);
CREATE INDEX IF NOT EXISTS ix_region_source     ON world.region    (source_id);
CREATE INDEX IF NOT EXISTS ix_subregion_source  ON world.subregion (source_id);

DROP INDEX IF EXISTS world.ix_country_boundary_unit;
ALTER TABLE world.country_boundary DROP COLUMN IF EXISTS dataset_unit_id;

DROP TABLE IF EXISTS world.admin_area;
DROP TABLE IF EXISTS world.dataset_unit;
