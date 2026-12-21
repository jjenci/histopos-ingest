-- El CATALOGO de indicadores deja de recalcularse desde `observacion` en cada peticion.
--
-- POR QUE ESTA MIGRACION. `/api/indicadores` sin parametros —el catalogo que puebla el
-- selector, es decir la portada— tardaba 25-27 s, de los cuales ~16 s eran SQL puro. La
-- causa no era el plan ni los indices: era el TRABAJO. Para devolver 20.703 filas
-- (indicador x variante x nivel, con sus periodos) se recorrian las 2.877.775
-- observaciones enteras, dos veces, y se ordenaban 2,7 M de filas por siete columnas —una
-- de ellas `metadata`, jsonb, ancha y cara de comparar—. Sin filtro por nivel ni por
-- fuente, porque no hay ninguno que aplicar: el catalogo ES el conjunto entero.
--
-- Y escalaba linealmente con la ingesta: 762k observaciones -> ~4 s; 2,83 M -> ~16 s. Con
-- Eurostat y el WDI dentro serian minutos. Ese es el punto importante: cada fuente nueva
-- empeoraba la portada, de modo que el techo real de la ingesta no era el disco ni la
-- educacion con los proveedores, era esta consulta. Un `s-maxage=86400` lo tapaba a costa
-- de dejar una portada de 25 s despues de cada despliegue.
--
-- LA FORMA DEL ARREGLO. El catalogo cambia cuando se PUBLICA una fuente, no cuando alguien
-- lo mira. Es decir: es un derivado que se recalcula unas pocas veces al dia, no en cada
-- una de las peticiones. Eso es exactamente una vista materializada, y aqui van dos, cada
-- una recortada a la parte cara de una de las dos consultas del catalogo.
--
-- QUE **NO** SE MATERIALIZA, a proposito: el nombre del indicador, el de la fuente, el
-- dataset y su edicion vigente. Son tablas de decenas de filas y se juntan en vivo. Asi,
-- renombrar un indicador o marcar una edicion como vigente se ve al instante, sin
-- refrescar nada; lo unico que exige refresco es publicar datos NUEVOS, que es justo
-- cuando la ingesta puede avisar.

-- ── 1. Variante x nivel, con sus periodos ─────────────────────────────────────
--
-- Una fila por (indicador, variante, nivel) con el array de periodos ya ordenado.
--
-- EL ORDEN DE `periodos` NO ES COSMETICO. Se ordena por `anyo` (columna propia) y NO
-- alfabeticamente por la etiqueta, que es texto: con el Maddison Project hay anios de
-- menos de cuatro cifras, y el orden de texto intercala '1', '10', '100', '1000'... y deja
-- '999' como ultimo elemento. Quien consume el array asume que el ULTIMO es el periodo mas
-- reciente. El orden se congela aqui, dentro del array almacenado, de modo que ningun
-- consumidor pueda perderlo por olvidarse de un ORDER BY.
CREATE MATERIALIZED VIEW indicadores.catalogo_variante AS
WITH obs AS (
    -- El DISTINCT va en la subconsulta porque un agregado con DISTINCT solo puede
    -- ordenarse por su propio argumento. La etiqueta y el anio son 1:1, asi que
    -- deduplicar por la pareja no anade filas.
    SELECT DISTINCT fs.indicador, fs.metadata, o.nivel, o.periodo, o.anyo
      FROM indicadores.fuente_serie fs
      JOIN indicadores.observacion o ON o.serie_id = fs.id
     WHERE o.valor IS NOT NULL
)
SELECT indicador,
       metadata,
       nivel,
       array_agg(periodo ORDER BY anyo, periodo) AS periodos
  FROM obs
 GROUP BY indicador, metadata, nivel;

COMMENT ON MATERIALIZED VIEW indicadores.catalogo_variante IS
    'Catalogo del selector: una fila por (indicador, variante de metadata, nivel) con sus '
    'periodos ORDENADOS POR ANIO. Derivada de `observacion`; se refresca al publicar una '
    'fuente con `indicadores.refrescar_catalogo()`, no en cada peticion.';

-- UNIQUE y sin NULLs: es lo que exige `REFRESH ... CONCURRENTLY`, que es como se refresca
-- en caliente sin dejar la portada a oscuras. La terna es la clave del GROUP BY, asi que
-- la unicidad es una propiedad de la definicion, no una esperanza.
CREATE UNIQUE INDEX catalogo_variante_pk
    ON indicadores.catalogo_variante (indicador, metadata, nivel);

-- Pedir el catalogo de UN nivel es el caso del mapa ya cargado; pedir el de UN indicador
-- es el del enlace frio que solo necesita rotular su vista.
CREATE INDEX catalogo_variante_nivel ON indicadores.catalogo_variante (nivel);

-- ── 2. Que niveles cubre cada serie ───────────────────────────────────────────
--
-- La segunda consulta del catalogo (quien provee cada indicador y con que cobertura)
-- recorria `observacion` entera por su cuenta, y ademas desbordaba a disco: 339 MB de
-- ficheros temporales para deducir estas 62.870 parejas. Materializarlas la deja en una
-- lectura de una tabla mil veces mas pequena.
CREATE MATERIALIZED VIEW indicadores.catalogo_serie_nivel AS
SELECT DISTINCT o.serie_id, o.nivel
  FROM indicadores.observacion o
 WHERE o.valor IS NOT NULL;

COMMENT ON MATERIALIZED VIEW indicadores.catalogo_serie_nivel IS
    'Que niveles tiene con dato cada serie de `fuente_serie`. Sostiene la cobertura por '
    'fuente del catalogo. Se refresca con `indicadores.refrescar_catalogo()`.';

CREATE UNIQUE INDEX catalogo_serie_nivel_pk
    ON indicadores.catalogo_serie_nivel (serie_id, nivel);

-- ── 3. Cuando se refresco por ultima vez ──────────────────────────────────────
--
-- Un derivado que hay que refrescar a mano tiene un modo de fallo silencioso: se publica
-- una fuente, se olvida el refresco, y el catalogo miente sin dar ninguna senal. Esta
-- tabla convierte ese fallo en una CONSULTA —comparar `refrescado_en` con el ultimo
-- `observacion.actualizado_en` dice si el catalogo va por detras de los datos— en vez de
-- dejarlo como un misterio que solo se nota porque falta un indicador en el selector.
CREATE TABLE indicadores.catalogo_refresco (
    id             boolean     PRIMARY KEY DEFAULT true CHECK (id),
    refrescado_en  timestamptz NOT NULL DEFAULT now(),
    ms             integer,
    n_variantes    integer,
    n_serie_nivel  integer
);

COMMENT ON TABLE indicadores.catalogo_refresco IS
    'Una sola fila: cuando se refresco por ultima vez el catalogo materializado, cuanto '
    'tardo y cuantas filas dejo. Existe para que "el catalogo esta obsoleto" sea una '
    'consulta y no una sorpresa.';

-- ── 4. El refresco, como una sola llamada ─────────────────────────────────────
--
-- CONCURRENTLY por defecto: sin el, `REFRESH` toma un AccessExclusiveLock y la portada se
-- queda bloqueada los segundos que dure. Con el, los lectores siguen viendo la version
-- anterior hasta que la nueva esta lista, que es el comportamiento que quiere una web en
-- produccion. Cuesta mas y exige el indice unico de arriba; se puede desactivar
-- (`concurrente => false`) para el primer poblado o para una reconstruccion offline.
CREATE FUNCTION indicadores.refrescar_catalogo(concurrente boolean DEFAULT true)
RETURNS indicadores.catalogo_refresco
LANGUAGE plpgsql
AS $$
DECLARE
    t0   timestamptz := clock_timestamp();
    modo text := CASE WHEN concurrente THEN 'CONCURRENTLY' ELSE '' END;
    fila indicadores.catalogo_refresco;
BEGIN
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_variante', modo);
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_serie_nivel', modo);

    -- `REFRESH` reescribe las filas pero NO recalcula las estadisticas, y el autovacuum no
    -- entra en las vistas materializadas. Sin esto, el planificador se quedaria con las
    -- del primer poblado: hoy da igual (162 y 62.870 filas caben en cualquier plan), pero
    -- deja de dar igual en cuanto entren Eurostat y el WDI y estas tablas crezcan. Cuesta
    -- milisegundos sobre los siete segundos del refresco.
    ANALYZE indicadores.catalogo_variante;
    ANALYZE indicadores.catalogo_serie_nivel;

    INSERT INTO indicadores.catalogo_refresco (id, refrescado_en, ms, n_variantes, n_serie_nivel)
    VALUES (
        true,
        now(),
        (EXTRACT(EPOCH FROM clock_timestamp() - t0) * 1000)::int,
        (SELECT count(*) FROM indicadores.catalogo_variante),
        (SELECT count(*) FROM indicadores.catalogo_serie_nivel)
    )
    ON CONFLICT (id) DO UPDATE
       SET refrescado_en = EXCLUDED.refrescado_en,
           ms            = EXCLUDED.ms,
           n_variantes   = EXCLUDED.n_variantes,
           n_serie_nivel = EXCLUDED.n_serie_nivel
    RETURNING * INTO fila;

    RETURN fila;
END;
$$;

COMMENT ON FUNCTION indicadores.refrescar_catalogo(boolean) IS
    'Reconstruye el catalogo materializado y deja constancia en '
    '`indicadores.catalogo_refresco`. La llama la ingesta al terminar de publicar una '
    'fuente (`datamaps-ingest series-ingest`, y a mano con `catalogo-refrescar`).';

-- El primer registro: las vistas se crearon WITH DATA justo arriba, asi que el catalogo ya
-- esta al dia; lo que falta es decirlo.
INSERT INTO indicadores.catalogo_refresco (id, refrescado_en, ms, n_variantes, n_serie_nivel)
VALUES (true, now(), NULL,
        (SELECT count(*) FROM indicadores.catalogo_variante),
        (SELECT count(*) FROM indicadores.catalogo_serie_nivel));

ANALYZE indicadores.catalogo_variante;
ANALYZE indicadores.catalogo_serie_nivel;

-- ── 5. El refresco, lanzable desde el panel de ingesta ────────────────────────
--
-- `ops.job.comando` tiene FK contra `ops.comando`, asi que sin esta fila el comando no se
-- puede ni encolar ni registrar su ejecucion desde la terminal. Va con la migracion que
-- crea lo que refresca, y no en la 037, porque la 037 ya esta aplicada.
--
-- Sin parametros: el unico que tiene el comando es `--no-concurrente`, que bloquea las
-- lecturas mientras dura. Desde la cola siempre hay una web sirviendo al otro lado, de
-- modo que ese modo no se ofrece aqui; queda para una reconstruccion offline a mano.
INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('catalogo-refrescar', 'Refrescar catálogo de indicadores',
     'Reconstruye las vistas materializadas que sirven el selector de indicadores. '
     '`series-ingest` ya lo hace al terminar; esto es para cuando las observaciones '
     'cambian por otro camino.',
     'series', '[]', true, 1800, false, 34)
ON CONFLICT (clave) DO NOTHING;
