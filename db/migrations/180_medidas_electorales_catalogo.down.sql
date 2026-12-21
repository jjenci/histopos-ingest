-- Deshace la 180 (enmienda E.4 del plan de la fase 5: solo se borra lo que la 180 creó):
--   · fuera los triggers de elections y sincronizar_catalogo;
--   · fuera las 10 medidas electorales (con ellas, por ON DELETE CASCADE de la 161, las reglas
--     no agregables del voto limitado) y los 5 ejes electorales (con ellos, sus valores: los de
--     vuelta, tier y jurisdiccion);
--   · validar_expresion vuelve a la de la 161 (un valor fuera de dimension_valor no se admite);
--   · fuera las columnas dominio y ejes de indicador, dominio y abierta de dimension, y el trigger
--     de los ejes.
-- Mismos locks y en el mismo orden que el up.

DO $$
DECLARE
    intento int := 0;
    v_lock_timeout text := current_setting('lock_timeout');
BEGIN
    LOOP
        BEGIN
            PERFORM set_config('lock_timeout', '20ms', true);
            LOCK TABLE indicadores.indicador, indicadores.dimension
                IN ACCESS EXCLUSIVE MODE NOWAIT;
            LOCK TABLE elections.jurisdiccion, elections.regla_reparto
                IN SHARE ROW EXCLUSIVE MODE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            intento := intento + 1;
            IF intento >= 600 THEN
                RAISE EXCEPTION 'sin los locks del down de la 180 tras 30 s'
                      USING HINT = 'Espera a que acaben las consultas o cargas largas y repite.';
            END IF;
            PERFORM pg_sleep(0.05);
        END;
    END LOOP;
    PERFORM set_config('lock_timeout', v_lock_timeout, true);
END $$;

DROP TRIGGER trg_regla_reparto_catalogo ON elections.regla_reparto;
DROP TRIGGER trg_jurisdiccion_catalogo ON elections.jurisdiccion;
DROP FUNCTION elections.trg_sincronizar_catalogo();
DROP FUNCTION elections.sincronizar_catalogo();

DELETE FROM indicadores.indicador
 WHERE codigo IN ('votos', 'escanos', 'escanos_en_juego', 'censo_electoral', 'votantes',
                  'votos_validos', 'votos_blancos', 'votos_nulos', 'participacion', 'pct_votos');

DELETE FROM indicadores.dimension
 WHERE clave IN ('jurisdiccion', 'vuelta', 'tier', 'partido', 'candidatura');

DROP TRIGGER trg_indicador_ejes ON indicadores.indicador;
DROP FUNCTION indicadores.validar_ejes_indicador();

-- La de la 161, tal cual.
CREATE OR REPLACE FUNCTION indicadores.validar_expresion(expresion jsonb, contexto text) RETURNS void
LANGUAGE plpgsql STABLE AS $fn$
DECLARE k text; v text;
BEGIN
    IF jsonb_typeof(expresion) <> 'object' THEN
        RAISE EXCEPTION '% debe ser un objeto jsonb', contexto;
    END IF;
    FOR k, v IN SELECT * FROM jsonb_each_text(expresion) LOOP
        IF v IS NULL THEN
            PERFORM 1 FROM indicadores.dimension d WHERE d.clave = k;
        ELSE
            PERFORM 1 FROM indicadores.dimension_valor dv
              WHERE dv.dimension = k AND dv.valor = v;
        END IF;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'dimension desconocida %=% en %', k, v, contexto;
        END IF;
    END LOOP;
END $fn$;

COMMENT ON FUNCTION indicadores.validar_expresion(jsonb, text) IS
    'Valida una expresión (objeto eje → valor; null = eje ausente) contra el vocabulario de '
    'dimension/dimension_valor (161). La usan los triggers de expresion_defecto (097), '
    'peso_dimensiones y regla_agregacion_expresion.cuando.';

ALTER TABLE indicadores.dimension
    DROP COLUMN abierta,
    DROP COLUMN dominio;

ALTER TABLE indicadores.indicador
    DROP COLUMN ejes,
    DROP COLUMN dominio;
