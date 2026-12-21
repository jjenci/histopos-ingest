-- Cobertura temporal de cada FUENTE: que anyos cubre cada edicion (106).
--
-- POR QUE. La linea temporal de la app pasa a ser UNA y a no depender de la
-- fuente: el usuario elige un anyo y es la fuente la que se adapta, no al reves.
-- Para eso hay que poder responder a dos preguntas que hoy no tienen dato detras:
--
--   · "que fuentes tienen dato de este indicador en 1950" -- para servir la
--     siguiente por prioridad cuando la preferida no llega tan atras, en vez de
--     devolver un mapa vacio;
--   · "que anyos cubre cada fuente" -- para pintarlo en la barra del tiempo y en
--     la leyenda del mapa.
--
-- `catalogo_variante` no sirve: agrupa por (indicador, metadata, dimensiones,
-- nivel) y sus `periodos` son la UNION de todas las fuentes. Calcularlo en vivo
-- tampoco: es el mismo recorrido de `indicadores.observacion` que la 050 saco de
-- la ruta caliente.
--
-- QUE HACE.
--   1. Crea `indicadores.catalogo_cobertura`: la misma clave que
--      `catalogo_variante` MAS `source_id`. Se guarda la edicion y no el dataset:
--      el dataset y su estado (vigente, historico, retirado) se juntan en vivo
--      desde `dataset_version`, de modo que marcar otra edicion como vigente no
--      exige refrescar nada.
--   2. `anyos` es lo que viaja a la app (comprimido a rangos); `periodos` se
--      queda en el servidor para saber si una etiqueta EXACTA -- un mes, un
--      trimestre -- la tiene esa fuente. Hay miles de etiquetas diarias: no
--      salen de aqui.
--   3. `refrescar_catalogo()` la refresca con las demas y `catalogo_refresco`
--      anota cuantas filas dejo. La funcion devuelve el tipo fila de esa tabla,
--      asi que la columna nueva va al FINAL y quien lee `ms, n_variantes,
--      n_serie_nivel` por nombre (la ingesta) no se entera.

CREATE MATERIALIZED VIEW indicadores.catalogo_cobertura AS
WITH obs AS (
    SELECT DISTINCT fs.indicador, fs.metadata, fs.dimensiones, o.nivel, fs.source_id,
           o.periodo, o.anyo
      FROM indicadores.fuente_serie fs
      JOIN indicadores.observacion o ON o.serie_id = fs.id
     WHERE o.valor IS NOT NULL
)
SELECT indicador, metadata, dimensiones, nivel, source_id,
       array_agg(DISTINCT anyo ORDER BY anyo)      AS anyos,
       array_agg(periodo ORDER BY anyo, periodo)   AS periodos,
       min(anyo)                                   AS anyo_desde,
       max(anyo)                                   AS anyo_hasta
  FROM obs
 GROUP BY indicador, metadata, dimensiones, nivel, source_id;

-- Unico: exigido por REFRESH ... CONCURRENTLY.
CREATE UNIQUE INDEX catalogo_cobertura_pk
    ON indicadores.catalogo_cobertura (indicador, metadata, dimensiones, nivel, source_id);
CREATE INDEX catalogo_cobertura_ind_nivel
    ON indicadores.catalogo_cobertura (indicador, nivel);
ANALYZE indicadores.catalogo_cobertura;

COMMENT ON MATERIALIZED VIEW indicadores.catalogo_cobertura IS
    'Anyos (y etiquetas de periodo) con dato de cada edicion (source_id) para cada '
    '(indicador, metadata, dimensiones, nivel). Es lo que permite elegir la fuente '
    'en funcion del anyo pedido y pintar la cobertura en la linea temporal.';

ALTER TABLE indicadores.catalogo_refresco ADD COLUMN IF NOT EXISTS n_cobertura integer;

CREATE OR REPLACE FUNCTION indicadores.refrescar_catalogo(concurrente boolean DEFAULT true)
 RETURNS indicadores.catalogo_refresco
 LANGUAGE plpgsql
AS $function$
DECLARE
    t0   timestamptz := clock_timestamp();
    modo text := CASE WHEN concurrente THEN 'CONCURRENTLY' ELSE '' END;
    fila indicadores.catalogo_refresco;
BEGIN
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_variante', modo);
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_serie_nivel', modo);
    -- 082: series por entidad, lo que el explorador de agentes pinta en cada fila.
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_entidad_serie', modo);
    -- 106: anyos por fuente, lo que la linea temporal y la eleccion de fuente leen.
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_cobertura', modo);

    -- `REFRESH` reescribe las filas pero NO recalcula las estadisticas, y el autovacuum no
    -- entra en las vistas materializadas.
    ANALYZE indicadores.catalogo_variante;
    ANALYZE indicadores.catalogo_serie_nivel;
    ANALYZE indicadores.catalogo_entidad_serie;
    ANALYZE indicadores.catalogo_cobertura;

    INSERT INTO indicadores.catalogo_refresco (id, refrescado_en, ms, n_variantes, n_serie_nivel, n_cobertura)
    VALUES (
        true,
        now(),
        (EXTRACT(EPOCH FROM clock_timestamp() - t0) * 1000)::int,
        (SELECT count(*) FROM indicadores.catalogo_variante),
        (SELECT count(*) FROM indicadores.catalogo_serie_nivel),
        (SELECT count(*) FROM indicadores.catalogo_cobertura)
    )
    ON CONFLICT (id) DO UPDATE
       SET refrescado_en = EXCLUDED.refrescado_en,
           ms            = EXCLUDED.ms,
           n_variantes   = EXCLUDED.n_variantes,
           n_serie_nivel = EXCLUDED.n_serie_nivel,
           n_cobertura   = EXCLUDED.n_cobertura
    RETURNING * INTO fila;

    RETURN fila;
END;
$function$;

UPDATE indicadores.catalogo_refresco
   SET n_cobertura = (SELECT count(*) FROM indicadores.catalogo_cobertura);

DO $$
DECLARE n int; m int;
BEGIN
    -- Las matviews NO estan en information_schema: hay que ir a pg_attribute.
    PERFORM 1 FROM pg_attribute a
      WHERE a.attrelid = 'indicadores.catalogo_cobertura'::regclass
        AND a.attname = 'anyos' AND a.attnum > 0 AND NOT a.attisdropped;
    ASSERT FOUND, 'catalogo_cobertura sin la columna anyos';

    -- Una fuente sin dato no tiene fila, no una fila vacia.
    SELECT count(*) INTO n FROM indicadores.catalogo_cobertura WHERE cardinality(anyos) = 0;
    ASSERT n = 0, 'catalogo_cobertura tiene ' || n || ' filas sin anyos';

    -- Repartir por fuente no pierde ni inventa celdas: las claves sin `source_id`
    -- son las de `catalogo_variante`. Se compara contra el contenido de AHORA de
    -- aquella, asi que solo cuadra si esta al dia; por eso es un aviso y no un
    -- ASSERT (una matview desfasada no es motivo para tumbar la migracion).
    SELECT count(*) INTO n FROM (
        SELECT DISTINCT indicador, metadata, dimensiones, nivel FROM indicadores.catalogo_cobertura
    ) c;
    SELECT count(*) INTO m FROM indicadores.catalogo_variante;
    IF n <> m THEN
        RAISE NOTICE 'catalogo_cobertura agrupa % celdas y catalogo_variante %: refresca el catalogo', n, m;
    END IF;
END $$;
