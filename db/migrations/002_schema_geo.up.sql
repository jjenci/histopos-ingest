-- Geometrías oficiales del IGN (SRID 4326, lon/lat WGS84).
-- Polígonos almacenados como MultiPolygon para tolerar islas y enclaves.

CREATE TABLE geo.comunidad_autonoma (
    id          smallserial PRIMARY KEY,
    codigo      char(2)     NOT NULL UNIQUE,            -- INE: 01..19
    nombre      text        NOT NULL,
    geom        geometry(MultiPolygon, 4326) NOT NULL,
    creado_en   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE geo.provincia (
    id              smallserial PRIMARY KEY,
    codigo_ine      char(2)     NOT NULL UNIQUE,        -- INE: 01..52
    nombre          text        NOT NULL,
    ca_id           smallint    NOT NULL REFERENCES geo.comunidad_autonoma(id),
    -- escaños al Congreso (asignación electoral 2023; revisable por elección si cambia).
    escanos_congreso smallint   NOT NULL DEFAULT 0,
    geom            geometry(MultiPolygon, 4326) NOT NULL,
    creado_en       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE geo.municipio (
    id              serial      PRIMARY KEY,
    codigo_ine      char(5)     NOT NULL UNIQUE,        -- INE: 2 prov + 3 muni
    nombre          text        NOT NULL,
    provincia_id    smallint    NOT NULL REFERENCES geo.provincia(id),
    poblacion       integer,
    geom            geometry(MultiPolygon, 4326) NOT NULL,
    creado_en       timestamptz NOT NULL DEFAULT now()
);

COMMENT ON COLUMN geo.provincia.escanos_congreso IS
    'Escaños asignados a la circunscripción para Generales. Ceuta/Melilla = 1; resto según LOREG.';
