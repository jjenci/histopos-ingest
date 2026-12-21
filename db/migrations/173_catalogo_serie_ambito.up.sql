-- 173 · Ámbito en la cobertura del catálogo (fase 3 de la generalización).
--
-- POR QUÉ. Las vistas materializadas del catálogo resumen la cobertura por `nivel` textual
-- (catalogo_variante, catalogo_serie_nivel, catalogo_cobertura): ninguna dice en qué ámbito hay
-- dato a ese nivel (ING-26). La app no sabe sin pedir datos que `adm1` solo tiene dato en
-- EE. UU. o que `provincia` es solo España, y el selector ofrece niveles vacíos. Con los niveles
-- como dato (169: profundidad declarada por cartografía) y la entidad canónica (171), la
-- pregunta «¿tiene este indicador datos en Francia, nivel 1, con CGAZ?» se contesta sin cablear
-- ningún nivel: cruzando las entidades con dato (catalogo_entidad_serie, 082) con su sitio en
-- cada cartografía (geo.ubicacion_nivel).
--
-- QUÉ AÑADE.
--   indicadores.catalogo_serie_ambito  vista materializada: por serie del catálogo, cartografía,
--                                      ámbito y profundidad, cuántas unidades tienen dato, cuántas
--                                      observaciones y entre qué años.
--   indicadores.refrescar_catalogo()   la refresca detrás de las dos que lee (la de la 116, con
--                                      su SET work_mem; sin poblar, la primera vez sin
--                                      CONCURRENTLY).
--   indicadores.catalogo_refresco.n_serie_ambito  sus filas en el último refresco (como la 106
--                                      con n_cobertura; al final del tipo fila: la ingesta lee
--                                      por nombre).
--
-- UNA FILA. (indicador, metadata, dimensiones, nivel_dato, source_id) es la serie del catálogo:
-- la clave de catalogo_cobertura (106), con la que el catálogo de la app agrupa ediciones y
-- expresiones, y no la fila de fuente_serie: en la BD del PC casi todas las series son de una
-- sola entidad (70.858 de municipio, una por municipio y expresión; 45.414 de país), así que por
-- fuente_serie la vista sería catalogo_entidad_serie repetida por cada antepasado (~1,4 M filas,
-- con n_unidades = 1) y la app no podría sumar unidades de varias series sin contarlas dos veces.
-- Por serie del catálogo son ~33.500 filas, con n_unidades de verdad.
--   cartografia_id  la cartografía (geo.cartografia) en la que están las unidades.
--   ambito_id       entidad CANÓNICA (geo.canonica) bajo la que están: cada antepasado de la
--                   unidad en esa cartografía (su camino: región, subregión, país, división…) y el
--                   mundo (la entidad de clase mundo, si la hay). La propia unidad no es ámbito
--                   de sí misma: lo que tiene una entidad ya lo dice catalogo_entidad_serie.
--   profundidad     la profundidad declarada de las unidades en esa cartografía (169: país 0,
--                   primer nivel bajo el país 1): la clave de nivel del cliente.
--   nivel_dato      el nivel de las observaciones (catalogo_serie_nivel; FK de la 172 a
--                   indicadores.nivel_esquema): el token con que se piden a /api/indicadores. Hoy
--                   cada serie tiene uno solo (120.130 de 120.130); una con dos contaría sus
--                   entidades en los dos.
--   n_unidades      entidades canónicas distintas con dato (para «hay dato en 52 de 52»: el total
--                   del nivel lo da geo.niveles_de / geo.nivel_local).
--   n_obs           observaciones con valor de esas unidades (para estimar celdas antes de leer).
--   anyo_desde, anyo_hasta  el primer y el último año con dato de esas unidades (los años
--                   exactos de la serie, sin ámbito, siguen en catalogo_cobertura.anyos).
--
-- CANÓNICAS. Una observación cuelga de una entidad (la canónica, por cómo eligió la 171); su
-- sitio en una cartografía puede estar en una equivalente (el dato adm1 de EE. UU. en la entidad
-- de Natural Earth, el polígono en la de CGAZ): se busca por la clase entera (la canónica y las
-- que la tienen por canónica), y los antepasados del camino, que son ids crudos de cada
-- cartografía, se pasan también a su canónica (el ámbito de un condado de CGAZ es el estado
-- canónico, no el crudo de CGAZ). Todos los tramos de vigencia de una unidad cuentan (un
-- municipio que cambió de provincia está en las dos), cada unidad una vez por ámbito. Lo que no
-- está en ninguna cartografía sin fecha (hoy 670 polities de hist.polity con dato de país, el
-- agregado Mundo) no sale: las cartografías con fecha no tienen filas en ubicacion_nivel.
--
-- LA LEE LA APP (fase 4, /api/catalogo y el resolvedor de /api/datos): «qué series tienen dato
-- bajo este ámbito a esta profundidad» por (cartografia_id, ambito_id, profundidad), y «dónde
-- tiene dato este indicador» por la clave de la serie (el índice único empieza por indicador).
-- Se cruza con catalogo_cobertura por (indicador, metadata, dimensiones, nivel_dato = nivel,
-- source_id).
--
-- DEPENDE de dos vistas materializadas (catalogo_entidad_serie, catalogo_serie_nivel) y de
-- geo.ubicacion_nivel, geo.entidad (canonica_id, clase) e indicadores.fuente_serie: una
-- migración que recree una de las dos vistas o toque esas columnas tiene que tirar antes esta
-- (pg_depend). Se queda vieja si cambia la jerarquía o las equivalencias sin ingesta detrás:
-- tras `niveles-refrescar` o `equivalencias-aceptar`, `catalogo-refrescar`.
--
-- EL RELLENO VA FUERA. En la copia de la BD del PC el primer relleno tarda ~2 s (ver MEDIDO),
-- poco para la migración pero no para el ensayo en la BD de la web con un statement_timeout de
-- segundos y la máquina cargada; y nada lo lee todavía. Así que, como la 168-172, en una BD con
-- datos la vista nace sin poblar (WITH NO DATA) y la llena `catalogo-refrescar` (o la ingesta
-- siguiente, que refresca el catálogo al terminar). Con menos de 100.000 filas en
-- catalogo_entidad_serie (el baseline, una BD de tests) se llena aquí. Sin poblar, leerla da
-- error (como catalogo_cobertura en una BD sin la 106): quien la lea, que lo trate como
-- «sin cobertura por ámbito».
--
-- LOCKS. Todo es catálogo salvo el ALTER de catalogo_refresco (ACCESS EXCLUSIVE sobre una tabla
-- de una fila que la web no lee; la ingesta la escribe al final de cada refresco), que va al
-- final para retenerlo lo menos posible. Crear la vista toma ACCESS SHARE sobre lo que lee. El
-- relleno de una BD pequeña lee sin bloquear a nadie.
--
-- MEDIDO (2026-11-14). Copia de lo que lee la vista (geo.entidad 1,27 M, geo.ubicacion_nivel 1,0
-- M, fuente_serie 124.878, catalogo_entidad_serie 122.464) en un postgis/postgis:16-3.5-alpine con
-- los ajustes de datamaps-db y el work_mem de refrescar_catalogo (256 MB): REFRESH 1,9-2,4 s,
-- 33.480 filas, 5,5 MB (11 MB con índices). Lo que añade a refrescar_catalogo() (56 s en el PC,
-- 2026-11-05): REFRESH CONCURRENTLY 2,0-2,8 s, ANALYZE 0,15 s, recuento < 5 ms (~5 %).
--
-- No lee datos de la ingesta para decidir nada más que si cabe rellenarla aquí: pasa sobre el
-- baseline vacío (db/baseline/README.md).

-- ── 1. La vista ─────────────────────────────────────────────────────────────────────
CREATE MATERIALIZED VIEW indicadores.catalogo_serie_ambito AS
WITH dato AS (
    -- Serie del catálogo × entidad canónica con dato.
    SELECT fs.indicador, fs.metadata, fs.dimensiones, sn.nivel AS nivel_dato, fs.source_id,
           coalesce(e.canonica_id, e.id) AS entidad_id,
           sum(s.n_obs)::bigint AS n_obs,
           min(s.anyo_desde) AS anyo_desde,
           max(s.anyo_hasta) AS anyo_hasta
      FROM indicadores.catalogo_entidad_serie s
      JOIN indicadores.catalogo_serie_nivel sn ON sn.serie_id = s.serie_id
      JOIN indicadores.fuente_serie fs ON fs.id = s.serie_id
      JOIN geo.entidad e ON e.id = s.entidad_id
     GROUP BY fs.indicador, fs.metadata, fs.dimensiones, sn.nivel, fs.source_id,
              coalesce(e.canonica_id, e.id)
), clase AS (
    -- Las entidades crudas de cada canónica con dato: ella y sus equivalentes (171).
    SELECT d.entidad_id AS canonica, d.entidad_id AS cruda
      FROM dato d
    UNION
    SELECT e.canonica_id, e.id
      FROM geo.entidad e
     WHERE e.canonica_id IN (SELECT d.entidad_id FROM dato d)
), mundo AS (
    SELECT min(e.id) AS id FROM geo.entidad e WHERE e.clase = 'mundo'
), sitio AS (
    -- Dónde está cada canónica: cartografía, profundidad y cada ámbito que la contiene (los
    -- antepasados de su camino y el mundo), una vez.
    SELECT DISTINCT c.canonica AS entidad_id, u.cartografia_id, u.profundidad,
           coalesce(a.canonica_id, a.id) AS ambito_id
      FROM clase c
      JOIN geo.ubicacion_nivel u ON u.entidad_id = c.cruda
      CROSS JOIN LATERAL unnest(u.camino || (SELECT m.id FROM mundo m)) AS k(id)
      JOIN geo.entidad a ON a.id = k.id
)
SELECT d.indicador, d.metadata, d.dimensiones, d.nivel_dato, d.source_id,
       s.cartografia_id, s.ambito_id, s.profundidad,
       count(*)::integer AS n_unidades,
       sum(d.n_obs)::bigint AS n_obs,
       min(d.anyo_desde) AS anyo_desde,
       max(d.anyo_hasta) AS anyo_hasta
  FROM dato d
  JOIN sitio s ON s.entidad_id = d.entidad_id
 GROUP BY d.indicador, d.metadata, d.dimensiones, d.nivel_dato, d.source_id,
          s.cartografia_id, s.ambito_id, s.profundidad
WITH NO DATA;

-- Único, solo columnas y sin WHERE: lo exige REFRESH … CONCURRENTLY. Ninguna es nula. Empieza
-- por la serie: «dónde tiene dato este indicador».
CREATE UNIQUE INDEX catalogo_serie_ambito_pk ON indicadores.catalogo_serie_ambito
    (indicador, nivel_dato, source_id, metadata, dimensiones, cartografia_id, ambito_id,
     profundidad);
-- «Qué hay bajo este ámbito a esta profundidad, con esta cartografía».
CREATE INDEX catalogo_serie_ambito_ambito ON indicadores.catalogo_serie_ambito
    (cartografia_id, ambito_id, profundidad);

COMMENT ON MATERIALIZED VIEW indicadores.catalogo_serie_ambito IS
    'Cobertura del catálogo por ámbito (173, ING-26): por serie del catálogo (indicador, '
    'metadata, dimensiones, nivel_dato, source_id: la clave de catalogo_cobertura), cartografía, '
    'ámbito (entidad canónica que contiene las unidades: cada antepasado en esa cartografía y el '
    'mundo) y profundidad declarada de las unidades, cuántas tienen dato, sus observaciones y '
    'sus años. Desde catalogo_entidad_serie × geo.ubicacion_nivel por geo.canonica. La refresca '
    'indicadores.refrescar_catalogo().';
COMMENT ON COLUMN indicadores.catalogo_serie_ambito.nivel_dato IS
    'Nivel de las observaciones (indicadores.nivel_esquema): el token con que se piden.';
COMMENT ON COLUMN indicadores.catalogo_serie_ambito.ambito_id IS
    'Entidad canónica bajo la que están las unidades (un antepasado en la cartografía o el '
    'mundo). La unidad no es ámbito de sí misma: eso es catalogo_entidad_serie.';
COMMENT ON COLUMN indicadores.catalogo_serie_ambito.profundidad IS
    'Profundidad declarada de las unidades en la cartografía (geo.ubicacion_nivel, 169).';
COMMENT ON COLUMN indicadores.catalogo_serie_ambito.n_unidades IS
    'Entidades canónicas distintas con dato a esa profundidad bajo el ámbito.';
COMMENT ON COLUMN indicadores.catalogo_serie_ambito.n_obs IS
    'Observaciones con valor de esas unidades en la serie del catálogo.';

-- ── 2. Permisos de la web (148) ─────────────────────────────────────────────────────
-- Explícito, como la 159 y la 167 (las DEFAULT PRIVILEGES valen solo si migra el mismo rol).
GRANT SELECT ON indicadores.catalogo_serie_ambito TO app_web;

-- ── 3. El refresco ──────────────────────────────────────────────────────────────────
-- La de la 116, cuerpo incluido, con la vista nueva al final (lee catalogo_entidad_serie y
-- catalogo_serie_nivel, que se refrescan antes). OJO: sin la cláusula SET, CREATE OR REPLACE la
-- quitaría (116). Sin poblar (esta migración en una BD con datos), CONCURRENTLY no vale: la
-- primera vez va sin él, con la vista bloqueada mientras dura (~2-3 s; nadie la lee aún).
CREATE OR REPLACE FUNCTION indicadores.refrescar_catalogo(concurrente boolean DEFAULT true)
 RETURNS indicadores.catalogo_refresco
 LANGUAGE plpgsql
 SET work_mem TO '256MB'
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
    -- 173: cobertura por ambito, detras de las dos que lee. Sin poblar, sin CONCURRENTLY.
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_serie_ambito',
                   CASE WHEN (SELECT m.ispopulated FROM pg_catalog.pg_matviews m
                               WHERE m.schemaname = 'indicadores'
                                 AND m.matviewname = 'catalogo_serie_ambito')
                        THEN modo ELSE '' END);

    -- `REFRESH` reescribe las filas pero NO recalcula las estadisticas, y el autovacuum no
    -- entra en las vistas materializadas.
    ANALYZE indicadores.catalogo_variante;
    ANALYZE indicadores.catalogo_serie_nivel;
    ANALYZE indicadores.catalogo_entidad_serie;
    ANALYZE indicadores.catalogo_cobertura;
    ANALYZE indicadores.catalogo_serie_ambito;

    INSERT INTO indicadores.catalogo_refresco (id, refrescado_en, ms, n_variantes, n_serie_nivel,
                                               n_cobertura, n_serie_ambito)
    VALUES (
        true,
        now(),
        (EXTRACT(EPOCH FROM clock_timestamp() - t0) * 1000)::int,
        (SELECT count(*) FROM indicadores.catalogo_variante),
        (SELECT count(*) FROM indicadores.catalogo_serie_nivel),
        (SELECT count(*) FROM indicadores.catalogo_cobertura),
        (SELECT count(*) FROM indicadores.catalogo_serie_ambito)
    )
    ON CONFLICT (id) DO UPDATE
       SET refrescado_en  = EXCLUDED.refrescado_en,
           ms             = EXCLUDED.ms,
           n_variantes    = EXCLUDED.n_variantes,
           n_serie_nivel  = EXCLUDED.n_serie_nivel,
           n_cobertura    = EXCLUDED.n_cobertura,
           n_serie_ambito = EXCLUDED.n_serie_ambito
    RETURNING * INTO fila;

    RETURN fila;
END;
$function$;

-- ── 4. Si cabe, aquí mismo ──────────────────────────────────────────────────────────
-- Con las dos vistas que lee pobladas y menos de 100.000 filas en catalogo_entidad_serie (el
-- baseline, una BD de tests), se llena ya; en una BD con datos, `catalogo-refrescar` después
-- (ver la cabecera). Contar hasta 100.001 filas lee como mucho esas. Un IF dentro de otro, no
-- un AND: leer una vista sin poblar da error al preparar la consulta, aunque no se llegue a leer.
DO $$
BEGIN
    IF (SELECT bool_and(m.ispopulated) FROM pg_catalog.pg_matviews m
         WHERE m.schemaname = 'indicadores'
           AND m.matviewname IN ('catalogo_entidad_serie', 'catalogo_serie_nivel')) THEN
        IF (SELECT count(*) FROM (SELECT 1 FROM indicadores.catalogo_entidad_serie
                                   LIMIT 100001) x) <= 100000 THEN
            REFRESH MATERIALIZED VIEW indicadores.catalogo_serie_ambito;
            ANALYZE indicadores.catalogo_serie_ambito;
        END IF;
    END IF;
END $$;

-- ── 5. Su contador, al final (el único ACCESS EXCLUSIVE) ────────────────────────────
ALTER TABLE indicadores.catalogo_refresco ADD COLUMN IF NOT EXISTS n_serie_ambito integer;

DO $$
BEGIN
    IF (SELECT m.ispopulated FROM pg_catalog.pg_matviews m
         WHERE m.schemaname = 'indicadores' AND m.matviewname = 'catalogo_serie_ambito') THEN
        UPDATE indicadores.catalogo_refresco
           SET n_serie_ambito = (SELECT count(*) FROM indicadores.catalogo_serie_ambito);
    END IF;
END $$;
