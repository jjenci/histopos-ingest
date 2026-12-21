-- Revierte las series derivadas y el PIB real historico.
--
-- DESTRUCTIVO como el resto de los `down` de esta familia: `fuente_serie.indicador` tiene
-- FK contra `indicador.codigo`, asi que retirar el codigo exige retirar antes la serie y
-- sus observaciones. El raw lake NO se toca: reaplicar la 048 y reingerir reconstruye el
-- estado sin volver a descargar el fichero de Maddison.
--
-- La vista se DESTRUYE y se vuelve a crear con el cuerpo de la 043: `CREATE OR REPLACE`
-- sabe anadir columnas al final, pero no quitarlas.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id AND fs.indicador = 'pib_real_2011';

DELETE FROM indicadores.fuente_serie WHERE indicador = 'pib_real_2011';
DELETE FROM indicadores.preferencia_dato WHERE indicador = 'pib_real_2011';
DELETE FROM indicadores.indicador WHERE codigo = 'pib_real_2011';

-- Cualquier otra serie derivada que hubiera quedado publicada se va con la columna que la
-- describe: sin `derivacion` seria un dato calculado que se hace pasar por observado, que
-- es exactamente lo que la 048 vino a impedir.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id AND fs.calculo = 'derivado';
DELETE FROM indicadores.fuente_serie WHERE calculo = 'derivado';

DROP VIEW indicadores.v_observacion;

ALTER TABLE indicadores.fuente_serie
    DROP CONSTRAINT IF EXISTS fuente_serie_derivacion_check,
    DROP CONSTRAINT IF EXISTS fuente_serie_calculo_check,
    DROP COLUMN derivacion,
    DROP COLUMN calculo;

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
    dv.vigente_desde AS vintage_desde
FROM indicadores.observacion o
JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
LEFT JOIN raw.raw_sources rs     ON rs.source_id = fs.source_id
LEFT JOIN raw.raw_snapshots sn   ON sn.id = o.snapshot_id
LEFT JOIN indicadores.dataset_version dv ON dv.source_id = fs.source_id
LEFT JOIN indicadores.dataset d          ON d.codigo = dv.dataset;

COMMENT ON VIEW indicadores.v_observacion IS
    'Cada dato con su serie, fuente, licencia, atribucion, captura y edicion del '
    'dataset ya resueltas. Contrato unico con la capa web para la procedencia.';
