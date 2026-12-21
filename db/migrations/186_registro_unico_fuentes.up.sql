-- Fase 6 (I1): un solo registro de fuentes y una sola licencia efectiva.
--
-- Hasta aquí había tres registros: `raw.raw_sources` (con los cuatro indicadores de licencia),
-- `world.source` (las cartografías modernas, sin indicadores) y `hist.source` (las fuentes del
-- histórico, seis de ellas sin fila en el registro). La app leía cada uno por su lado. Desde esta
-- migración, toda fuente tiene su fila en `raw.raw_sources` y los otros dos apuntan a ella:
--
--   · `raw.raw_sources.licencia_spdx`: el identificador SPDX de la licencia, si lo tiene.
--   · Ocho fuentes nuevas en el registro (las mismas filas en `ingest/catalogs/phase1_spain_sources.csv`,
--     que es quien las mantiene con `catalog-load`): las cartografías de `world.source`, ONU M49,
--     Wikidata, FRUS, lo editorial de DataMaps y el informe Lytton. Sus licencias se aceptan como
--     `inferida` (§ E.1 del plan de la fase 6): hoy ya se sirven y sus licencias son las canónicas,
--     cada una con la URL de su licencia en el texto. El informe Lytton queda CERRADO (indicadores a
--     NULL, `candidate`): su licencia no consta y su clasificación es una decisión del dueño.
--   · `world.source.raw_source_id` y `hist.source.raw_source_id` obligatorios.
--   · `raw.fuente_autoridad`: qué fuente manda en cada aspecto (nombre, geometría, fecha), lo que
--     hasta ahora estaba escrito en el código (`AUTORIDAD_FECHAS`, el CASE de `queries.ts` y el de
--     `geo.asentamiento_mapa`).
--   · `raw.v_fuente` y `raw.v_licencia_efectiva`: lo que la app lee (contrato `f6/contrato-bd.md`).
--
-- No cambia nada de lo que hoy se sirve: ninguna vista ni función existente se toca.
--
-- LOCKS. ALTER TABLE sobre `raw.raw_sources` (~80 filas), `world.source` (4) y `hist.source` (11):
-- ACCESS EXCLUSIVE de milisegundos sobre tablas diminutas. Nada recorre una tabla grande.

-- ── 1. licencia_spdx ─────────────────────────────────────────────────────────

ALTER TABLE raw.raw_sources ADD COLUMN licencia_spdx text;
ALTER TABLE raw.raw_sources ADD CONSTRAINT raw_sources_licencia_spdx_check CHECK (
    licencia_spdx IS NULL
    OR licencia_spdx ~ '^(LicenseRef-[A-Za-z0-9.-]+|[A-Za-z0-9.+-]+( (AND|OR|WITH) [A-Za-z0-9.+-]+)*)$'
);
COMMENT ON COLUMN raw.raw_sources.licencia_spdx IS
    'Identificador SPDX de la licencia (o LicenseRef-<x>). NULL si no tiene uno (licencias por unidad, condiciones propias). 186.';

-- Las que ya están y no vienen del CSV (las sembraron las migraciones 051 y 160). Las del CSV
-- (wikidata_asentamientos, pleiades_places) las pone catalog-load desde su columna.
UPDATE raw.raw_sources s
   SET licencia_spdx = v.spdx
  FROM (VALUES ('ohm_openhistoricalmap', 'CC0-1.0'),
               ('chronoatlas',           'CC0-1.0'),
               ('cliopatria',            'CC-BY-4.0'),
               ('cshapes_2_0',           'CC-BY-NC-SA-4.0'),
               ('historical_basemaps',   'GPL-3.0-only'),
               ('wikidata_asentamientos', 'CC0-1.0'),
               ('pleiades_places',       'CC-BY-3.0')) AS v(id, spdx)
 WHERE s.source_id = v.id AND s.licencia_spdx IS NULL;

-- Pública: la ficha de una fuente la enseña. meta-sync da de alta las columnas nuevas PRIVADAS
-- (185); se adelanta aquí con `publico`, y meta-sync, al encontrarla, solo la pone al día.
INSERT INTO meta.campo (objeto_id, clave, label, tipo, columna_fisica, requerido, unico,
                        solo_lectura, orden, en_listado, publico)
SELECT o.id, 'licencia_spdx', 'Licencia (SPDX)', 'texto', 'licencia_spdx', false, false,
       false, 235, true, true
  FROM meta.objeto o
 WHERE o.clave = 'raw_source'
ON CONFLICT (objeto_id, clave) DO NOTHING;

-- ── 2. Las fuentes nuevas del registro (iguales en el CSV) ────────────────────

INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider, official_url,
    access_method, license, attribution_required, update_frequency, raw_format, priority, notes,
    descarte_motivo, redistribuible, derivable, comercial, copyleft, licencia_clasificacion,
    licencia_spdx, ingestion_status
) VALUES
    ('geoboundaries_cgaz', 'geoBoundaries CGAZ', 'territorios', 'geometrias limites administrativos',
     'pais adm1 adm2', 'William & Mary geoLab', 'https://www.geoboundaries.org', 'download',
     'CC-BY 4.0 (https://creativecommons.org/licenses/by/4.0/)', true, 'periodica', 'GeoPackage', 2,
     'Fronteras administrativas globales en ficheros unicos por nivel; ficha de credito en world.source',
     '', true, true, true, false, 'inferida', 'CC-BY-4.0', 'active'),
    ('geoboundaries_gbopen', 'geoBoundaries gbOpen', 'territorios', 'geometrias limites administrativos',
     'adm0 adm1 adm2 adm3 adm4 adm5', 'William & Mary geoLab', 'https://www.geoboundaries.org', 'download',
     'Por unidad: la de la fuente original de cada pais y nivel (world.dataset_unit; https://www.geoboundaries.org/#usage)',
     true, 'periodica', 'GeoJSON', 2,
     'Indicadores de la fuente = el caso mas restrictivo de sus unidades (copyleft); la licencia efectiva va por unidad',
     '', true, true, true, true, 'inferida', NULL, 'active'),
    ('natural_earth', 'Natural Earth', 'territorios', 'geometrias limites administrativos',
     'pais adm1', 'Natural Earth (NACIS)', 'https://www.naturalearthdata.com', 'download',
     'Dominio publico (https://www.naturalearthdata.com/about/terms-of-use/)', false, 'periodica',
     'Shapefile', 3, 'Cartografia generalizada de dominio publico; ficha de credito en world.source',
     '', true, true, true, false, 'inferida', 'CC0-1.0', 'active'),
    ('un_m49', 'ONU M49 (codigos de paises y areas)', 'territorios', 'codigos y agrupaciones de paises',
     'pais region', 'Naciones Unidas, Division de Estadistica', 'https://unstats.un.org/unsd/methodology/m49/',
     'download', 'Condiciones de uso de UNdata: reutilizacion libre con atribucion (https://data.un.org/Host.aspx?Content=UNdataUse)',
     true, 'irregular', 'CSV', 3, 'Agrupaciones regionales de la cartografia un_m49', '',
     true, true, true, false, 'inferida', NULL, 'active'),
    ('wikidata', 'Wikidata', 'historia', 'afirmaciones por QID (codigos, mandatos, relaciones)',
     'pais adm1', 'Wikidata contributors', 'https://www.wikidata.org', 'api',
     'CC0 1.0 (https://www.wikidata.org/wiki/Wikidata:Licensing)', false, 'continua', 'JSON SPARQL', 2,
     'La fuente Wikidata del historico (hist.source); los asentamientos van por wikidata_asentamientos',
     '', true, true, true, false, 'inferida', 'CC0-1.0', 'active'),
    ('frus_office_historian', 'Foreign Relations of the United States (Office of the Historian)', 'historia',
     'documentos diplomaticos', 'pais', 'U.S. Department of State, Office of the Historian',
     'https://history.state.gov/historicaldocuments', 'download',
     'Dominio publico: obra del Gobierno de EE. UU. (17 U.S.C. 105; https://github.com/HistoryAtState/frus)',
     false, 'irregular', 'TEI XML', 3, 'Volumenes de FRUS citados por ChronoAtlas (hist.source bibliografica)',
     '', true, true, true, false, 'inferida', 'LicenseRef-PublicDomain', 'active'),
    ('datamaps_editorial', 'DataMaps editorial', 'historia territorios', 'curacion editorial propia',
     'pais', 'DataMaps', 'https://github.com/jjenci/datamaps-ingest', 'manual',
     'Elaboracion propia de DataMaps', false, 'irregular', 'CSV', 3,
     'Lindes, soberania y correcciones editoriales del proyecto', '',
     true, true, true, false, 'manual', NULL, 'active'),
    ('appeal_lytton', 'Informe de la Comision Lytton (Sociedad de Naciones, 1932)', 'historia',
     'documento diplomatico', 'pais', 'Sociedad de Naciones',
     'https://archive.org/details/service-gdc-gdcwdl-wd-l_-11-60-1-wdl_11601-wdl_11601', 'manual',
     'No declarada', true, 'irregular', 'PDF', 5,
     'Citado por ChronoAtlas. Licencia sin clasificar: cerrada hasta que decida el dueno', '',
     NULL, NULL, NULL, NULL, NULL, NULL, 'candidate')
ON CONFLICT (source_id) DO NOTHING;

-- ── 3. world.source → registro ───────────────────────────────────────────────

ALTER TABLE world.source ADD COLUMN raw_source_id text REFERENCES raw.raw_sources(source_id);
COMMENT ON COLUMN world.source.raw_source_id IS
    'Su fila en raw.raw_sources (licencia e indicadores). openhistoricalmap → ohm_openhistoricalmap. 186.';
UPDATE world.source
   SET raw_source_id = CASE source_id WHEN 'openhistoricalmap' THEN 'ohm_openhistoricalmap'
                                      ELSE source_id END;
ALTER TABLE world.source ALTER COLUMN raw_source_id SET NOT NULL;

-- ── 4. hist.source → registro ────────────────────────────────────────────────

-- El índice de la 160 impedía que varias fichas bibliográficas compartan fuente (los cuatro FRUS).
-- Único solo entre los datasets, que es lo que buscan los cargadores (`WHERE raw_source_id = …`).
DROP INDEX hist.ux_source_raw_source;

UPDATE hist.source SET raw_source_id = 'wikidata'
 WHERE raw_source_id IS NULL AND source_kind = 'dataset' AND title = 'Wikidata';
UPDATE hist.source SET raw_source_id = 'frus_office_historian'
 WHERE raw_source_id IS NULL AND note LIKE 'chronoatlas:frus-%';
UPDATE hist.source SET raw_source_id = 'appeal_lytton'
 WHERE raw_source_id IS NULL AND note LIKE 'chronoatlas:lytton-report-1932%';

DO $$
DECLARE v text;
BEGIN
    SELECT string_agg(title, ' | ') INTO v FROM hist.source WHERE raw_source_id IS NULL;
    IF v IS NOT NULL THEN
        RAISE EXCEPTION '186: hist.source sin fuente del registro: %', v;
    END IF;
END $$;

ALTER TABLE hist.source ALTER COLUMN raw_source_id SET NOT NULL;
CREATE UNIQUE INDEX ux_source_raw_dataset ON hist.source (raw_source_id) WHERE source_kind = 'dataset';

-- ── 5. raw.fuente_autoridad ──────────────────────────────────────────────────

CREATE TABLE raw.fuente_autoridad (
    aspecto   text NOT NULL CHECK (aspecto IN ('nombre', 'geometria', 'fecha')),
    source_id text NOT NULL REFERENCES raw.raw_sources(source_id),
    orden     smallint NOT NULL CHECK (orden BETWEEN 0 AND 99),
    PRIMARY KEY (aspecto, source_id)
);
COMMENT ON TABLE raw.fuente_autoridad IS
    'Qué fuente manda en cada aspecto de una entidad: menor orden = más autoridad; sin fila = detrás de todas. 186.';

INSERT INTO raw.fuente_autoridad (aspecto, source_id, orden) VALUES
    -- El nombre de un asentamiento entre dos de la misma época (queries.ts, getAsentamientos).
    ('nombre',    'wikidata_asentamientos', 0),
    ('nombre',    'pleiades_places',        1),
    -- El punto de un asentamiento (geo.asentamiento_mapa, 110).
    ('geometria', 'ign_cnig_nomenclator',   0),
    ('geometria', 'wikidata_asentamientos', 1),
    ('geometria', 'ohm_openhistoricalmap',  2),
    ('geometria', 'pleiades_places',        3),
    -- Las fechas de un asentamiento (AUTORIDAD_FECHAS de asentamientos.py).
    ('fecha',     'pleiades_places',        0),
    ('fecha',     'wikidata_asentamientos', 1),
    ('fecha',     'ohm_openhistoricalmap',  2)
ON CONFLICT DO NOTHING;

-- ── 6. raw.v_fuente ──────────────────────────────────────────────────────────
-- Una fila por cada id de fuente en uso. Con ficha en `world.source`, lo que se lee (nombre,
-- versión, atribución, URL de la licencia) es lo de esa ficha, que es lo que hoy acredita el mapa;
-- los indicadores y el SPDX, de su fila del registro.

CREATE VIEW raw.v_fuente AS
SELECT w.source_id                      AS fuente_id,
       w.raw_source_id,
       'world'::text                    AS origen,
       w.name                           AS nombre,
       w.provider                       AS proveedor,
       w.homepage_url                   AS url_oficial,
       w.version,
       rs.ingestion_status              AS estado,
       w.license                        AS licencia,
       rs.licencia_spdx,
       w.license_url                    AS licencia_url,
       w.attribution                    AS atribucion,
       -- Como hoy acredita getFuenteGeom a toda ficha de world.source.
       true                             AS atribucion_requerida,
       rs.redistribuible, rs.derivable, rs.comercial, rs.copyleft,
       rs.licencia_clasificacion
  FROM world.source w
  JOIN raw.raw_sources rs ON rs.source_id = w.raw_source_id
UNION ALL
SELECT rs.source_id,
       rs.source_id,
       'raw'::text,
       rs.name,
       rs.provider,
       rs.official_url,
       NULL::text,
       rs.ingestion_status,
       rs.license,
       rs.licencia_spdx,
       NULL::text,
       -- La atribución que hoy compone getFuenteGeom con una fila del registro.
       NULLIF(concat_ws(' · ', NULLIF(rs.provider, ''), NULLIF(rs.name, '')), ''),
       rs.attribution_required,
       rs.redistribuible, rs.derivable, rs.comercial, rs.copyleft,
       rs.licencia_clasificacion
  FROM raw.raw_sources rs
 WHERE NOT EXISTS (SELECT 1 FROM world.source w WHERE w.source_id = rs.source_id);

COMMENT ON VIEW raw.v_fuente IS
    'Toda fuente por el id con que se usa (fuente_id), con su fila del registro y su licencia. 186.';

-- ── 7. raw.v_licencia_efectiva ───────────────────────────────────────────────

CREATE VIEW raw.v_licencia_efectiva AS
SELECT 'fuente'::text AS ambito,
       rs.source_id   AS clave,
       rs.source_id   AS raw_source_id,
       rs.licencia_spdx,
       rs.license     AS licencia,
       NULLIF(concat_ws(' · ', NULLIF(rs.provider, ''), NULLIF(rs.name, '')), '') AS atribucion,
       rs.redistribuible, rs.derivable, rs.comercial, rs.copyleft,
       (rs.comercial IS NOT TRUE)          AS no_comercial,
       (rs.licencia_spdx ~ '-SA-')         AS share_alike,
       rs.licencia_clasificacion,
       NULL::text     AS unidad_iso3,
       NULL::smallint AS unidad_nivel
  FROM raw.raw_sources rs
UNION ALL
-- Una serie hereda de su fuente cada indicador que no tiene (078).
SELECT 'serie', fs.id::text, fs.source_id,
       rs.licencia_spdx,
       COALESCE(NULLIF(fs.licencia, ''), rs.license),
       COALESCE(NULLIF(fs.atribucion, ''),
                NULLIF(concat_ws(' · ', NULLIF(rs.provider, ''), NULLIF(rs.name, '')), '')),
       COALESCE(fs.redistribuible, rs.redistribuible),
       COALESCE(fs.derivable,      rs.derivable),
       COALESCE(fs.comercial,      rs.comercial),
       COALESCE(fs.copyleft,       rs.copyleft),
       (COALESCE(fs.comercial, rs.comercial) IS NOT TRUE),
       (rs.licencia_spdx ~ '-SA-'),
       rs.licencia_clasificacion,
       NULL, NULL
  FROM indicadores.fuente_serie fs
  LEFT JOIN raw.raw_sources rs ON rs.source_id = fs.source_id
UNION ALL
-- Una unidad de gbOpen (país × nivel): su clase de licencia (054) da los cuatro indicadores.
SELECT 'unidad', u.id::text, w.raw_source_id,
       NULL::text,
       u.license,
       u.attribution,
       c.redistribuible, c.derivable, c.comercial, c.copyleft,
       (c.comercial IS NOT TRUE),
       (u.license_class = 'share_alike'),
       CASE WHEN c.redistribuible IS NOT NULL THEN 'inferida' END,
       u.iso3::text,
       u.level
  FROM world.dataset_unit u
  JOIN world.source w ON w.source_id = u.source_id
  LEFT JOIN (VALUES ('permisiva',    true, true, true,  false),
                    ('share_alike',  true, true, true,  true),
                    ('no_comercial', true, true, false, false))
            AS c(clase, redistribuible, derivable, comercial, copyleft)
         ON c.clase = u.license_class;

COMMENT ON VIEW raw.v_licencia_efectiva IS
    'La licencia que vale para una fuente, una serie (con herencia de su fuente) o una unidad cartográfica. PK lógica (ambito, clave). 186.';

-- ── 8. Permisos ──────────────────────────────────────────────────────────────

GRANT SELECT ON raw.fuente_autoridad, raw.v_fuente, raw.v_licencia_efectiva TO app_web;
