-- Deshace la 164: la regla y la magnitud vuelven a ser anulables (como tras la 162). Los
-- valores se quedan; los comentarios de columna vuelven a los de la 161.

ALTER TABLE indicadores.indicador
    ALTER COLUMN magnitud DROP NOT NULL,
    ALTER COLUMN agregacion DROP NOT NULL;

COMMENT ON COLUMN indicadores.indicador.magnitud IS
    'Tipo de magnitud (161): extensiva (se suma: personas, euros), intensiva (tasa, ratio, '
    'per cápita) o indice (adimensional, sin agregado). NULL hasta la 162; NOT NULL desde la 164.';
COMMENT ON COLUMN indicadores.indicador.agregacion IS
    'Regla de agregación entre ubicaciones (161): suma, media_ponderada (por peso_indicador) o '
    'no_agregable. Las reglas de dimension_valor y regla_agregacion_expresion mandan sobre esta.';
