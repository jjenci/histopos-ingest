-- Deshace la 161: deja el catálogo como en la 160. Se pierden las reglas que hubiera
-- (las vuelve a escribir la 162 al subir otra vez). Los GRANT de columna y de la tabla
-- nueva se van con ellas.

DROP TRIGGER IF EXISTS trg_indicador_regla_agregacion ON indicadores.indicador;
DROP TRIGGER IF EXISTS trg_dimension_valor_regla_agregacion ON indicadores.dimension_valor;
DROP TABLE IF EXISTS indicadores.regla_agregacion_expresion;
DROP FUNCTION IF EXISTS indicadores.validar_regla_agregacion();

ALTER TABLE indicadores.dimension_valor
    DROP COLUMN IF EXISTS peso_hereda,
    DROP COLUMN IF EXISTS peso_dimensiones,
    DROP COLUMN IF EXISTS peso_indicador,
    DROP COLUMN IF EXISTS agregacion,
    DROP COLUMN IF EXISTS magnitud;

ALTER TABLE indicadores.indicador
    DROP COLUMN IF EXISTS peso_hereda,
    DROP COLUMN IF EXISTS peso_dimensiones,
    DROP COLUMN IF EXISTS peso_indicador,
    DROP COLUMN IF EXISTS agregacion,
    DROP COLUMN IF EXISTS magnitud;

-- La función de la 097, tal cual estaba (sin la común).
CREATE OR REPLACE FUNCTION indicadores.validar_expresion_defecto() RETURNS trigger
LANGUAGE plpgsql AS $fn$
DECLARE k text; v text;
BEGIN
    IF jsonb_typeof(NEW.expresion_defecto) <> 'object' THEN
        RAISE EXCEPTION 'indicador.expresion_defecto debe ser un objeto jsonb (indicador %)',
              NEW.codigo;
    END IF;
    FOR k, v IN SELECT * FROM jsonb_each_text(NEW.expresion_defecto) LOOP
        -- `null` = el eje debe estar ausente: basta con que la dimension exista.
        IF v IS NULL THEN
            PERFORM 1 FROM indicadores.dimension d WHERE d.clave = k;
        ELSE
            PERFORM 1 FROM indicadores.dimension_valor dv
              WHERE dv.dimension = k AND dv.valor = v;
        END IF;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'dimension desconocida %=% en la expresion por defecto de %',
                  k, v, NEW.codigo;
        END IF;
    END LOOP;
    RETURN NEW;
END $fn$;

DROP FUNCTION IF EXISTS indicadores.validar_expresion(jsonb, text);
