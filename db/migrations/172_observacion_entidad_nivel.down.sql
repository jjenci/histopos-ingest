-- Deshace la 172: entidad_id vuelve a admitir NULL, el trigger a la versión de la 082 (sin
-- error), y el nivel de observacion y de fuente_serie a sus CHECK literales de la 136 en vez de
-- la FK; fuera nivel_esquema.alias_de y la fila desconocido, y vuelve nivel_esquema_resuelve.
-- Si desde la 172 entró una observación o una serie con un nivel fuera de esas listas, o un
-- nivel sin esquema ni entidad fija, el down falla: no hay forma de expresarlo en la 171.
--
-- LOCKS. ACCESS EXCLUSIVE sobre las tres tablas hasta el COMMIT (tomado como en el up: las tres
-- a la vez, NOWAIT y reintentos). El CHECK literal de observacion
-- vuelve NOT VALID y solo se valida aquí con menos de 100.000 filas (como el up): en la tabla
-- grande vale para lo nuevo, y validarlo es `ALTER TABLE indicadores.observacion VALIDATE
-- CONSTRAINT observacion_nivel_check` aparte (SHARE UPDATE EXCLUSIVE: no bloquea). El de
-- fuente_serie (125.000 filas) se valida al crearlo.

-- ── El trigger de la 082, tal cual ──────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION indicadores.observacion_resolver_entidad()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.entidad_id IS NULL THEN
        NEW.entidad_id := indicadores.resolver_entidad(NEW.nivel, NEW.codigo_ine);
    END IF;
    RETURN NEW;
END $$;

COMMENT ON FUNCTION indicadores.observacion_resolver_entidad() IS NULL;

SELECT set_config('datamaps.m172_validar',
                  ((SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT 100001) x)
                   <= 100000)::text, true);

-- Las tres tablas a la vez y sin hacer cola, como el up.
DO $$
DECLARE
    intento int := 0;
BEGIN
    LOOP
        BEGIN
            LOCK TABLE indicadores.observacion, indicadores.fuente_serie, indicadores.nivel_esquema
                IN ACCESS EXCLUSIVE MODE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            intento := intento + 1;
            IF intento >= 600 THEN
                RAISE EXCEPTION 'sin ACCESS EXCLUSIVE sobre observacion, fuente_serie y nivel_esquema '
                                'tras 30 s: hay consultas, cargas o un autovacuum largos en curso';
            END IF;
            PERFORM pg_sleep(0.05);
        END;
    END LOOP;
END $$;

-- ── observacion: entidad anulable, nivel con su CHECK literal ───────────────────────
-- Tras la 172 sin observacion-validar, entidad_id aún admite NULL y sigue el CHECK: los dos
-- casos.
ALTER TABLE indicadores.observacion
    DROP CONSTRAINT IF EXISTS observacion_entidad_no_nula,
    ALTER COLUMN entidad_id DROP NOT NULL,
    DROP CONSTRAINT IF EXISTS observacion_nivel_fkey,
    ADD CONSTRAINT observacion_nivel_check
        CHECK (nivel = ANY (ARRAY['nacional', 'ccaa', 'provincia', 'municipio', 'pais', 'mundo',
                                  'adm1', 'adm2', 'adm3', 'adm4', 'adm5'])) NOT VALID;

DO $$
BEGIN
    IF current_setting('datamaps.m172_validar', true) = 'true' THEN
        ALTER TABLE indicadores.observacion VALIDATE CONSTRAINT observacion_nivel_check;
    END IF;
END $$;

COMMENT ON COLUMN indicadores.observacion.nivel IS NULL;
COMMENT ON COLUMN indicadores.observacion.entidad_id IS NULL;

-- ── fuente_serie: su CHECK literal ──────────────────────────────────────────────────
ALTER TABLE indicadores.fuente_serie
    DROP CONSTRAINT IF EXISTS fuente_serie_nivel_fkey,
    ADD CONSTRAINT fuente_serie_nivel_check
        CHECK (nivel = ANY (ARRAY['nacional', 'ccaa', 'provincia', 'municipio', 'pais', 'mundo', 'desconocido',
                                  'adm1', 'adm2', 'adm3', 'adm4', 'adm5']));

COMMENT ON COLUMN indicadores.fuente_serie.nivel IS NULL;

-- ── nivel_esquema: sin alias ni desconocido ─────────────────────────────────────────
ALTER TABLE indicadores.nivel_esquema DROP COLUMN IF EXISTS alias_de;
DELETE FROM indicadores.nivel_esquema WHERE nivel = 'desconocido';
ALTER TABLE indicadores.nivel_esquema
    ADD CONSTRAINT nivel_esquema_resuelve CHECK (esquema IS NOT NULL OR entidad_fija_id IS NOT NULL);
