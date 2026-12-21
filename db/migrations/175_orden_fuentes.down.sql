-- Deshace la 175: fuera indicadores.orden_fuentes (con su GRANT), los niveles M49 region y
-- subregion de nivel_esquema y la columna ambito_entidad_id de preferencia_dato (con su índice
-- y su FK).
--
-- NO BORRA PREFERENCIAS. Una fila con ámbito, al perder la columna, pasaría a valer en todo el
-- mundo (una preferencia «dentro de España manda el INE» mandaría también en Francia): si hay
-- alguna, el down se para y hay que decidir antes qué hacer con ellas.
-- Los niveles M49 no se pueden quitar si ya los usa una serie o una observación (sus FK de la
-- 172 lo impiden con un error claro); en geo.nivel_local, nivel_dato vuelve a NULL solo (FK ON
-- DELETE SET NULL de la 169): lo vuelve a poner `niveles-load` tras subir otra vez.
--
-- LOCKS. El DROP COLUMN, el último: ACCESS EXCLUSIVE sobre preferencia_dato (277 filas) y, por
-- la FK, sobre geo.entidad; se toman antes sin hacer cola (ver abajo). Milisegundos.

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM indicadores.preferencia_dato WHERE ambito_entidad_id IS NOT NULL) THEN
        RAISE EXCEPTION 'hay preferencias con ámbito (preferencia_dato.ambito_entidad_id): '
                        'sin la columna valdrían en todo el mundo'
              USING HINT = 'Bórralas o pásalas a otra forma antes del down de la 175.';
    END IF;
END $$;

DROP FUNCTION IF EXISTS indicadores.orden_fuentes(text, text, jsonb, bigint[]);

DELETE FROM indicadores.nivel_esquema WHERE nivel IN ('region', 'subregion');

-- Quitar la FK toma ACCESS EXCLUSIVE también sobre geo.entidad (sus triggers), que la web lee a
-- todas horas: sin hacer cola (NOWAIT y reintentos cada 50 ms, hasta 30 s, como la 172), una
-- espera no frena a las lecturas que llegan detrás. En el ensayo del 2026-11-25 con la máquina
-- cargada, el DROP COLUMN en cola agotó un lock_timeout de 2 s.
DO $$
DECLARE
    intento int := 0;
BEGIN
    LOOP
        BEGIN
            LOCK TABLE indicadores.preferencia_dato, geo.entidad IN ACCESS EXCLUSIVE MODE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            intento := intento + 1;
            IF intento >= 600 THEN
                RAISE EXCEPTION 'sin ACCESS EXCLUSIVE sobre preferencia_dato y geo.entidad tras 30 s'
                      USING HINT = 'Hay lecturas o cargas largas de geo.entidad: espera y repite.';
            END IF;
            PERFORM pg_sleep(0.05);
        END;
    END LOOP;
END $$;

ALTER TABLE indicadores.preferencia_dato DROP COLUMN IF EXISTS ambito_entidad_id;
