-- Deshace la 176: fuera los triggers de fecha y el CHECK observacion_fecha_no_nula de
-- observacion, fuente_serie.frecuencia (con su FK y su trigger), indicadores.fecha_de_periodo,
-- las dos funciones de trigger e indicadores.frecuencia (con sus GRANT).
--
-- LAS FECHAS SE QUEDAN. Las que pusieron el trigger o fechas-completar son el primer día de su
-- periodo, un dato correcto: el down no las vuelve a NULL (tampoco sabría cuáles eran). La
-- periodicidad de cada serie tampoco cambia: el trigger la ha mantenido igual a la frecuencia.
--
-- LOCKS. ACCESS EXCLUSIVE sobre fuente_serie y observacion hasta el COMMIT, tomados como en el up
-- (las dos a la vez, NOWAIT y reintentos). Solo catálogo: el DROP COLUMN no reescribe la tabla.
-- Milisegundos.

DO $$
DECLARE
    intento int := 0;
BEGIN
    LOOP
        BEGIN
            LOCK TABLE indicadores.fuente_serie, indicadores.observacion
                IN ACCESS EXCLUSIVE MODE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            intento := intento + 1;
            IF intento >= 600 THEN
                RAISE EXCEPTION 'sin ACCESS EXCLUSIVE sobre fuente_serie y observacion tras 30 s'
                      USING HINT = 'Hay consultas, cargas o un autovacuum largos: espera y repite.';
            END IF;
            PERFORM pg_sleep(0.05);
        END;
    END LOOP;
END $$;

DROP TRIGGER IF EXISTS trg_observacion_fecha ON indicadores.observacion;
DROP TRIGGER IF EXISTS trg_observacion_fecha_upd ON indicadores.observacion;
ALTER TABLE indicadores.observacion DROP CONSTRAINT IF EXISTS observacion_fecha_no_nula;
COMMENT ON COLUMN indicadores.observacion.fecha IS NULL;

DROP TRIGGER IF EXISTS trg_fuente_serie_frecuencia ON indicadores.fuente_serie;
ALTER TABLE indicadores.fuente_serie DROP COLUMN IF EXISTS frecuencia;

DROP FUNCTION IF EXISTS indicadores.observacion_fecha();
DROP FUNCTION IF EXISTS indicadores.fuente_serie_frecuencia();
DROP FUNCTION IF EXISTS indicadores.fecha_de_periodo(text);
DROP TABLE IF EXISTS indicadores.frecuencia;
