-- 164 · La regla de agregación y el tipo de magnitud pasan a ser obligatorios (fase 1, I4).
--
-- POR QUÉ. Decisión del dueño: «la regla de agregación es obligatoria en la BD (NOT NULL con
-- backfill completo) y un test de la ingesta impide publicar sin ella». La 161 creó las
-- columnas anulables y la 162 las rellenó; desde aquí un indicador sin `magnitud` o sin
-- `agregacion` no puede existir, y un alta que no las nombre falla en el acto en vez de
-- quedarse sin regla (antes caía a «suma» en la app aunque fuera una tasa).
--
-- QUIÉN ESCRIBE `indicador`. El alta y la edición desde /admin nombran las columnas desde
-- el paso A5 (createIndicador/updateIndicador de la app), que tiene que estar desplegado
-- ANTES de aplicar esta migración. La ingesta no da de alta indicadores (solo las
-- migraciones), y ingest/tests/test_catalogo_agregacion.py exige que toda alta de una
-- migración posterior a esta nombre `magnitud` y `agregacion`.
--
-- SOLO EN `indicador`. `regla_agregacion_expresion.agregacion` ya nace NOT NULL en la 161
-- (una regla por expresión sin regla no tiene sentido). En `dimension_valor` NULL sigue
-- siendo un valor legítimo: «este valor de eje no implica regla».
--
-- PRECONDICIÓN. Cero indicadores sin regla (scripts/verify_agregacion.sql lo comprueba y
-- los lista). Si hay alguno, la migración aborta antes del ALTER con la lista de códigos,
-- para que en otra BD (el VPS, con altas de /admin que el repo no conoce) se vea qué falta:
-- se les pone la regla desde /admin o con un UPDATE y se vuelve a migrar.

DO $chk$
DECLARE faltan text;
BEGIN
    SELECT string_agg(codigo || ' (' || concat_ws(', ',
                          CASE WHEN magnitud IS NULL THEN 'sin magnitud' END,
                          CASE WHEN agregacion IS NULL THEN 'sin agregacion' END) || ')',
                      '; ' ORDER BY codigo)
      INTO faltan
      FROM indicadores.indicador
     WHERE magnitud IS NULL OR agregacion IS NULL;
    IF faltan IS NOT NULL THEN
        RAISE EXCEPTION 'la 164 exige regla de agregación y magnitud en todo indicador; faltan: %',
              faltan
              USING HINT = 'Pónsela desde /admin (o con un UPDATE) y vuelve a migrar; '
                           'scripts/verify_agregacion.sql lista lo que falta.';
    END IF;
END
$chk$;

ALTER TABLE indicadores.indicador
    ALTER COLUMN magnitud SET NOT NULL,
    ALTER COLUMN agregacion SET NOT NULL;

COMMENT ON COLUMN indicadores.indicador.magnitud IS
    'Tipo de magnitud (161): extensiva (se suma: personas, euros), intensiva (tasa, ratio, '
    'per cápita) o indice (adimensional, sin agregado). Obligatoria desde la 164.';
COMMENT ON COLUMN indicadores.indicador.agregacion IS
    'Regla de agregación entre ubicaciones (161): suma, media_ponderada (por peso_indicador) o '
    'no_agregable. Las reglas de dimension_valor y regla_agregacion_expresion mandan sobre esta. '
    'Obligatoria desde la 164.';
