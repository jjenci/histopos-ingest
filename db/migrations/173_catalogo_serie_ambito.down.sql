-- Deshace la 173: refrescar_catalogo() vuelve a la de la 116 (con su SET work_mem, letra a
-- letra) y se van la vista de cobertura por ámbito y su contador. Primero la función (solo
-- nombra la vista dentro de EXECUTE: no depende de ella), luego la vista y al final la columna
-- (cambia el tipo fila que la función devuelve, como el down de la 106).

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

DROP MATERIALIZED VIEW IF EXISTS indicadores.catalogo_serie_ambito;
ALTER TABLE indicadores.catalogo_refresco DROP COLUMN IF EXISTS n_serie_ambito;
