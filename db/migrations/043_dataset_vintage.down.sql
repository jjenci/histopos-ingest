-- Revierte el modelo de ediciones (vintage) de los datasets.
--
-- La vista vuelve EXACTAMENTE a su forma de la migracion 042. CREATE OR REPLACE no
-- puede QUITAR columnas, asi que hay que recrearla (DROP + CREATE) antes de tirar
-- las tablas de las que lee: si no, la dependencia bloquea el DROP TABLE.

DROP VIEW indicadores.v_observacion;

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
    sn.fetched_at    AS capturado_en
FROM indicadores.observacion o
JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
LEFT JOIN raw.raw_sources rs     ON rs.source_id = fs.source_id
LEFT JOIN raw.raw_snapshots sn   ON sn.id = o.snapshot_id;

COMMENT ON VIEW indicadores.v_observacion IS
    'Cada dato con su serie, fuente, licencia, atribucion y captura ya resueltas. '
    'Contrato unico con la capa web para la procedencia de un indicador.';

-- Orden obligado por las FK: la politica referencia dataset y edicion; la edicion
-- referencia el dataset.
DROP TABLE indicadores.preferencia_dato;
DROP TABLE indicadores.dataset_version;
DROP TABLE indicadores.dataset;

-- `priority` no tenia comentario antes de la 043.
COMMENT ON COLUMN raw.raw_sources.priority IS NULL;
