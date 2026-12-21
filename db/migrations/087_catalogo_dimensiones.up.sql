-- PIB unificado · fase 4 · el catalogo y la vista llevan las dimensiones (087).
--
-- POR QUE. `indicadores.catalogo_variante` agrupa por (indicador, metadata,
-- nivel) y es lo que puebla el selector de la app. Con las dimensiones fuera de
-- esa clave, dos expresiones del mismo indicador -- el PIB en dolares
-- corrientes y el PIB en int$ de 2011 -- colapsarian en una sola fila de
-- catalogo y la app no tendria forma de ofrecerlas por separado.
--
-- Y hay algo peor que "no poder ofrecerlas". `getObservaciones` filtra con
-- `fs.metadata @> variante`, y `{} @> {}` es cierto para TODAS las series: ocho
-- de las nueve de PIB tienen metadata vacia. En cuanto dos compartan codigo
-- (fase 7), el `DISTINCT ON (o.codigo_ine) ... ORDER BY fs.id ASC` elegiria una
-- en silencio. Por eso el filtro por dimensiones tiene que estar ANTES de la
-- fusion, no despues.
--
-- QUE HACE.
--   1. Reconstruye `catalogo_variante` con `dimensiones` en el GROUP BY y en su
--      indice unico. Una matview no admite ALTER, asi que se construye la nueva
--      al lado y se intercambia: golang-migrate corre el fichero en UNA
--      transaccion, asi que los lectores solo se bloquean durante el rename.
--   2. Anade `serie_dimensiones` al FINAL de `v_observacion`. Al final y nunca
--      reordenando: es la convencion de todas las migraciones anteriores.
--
-- `refrescar_catalogo()` no se toca: nombra la matview dentro de un
-- `EXECUTE format(...)`, asi que sigue funcionando sin cambios.

CREATE MATERIALIZED VIEW indicadores.catalogo_variante_nueva AS
WITH obs AS (
    SELECT DISTINCT fs.indicador, fs.metadata, fs.dimensiones, o.nivel, o.periodo, o.anyo
      FROM indicadores.fuente_serie fs
      JOIN indicadores.observacion o ON o.serie_id = fs.id
     WHERE o.valor IS NOT NULL
)
SELECT indicador, metadata, dimensiones, nivel,
       array_agg(periodo ORDER BY anyo, periodo) AS periodos
  FROM obs
 GROUP BY indicador, metadata, dimensiones, nivel;

CREATE UNIQUE INDEX catalogo_variante_nueva_pk
    ON indicadores.catalogo_variante_nueva (indicador, metadata, dimensiones, nivel);
CREATE INDEX catalogo_variante_nueva_nivel
    ON indicadores.catalogo_variante_nueva (nivel);

DROP MATERIALIZED VIEW indicadores.catalogo_variante;
ALTER MATERIALIZED VIEW indicadores.catalogo_variante_nueva RENAME TO catalogo_variante;
ALTER INDEX indicadores.catalogo_variante_nueva_pk    RENAME TO catalogo_variante_pk;
ALTER INDEX indicadores.catalogo_variante_nueva_nivel RENAME TO catalogo_variante_nivel;
ANALYZE indicadores.catalogo_variante;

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
    o.entidad_id,
    -- Anadida en la 087: la expresion CONTROLADA de la serie.
    fs.dimensiones AS serie_dimensiones
   FROM indicadores.observacion o
     JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
     LEFT JOIN raw.raw_sources rs ON rs.source_id = fs.source_id
     LEFT JOIN raw.raw_snapshots sn ON sn.id = o.snapshot_id
     LEFT JOIN indicadores.dataset_version dv ON dv.source_id = fs.source_id
     LEFT JOIN indicadores.dataset d ON d.codigo = dv.dataset;
DO $$
DECLARE n int;
BEGIN
    -- Las matviews NO estan en information_schema: hay que ir a pg_attribute.
    PERFORM 1 FROM pg_attribute a
      WHERE a.attrelid = 'indicadores.catalogo_variante'::regclass
        AND a.attname = 'dimensiones' AND a.attnum > 0 AND NOT a.attisdropped;
    ASSERT FOUND, 'catalogo_variante sin la columna dimensiones';

    PERFORM 1 FROM information_schema.columns
      WHERE table_schema = 'indicadores' AND table_name = 'v_observacion'
        AND column_name = 'serie_dimensiones';
    ASSERT FOUND, 'v_observacion sin la columna serie_dimensiones';

    -- Las nueve expresiones del PIB ya se distinguen en el catalogo.
    SELECT count(DISTINCT dimensiones) INTO n
      FROM indicadores.catalogo_variante WHERE indicador LIKE 'pib%';
    ASSERT n = 9, 'se esperaban 9 expresiones de PIB en el catalogo, hay ' || n;
END $$;
