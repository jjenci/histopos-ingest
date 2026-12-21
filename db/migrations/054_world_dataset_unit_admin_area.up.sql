-- Puerto a DataMaps del refactor del modelo `world.*` hecho en worldgeo
-- (migración 002 de ese repo, 2026-09-07). Los dos esquemas habían divergido y
-- `pg_dump -n world` había dejado de servir para traer datos de allí a aquí.
--
-- Qué cambia y por qué:
--
--   1. La unidad de trabajo real es la partición (fuente, país, nivel): 715 sólo en
--      geoBoundaries gbOpen, cada una descargable, licenciable y recargable aparte.
--   2. La licencia NO es propiedad de la fuente: ~36 % del corpus gbOpen lleva copyleft
--      de base de datos (ODbL, CC BY-SA) aunque la web anuncie CC-BY 4.0. La puerta de
--      licencia baja de `world.source` a `world.dataset_unit`, que es la granularidad a
--      la que DataMaps tiene que acreditar lo que dibuja.
--   3. Hay hasta 6 niveles (ADM0..ADM5) y no son comparables entre países: una tabla por
--      nivel (`region`/`subregion`) no escala. Se unifican en `world.admin_area`.
--
-- El modelo electoral (`geo.*`) no se toca. La app hoy sólo consume ADM0
-- (`world.country_boundary`, con su `geom_simple` generada de la migración 031) y el
-- catálogo `world.source`: ninguna consulta usaba `region`/`subregion`.

-- ── La partición hecha tabla ────────────────────────────────────────────────
-- iso3 NULL identifica una unidad GLOBAL (ficheros mundiales por nivel: CGAZ, Natural
-- Earth); con iso3, una unidad país×nivel (el patrón de gbOpen / gbHumanitarian).
CREATE TABLE IF NOT EXISTS world.dataset_unit (
    id               serial PRIMARY KEY,
    source_id        text     NOT NULL REFERENCES world.source(source_id) ON DELETE CASCADE,
    iso3             char(3),
    level            smallint NOT NULL,

    -- Puerta de licencia por unidad (obligatoria, como en world.source)
    license          text NOT NULL,
    license_url      text,
    license_class    text NOT NULL DEFAULT 'desconocida',
    attribution      text NOT NULL,

    -- Procedencia declarada por la fuente para ESTA unidad
    year_represented smallint,
    build_date       date,
    download_url     text,
    boundary_source  text,

    -- Estado del ciclo de carga
    status           text NOT NULL DEFAULT 'pendiente',
    status_detail    text,
    file_sha256      text,
    file_bytes       bigint,
    feature_count    integer,
    retrieved_at     timestamptz,
    loaded_at        timestamptz,

    notes            text,
    creado_en        timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT uq_dataset_unit UNIQUE NULLS NOT DISTINCT (source_id, iso3, level),
    CONSTRAINT ck_dataset_unit_level  CHECK (level BETWEEN 0 AND 5),
    CONSTRAINT ck_dataset_unit_iso3   CHECK (iso3 IS NULL OR iso3 ~ '^[A-Z]{3}$'),
    CONSTRAINT ck_dataset_unit_lic    CHECK (btrim(license) <> '' AND btrim(attribution) <> ''),
    CONSTRAINT ck_dataset_unit_class  CHECK (
        license_class IN ('permisiva', 'share_alike', 'no_comercial', 'desconocida')),
    CONSTRAINT ck_dataset_unit_status CHECK (
        status IN ('pendiente', 'descargado', 'cargado', 'excluido', 'error'))
);

CREATE INDEX IF NOT EXISTS ix_dataset_unit_source ON world.dataset_unit (source_id, level);
CREATE INDEX IF NOT EXISTS ix_dataset_unit_iso3   ON world.dataset_unit (iso3);
CREATE INDEX IF NOT EXISTS ix_dataset_unit_status ON world.dataset_unit (status);
CREATE INDEX IF NOT EXISTS ix_dataset_unit_class  ON world.dataset_unit (license_class);

-- ── Áreas administrativas unificadas (ADM1..ADM5) ───────────────────────────
-- ADM0 se queda en world.country_boundary: su identidad es ISO y la app la sirve por
-- `geom_simple` (columna generada, migración 031).
CREATE TABLE IF NOT EXISTS world.admin_area (
    id                bigserial PRIMARY KEY,
    dataset_unit_id   integer  NOT NULL REFERENCES world.dataset_unit(id) ON DELETE CASCADE,
    source_id         text     NOT NULL REFERENCES world.source(source_id) ON DELETE CASCADE,
    source_code       text     NOT NULL,
    level             smallint NOT NULL,
    country_id        smallint REFERENCES world.country(id) ON DELETE SET NULL,
    parent_id         bigint   REFERENCES world.admin_area(id) ON DELETE SET NULL,
    name              text     NOT NULL,
    iso_3166_2        text,
    geom              geometry(MultiPolygon, 4326) NOT NULL,
    geom_simplificada geometry(MultiPolygon, 4326),
    simplify_tolerance double precision,
    creado_en         timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT uq_admin_area_source UNIQUE (source_id, source_code),
    CONSTRAINT ck_admin_area_level  CHECK (level BETWEEN 0 AND 5),
    CONSTRAINT ck_admin_area_parent CHECK (parent_id IS NULL OR parent_id <> id)
);

CREATE INDEX IF NOT EXISTS ix_admin_area_geom        ON world.admin_area USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_admin_area_geom_simpl  ON world.admin_area USING GIST (geom_simplificada)
    WHERE geom_simplificada IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_admin_area_unit        ON world.admin_area (dataset_unit_id);
CREATE INDEX IF NOT EXISTS ix_admin_area_source_lvl  ON world.admin_area (source_id, level);
CREATE INDEX IF NOT EXISTS ix_admin_area_country_lvl ON world.admin_area (country_id, level);
CREATE INDEX IF NOT EXISTS ix_admin_area_parent      ON world.admin_area (parent_id);

-- Procedencia también para ADM0.
ALTER TABLE world.country_boundary
    ADD COLUMN IF NOT EXISTS dataset_unit_id integer REFERENCES world.dataset_unit(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS ix_country_boundary_unit ON world.country_boundary (dataset_unit_id);

-- ── Migración de datos: region (ADM1) + subregion (ADM2) → admin_area ───────
-- Una unidad GLOBAL por (fuente, nivel) con datos, heredando licencia y atribución de
-- world.source, que era la única granularidad disponible hasta ahora.
INSERT INTO world.dataset_unit (
    source_id, iso3, level, license, license_url, license_class, attribution,
    status, retrieved_at, loaded_at, notes
)
SELECT s.source_id,
       NULL,
       lv.level,
       s.license,
       s.license_url,
       CASE
           WHEN s.license ILIKE '%odbl%' OR s.license ILIKE '%-sa%'
             OR s.license ILIKE '%share%'            THEN 'share_alike'
           WHEN s.license ILIKE '%-nc%' OR s.license ILIKE '%non-commercial%'
             OR s.license ILIKE '%no comercial%'     THEN 'no_comercial'
           WHEN s.license ILIKE '%cc%by%' OR s.license ILIKE '%cc0%'
             OR s.license ILIKE '%public domain%'
             OR s.license ILIKE '%dominio p%blico%'  THEN 'permisiva'
           ELSE 'desconocida'
       END,
       s.attribution,
       'cargado',
       s.retrieved_at,
       s.retrieved_at,
       'Unidad global creada por la migración 054 para los datos ya cargados.'
FROM world.source s
CROSS JOIN (VALUES (0), (1), (2)) AS lv(level)
WHERE (lv.level = 0 AND EXISTS (SELECT 1 FROM world.country_boundary b WHERE b.source_id = s.source_id))
   OR (lv.level = 1 AND EXISTS (SELECT 1 FROM world.region r          WHERE r.source_id = s.source_id))
   OR (lv.level = 2 AND EXISTS (SELECT 1 FROM world.subregion sr      WHERE sr.source_id = s.source_id))
ON CONFLICT DO NOTHING;

UPDATE world.country_boundary b
SET dataset_unit_id = u.id
FROM world.dataset_unit u
WHERE u.source_id = b.source_id AND u.iso3 IS NULL AND u.level = 0
  AND b.dataset_unit_id IS DISTINCT FROM u.id;

INSERT INTO world.admin_area (
    dataset_unit_id, source_id, source_code, level, country_id, name, iso_3166_2,
    geom, creado_en
)
SELECT u.id, r.source_id, r.source_code, 1, r.country_id, r.name, r.iso_3166_2,
       r.geom, r.creado_en
FROM world.region r
JOIN world.dataset_unit u
  ON u.source_id = r.source_id AND u.iso3 IS NULL AND u.level = 1
ON CONFLICT (source_id, source_code) DO NOTHING;

INSERT INTO world.admin_area (
    dataset_unit_id, source_id, source_code, level, country_id, name, geom, creado_en
)
SELECT u.id, s.source_id, s.source_code, 2, s.country_id, s.name, s.geom, s.creado_en
FROM world.subregion s
JOIN world.dataset_unit u
  ON u.source_id = s.source_id AND u.iso3 IS NULL AND u.level = 2
ON CONFLICT (source_id, source_code) DO NOTHING;

-- Jerarquía ADM2 → ADM1 ya resuelta: se traslada por source_code, sin recalcular.
UPDATE world.admin_area a
SET parent_id = p.id
FROM world.subregion s
JOIN world.region r     ON r.id = s.region_id
JOIN world.admin_area p ON p.source_id = r.source_id AND p.source_code = r.source_code
                       AND p.level = 1
WHERE a.level = 2 AND a.source_id = s.source_id AND a.source_code = s.source_code;

UPDATE world.dataset_unit u
SET feature_count = (SELECT count(*) FROM world.admin_area a WHERE a.dataset_unit_id = u.id)
WHERE u.level > 0;

UPDATE world.dataset_unit u
SET feature_count = (SELECT count(*) FROM world.country_boundary b WHERE b.dataset_unit_id = u.id)
WHERE u.level = 0;

DROP TABLE IF EXISTS world.subregion;
DROP TABLE IF EXISTS world.region;

-- ── Documentación en el propio esquema ─────────────────────────────────────
COMMENT ON TABLE world.dataset_unit IS
    'Partición (fuente, país, nivel) hecha tabla: unidad de descarga, de licencia y de estado. '
    'iso3 NULL = unidad global (fichero mundial por nivel, p.ej. CGAZ o Natural Earth).';
COMMENT ON COLUMN world.dataset_unit.license_class IS
    'Clasificación de la licencia para la puerta: permisiva | share_alike (ODbL, CC BY-SA) | '
    'no_comercial (bloqueada siempre) | desconocida (bloqueada siempre).';
COMMENT ON COLUMN world.dataset_unit.status IS
    'pendiente → descargado → cargado; excluido = rechazada por la puerta de licencia; error.';
COMMENT ON TABLE world.admin_area IS
    'Áreas administrativas de cualquier nivel (ADM1..ADM5) por fuente. Sustituye a '
    'world.region (ADM1) y world.subregion (ADM2). ADM0 sigue en world.country_boundary.';
COMMENT ON COLUMN world.admin_area.level IS
    'Nivel administrativo 1..5. OJO: los niveles NO son comparables entre países '
    '(ADM2 es condado en EE. UU., provincia en España y distrito en India).';
COMMENT ON COLUMN world.admin_area.geom_simplificada IS
    'Simplificación POR POLÍGONO para render web. No es GENERATED como '
    'country_boundary.geom_simple porque la tolerancia útil depende del nivel (un municipio '
    'no se simplifica como un país) y una columna generada exige expresión fija. Además no '
    'preserva la topología ENTRE vecinos: para teselas, TopoJSON o tippecanoe → PMTiles.';
