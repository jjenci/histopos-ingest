-- Revierte los cuatro flags de licencia (078). Deja `v_observacion` exactamente
-- con la forma de la 074 (35 columnas): CREATE OR REPLACE no admite quitar
-- columnas, asi que se recrea. La clasificacion se pierde: el dueno es el CSV y
-- `catalog-load` la vuelve a escribir al subir de nuevo.

DROP VIEW indicadores.v_observacion;

ALTER TABLE indicadores.fuente_serie
    DROP CONSTRAINT IF EXISTS fuente_serie_copyleft_check,
    DROP COLUMN IF EXISTS copyleft,
    DROP COLUMN IF EXISTS comercial,
    DROP COLUMN IF EXISTS derivable,
    DROP COLUMN IF EXISTS redistribuible;

ALTER TABLE raw.raw_sources
    DROP CONSTRAINT IF EXISTS raw_sources_licencia_activa_check,
    DROP CONSTRAINT IF EXISTS raw_sources_copyleft_check,
    DROP CONSTRAINT IF EXISTS raw_sources_licencia_evidencia_check,
    DROP CONSTRAINT IF EXISTS raw_sources_licencia_clasificacion_check,
    DROP COLUMN IF EXISTS licencia_evidencia_id,
    DROP COLUMN IF EXISTS licencia_clasificacion,
    DROP COLUMN IF EXISTS copyleft,
    DROP COLUMN IF EXISTS comercial,
    DROP COLUMN IF EXISTS derivable,
    DROP COLUMN IF EXISTS redistribuible;

DROP FUNCTION IF EXISTS raw.license_class_de(boolean, boolean, boolean, boolean);
DROP FUNCTION IF EXISTS raw.inferir_flags_licencia(text);
DROP TYPE IF EXISTS raw.flags_licencia;

CREATE VIEW indicadores.v_observacion AS
SELECT
    o.id,
    fs.indicador,
    o.nivel,
    o.codigo_ine,
    o.periodo,
    o.anyo,
    o.fecha,
    o.valor,
    fs.unidad,
    o.tipo_dato,
    fs.id            AS serie_id,
    fs.serie_externa,
    fs.nombre        AS serie_nombre,
    fs.metadata      AS serie_metadata,
    fs.source_id,
    fs.licencia,
    fs.atribucion,
    fs.atribucion_requerida,
    o.snapshot_id,
    fs.url           AS serie_url,
    rs.name          AS fuente_nombre,
    rs.provider      AS proveedor,
    rs.official_url  AS fuente_url,
    rs.ingestion_status AS fuente_estado,
    sn.fetched_at    AS capturado_en,
    dv.dataset       AS dataset,
    d.nombre         AS dataset_nombre,
    dv.id            AS dataset_version_id,
    dv.vintage       AS vintage,
    dv.estado        AS vintage_estado,
    dv.vigente_desde AS vintage_desde,
    fs.calculo       AS serie_calculo,
    fs.derivacion    AS serie_derivacion,
    o.valor_sd       AS valor_sd,
    o.valor_ic_bajo  AS valor_ic_bajo,
    o.valor_ic_alto  AS valor_ic_alto
FROM indicadores.observacion o
JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
LEFT JOIN raw.raw_sources rs     ON rs.source_id = fs.source_id
LEFT JOIN raw.raw_snapshots sn   ON sn.id = o.snapshot_id
LEFT JOIN indicadores.dataset_version dv ON dv.source_id = fs.source_id
LEFT JOIN indicadores.dataset d          ON d.codigo = dv.dataset;

COMMENT ON VIEW indicadores.v_observacion IS
    'Cada dato con su serie, fuente, licencia, atribucion, captura, edicion del '
    'dataset e incertidumbre (074) ya resueltas. Contrato unico con la capa web '
    'para la procedencia.';
