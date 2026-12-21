-- Memoria para `refrescar_catalogo()` (116).
--
-- POR QUE. Los REFRESH de las matviews del catalogo recorren `indicadores.observacion`
-- entera (5,5 M filas) con DISTINCT / GROUP BY y, con el work_mem por defecto (4 MB),
-- se derraman a disco: la 050 ya anotaba 339 MB de ficheros temporales solo para
-- `catalogo_serie_nivel`, y en la vida de la BD van ~7 GB en ficheros temporales.
-- Subir el work_mem de TODA la base para una funcion que corre tras cada ingesta
-- no tiene sentido: se sube solo dentro de ella.
--
-- QUE HACE. Redefine la funcion de la 106 IGUAL, cuerpo incluido, con una clausula
-- `SET work_mem = '256MB'`: Postgres la aplica al entrar y la deshace al salir, asi
-- que vale para los REFRESH (tambien los CONCURRENTLY) y los ANALYZE de dentro y no
-- toca la sesion que la llama.
--
-- OJO al copiarla en una migracion futura: `CREATE OR REPLACE FUNCTION` sin la
-- clausula SET la QUITA.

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
