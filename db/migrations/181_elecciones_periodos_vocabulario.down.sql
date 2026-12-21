-- Deshace la 181 (enmienda E.4 del plan de la fase 5: solo se borra lo que la 181 creó):
--   · fuera las vistas v_partido y v_eleccion_periodo;
--   · fuera color_partido_curado (con sus filas: las carga colores-partido-load desde el CSV),
--     jurisdiccion_tier y vocabulario;
--   · fuera orden, rotulo_camara y color_partido de jurisdiccion;
--   · los CHECK de regla_reparto.metodo y circunscripcion.metodo vuelven a los 11 métodos de la 156
--     (falla si alguna regla o circunscripción usa ya uno de los 8 que añadió la 181).
-- Mismos locks que el up.

DO $$
DECLARE
    intento int := 0;
    v_lock_timeout text := current_setting('lock_timeout');
BEGIN
    LOOP
        BEGIN
            PERFORM set_config('lock_timeout', '20ms', true);
            LOCK TABLE elections.jurisdiccion, elections.regla_reparto, elections.circunscripcion
                IN ACCESS EXCLUSIVE MODE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            intento := intento + 1;
            IF intento >= 600 THEN
                RAISE EXCEPTION 'sin los locks del down de la 181 tras 30 s'
                      USING HINT = 'Espera a que acaben las consultas o cargas largas y repite.';
            END IF;
            PERFORM pg_sleep(0.05);
        END;
    END LOOP;
    PERFORM set_config('lock_timeout', v_lock_timeout, true);
END $$;

DROP VIEW elections.v_partido;
DROP VIEW elections.v_eleccion_periodo;
DROP TABLE elections.color_partido_curado;
DROP TABLE elections.jurisdiccion_tier;

-- Los de la 156, tal cual.
ALTER TABLE elections.regla_reparto
    DROP CONSTRAINT regla_reparto_metodo_check,
    ADD CONSTRAINT regla_reparto_metodo_check
        CHECK (metodo IN ('dhondt', 'sainte_lague', 'hare', 'voto_limitado',
                          'mayoritario_plurinominal', 'fptp', 'dos_vueltas',
                          'mmp', 'mixto', 'stv', 'irv'));
ALTER TABLE elections.circunscripcion
    DROP CONSTRAINT circunscripcion_metodo_check,
    ADD CONSTRAINT circunscripcion_metodo_check
        CHECK (metodo IN ('dhondt', 'sainte_lague', 'hare', 'voto_limitado',
                          'mayoritario_plurinominal', 'fptp', 'dos_vueltas',
                          'mmp', 'mixto', 'stv', 'irv'));
COMMENT ON COLUMN elections.regla_reparto.metodo IS NULL;

ALTER TABLE elections.jurisdiccion
    DROP COLUMN orden,
    DROP COLUMN rotulo_camara,
    DROP COLUMN color_partido;

DROP TABLE elections.vocabulario;
