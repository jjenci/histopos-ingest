-- Dataset estandarizado de países y regiones del mundo con sus fronteras.
-- Esquema INDEPENDIENTE del modelo electoral (geo.*): no lo toca ni depende de él.
-- Producido por el proyecto `worldgeo` (multi-fuente, con puerta de licencia).
-- Los datos se cargan aparte (ver docs/world-dataset.md); esta migración sólo crea
-- la estructura, de forma idempotente para convivir con una carga previa.

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE SCHEMA IF NOT EXISTS world;

-- Registro de fuentes (puerta de licencia: license y attribution obligatorias).
CREATE TABLE IF NOT EXISTS world.source (
    source_id    text PRIMARY KEY,
    name         text NOT NULL,
    provider     text NOT NULL,
    license      text NOT NULL,
    license_url  text,
    attribution  text NOT NULL,
    homepage_url text,
    version      text,
    retrieved_at timestamptz,
    raw_format   text,
    notes        text,
    updated_at   timestamptz NOT NULL DEFAULT now()
);

-- ADM0: país canónico por código ISO 3166-1.
CREATE TABLE IF NOT EXISTS world.country (
    id            smallserial PRIMARY KEY,
    iso_a2        char(2) UNIQUE NOT NULL,
    iso_a3        char(3) UNIQUE NOT NULL,
    iso_num       char(3),
    name_en       text NOT NULL,
    name_es       text,
    name_official text,
    continent     text,
    region_un     text,
    subregion     text,
    creado_en     timestamptz NOT NULL DEFAULT now()
);

-- Geometría de país por fuente.
CREATE TABLE IF NOT EXISTS world.country_boundary (
    country_id  smallint NOT NULL REFERENCES world.country(id) ON DELETE CASCADE,
    source_id   text     NOT NULL REFERENCES world.source(source_id) ON DELETE CASCADE,
    source_code text,
    simplified  boolean  NOT NULL DEFAULT false,
    geom        geometry(MultiPolygon, 4326) NOT NULL,
    creado_en   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (country_id, source_id)
);

-- ADM1: regiones por fuente (ISO 3166-2 cuando exista).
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

-- ADM2: subregiones por fuente (padre ADM1 por contención espacial).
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

CREATE INDEX IF NOT EXISTS ix_country_boundary_geom ON world.country_boundary USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_region_geom           ON world.region           USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_subregion_geom        ON world.subregion        USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_region_country    ON world.region    (country_id);
CREATE INDEX IF NOT EXISTS ix_subregion_country ON world.subregion (country_id);
CREATE INDEX IF NOT EXISTS ix_subregion_region  ON world.subregion (region_id);
CREATE INDEX IF NOT EXISTS ix_country_boundary_source ON world.country_boundary (source_id);
CREATE INDEX IF NOT EXISTS ix_region_source           ON world.region           (source_id);
CREATE INDEX IF NOT EXISTS ix_subregion_source        ON world.subregion        (source_id);
