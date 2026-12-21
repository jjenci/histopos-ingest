-- Revierte la procedencia de datos electorales y geometrias.
--
-- Orden obligado: primero se retiran las columnas que referencian
-- `raw.raw_sources`, y solo despues la fila del catalogo que acaba de entrar; si
-- no, la FK bloquea el DELETE.
--
-- La vista vuelve EXACTAMENTE a su forma de la migracion 019. No se puede usar
-- CREATE OR REPLACE para quitar columnas, asi que se recrea (DROP + CREATE).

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
    o.snapshot_id
FROM indicadores.observacion o
JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id;

DROP INDEX IF EXISTS elections.ix_eleccion_source;

ALTER TABLE elections.eleccion DROP COLUMN source_id;

ALTER TABLE geo.nivel DROP COLUMN geom_source_id;

-- La fuente solo se retira si no la referencia nadie mas (una serie publicada
-- bajo ella la protegeria via FK, y en ese caso borrarla seria destruir el
-- enlace de licencia de esos datos).
DELETE FROM raw.raw_sources
 WHERE source_id = 'ine_cartografia_seccionado'
   AND NOT EXISTS (
       SELECT 1 FROM indicadores.fuente_serie fs
        WHERE fs.source_id = 'ine_cartografia_seccionado'
   );
