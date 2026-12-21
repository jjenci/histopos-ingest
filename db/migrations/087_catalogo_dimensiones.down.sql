-- Revierte la 087: el catalogo vuelve a agrupar sin `dimensiones` y la vista
-- pierde `serie_dimensiones`.
CREATE MATERIALIZED VIEW indicadores.catalogo_variante_vieja AS
WITH obs AS (
    SELECT DISTINCT fs.indicador, fs.metadata, o.nivel, o.periodo, o.anyo
      FROM indicadores.fuente_serie fs
      JOIN indicadores.observacion o ON o.serie_id = fs.id
     WHERE o.valor IS NOT NULL
)
SELECT indicador, metadata, nivel, array_agg(periodo ORDER BY anyo, periodo) AS periodos
  FROM obs GROUP BY indicador, metadata, nivel;
CREATE UNIQUE INDEX catalogo_variante_vieja_pk
    ON indicadores.catalogo_variante_vieja (indicador, metadata, nivel);
CREATE INDEX catalogo_variante_vieja_nivel ON indicadores.catalogo_variante_vieja (nivel);
DROP MATERIALIZED VIEW indicadores.catalogo_variante;
ALTER MATERIALIZED VIEW indicadores.catalogo_variante_vieja RENAME TO catalogo_variante;
ALTER INDEX indicadores.catalogo_variante_vieja_pk    RENAME TO catalogo_variante_pk;
ALTER INDEX indicadores.catalogo_variante_vieja_nivel RENAME TO catalogo_variante_nivel;

CREATE OR REPLACE VIEW indicadores.v_observacion AS
SELECT o.id,
    fs.indicador,
    o.nivel,
    o.codigo_ine,
    o.periodo,
    o.anyo,
    o.fecha,
    o.valor,
    fs.unidad,
    o.tipo_dato,
    fs.id AS serie_id,
    fs.serie_externa,
    fs.nombre AS serie_nombre,
    fs.metadata AS serie_metadata,
    fs.source_id,
    fs.licencia,
    fs.atribucion,
    fs.atribucion_requerida,
    o.snapshot_id,
    fs.url AS serie_url,
    rs.name AS fuente_nombre,
    rs.provider AS proveedor,
    rs.official_url AS fuente_url,
    rs.ingestion_status AS fuente_estado,
    sn.fetched_at AS capturado_en,
    dv.dataset,
    d.nombre AS dataset_nombre,
    dv.id AS dataset_version_id,
    dv.vintage,
    dv.estado AS vintage_estado,
    dv.vigente_desde AS vintage_desde,
    fs.calculo AS serie_calculo,
    fs.derivacion AS serie_derivacion,
    o.valor_sd,
    o.valor_ic_bajo,
    o.valor_ic_alto,
    COALESCE(fs.redistribuible, rs.redistribuible) AS redistribuible_efectivo,
    COALESCE(fs.derivable, rs.derivable) AS derivable_efectivo,
    COALESCE(fs.comercial, rs.comercial) AS comercial_efectivo,
    COALESCE(fs.copyleft, rs.copyleft) AS copyleft_efectivo,
    rs.licencia_clasificacion,
    o.entidad_id
   FROM indicadores.observacion o
     JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
     LEFT JOIN raw.raw_sources rs ON rs.source_id = fs.source_id
     LEFT JOIN raw.raw_snapshots sn ON sn.id = o.snapshot_id
     LEFT JOIN indicadores.dataset_version dv ON dv.source_id = fs.source_id
     LEFT JOIN indicadores.dataset d ON d.codigo = dv.dataset;
