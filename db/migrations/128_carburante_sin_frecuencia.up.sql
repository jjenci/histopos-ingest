-- Los precios de carburante, sin la clave `frecuencia` (128).
--
-- POR QUE. La 126 guardó las seis series del Weekly Oil Bulletin con `frecuencia=semanal` y puso
-- esa clave también en `indicador.expresion_defecto`. Pero la regla de la 094 es que la AUSENCIA
-- de `frecuencia` es la frecuencia principal del indicador, y solo las expresiones secundarias
-- llevan la clave; la app exige la clave ausente cuando no se pide (`AUSENCIA_DIMENSION`). Con
-- las dos cosas a la vez, pedir el carburante a secas exigía `frecuencia` ausente y `semanal` al
-- mismo tiempo: 0 países. La semanal es la única frecuencia de estos dos indicadores, así que es
-- la principal y va sin clave. El catálogo (`catalogs/series_catalog.csv`) cambia igual.

UPDATE indicadores.fuente_serie
   SET dimensiones = dimensiones - 'frecuencia'
 WHERE indicador IN ('precio_carburante', 'precio_carburante_sin_impuestos')
   AND dimensiones ? 'frecuencia';

UPDATE indicadores.indicador
   SET expresion_defecto = expresion_defecto - 'frecuencia'
 WHERE codigo IN ('precio_carburante', 'precio_carburante_sin_impuestos');

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.fuente_serie
     WHERE indicador IN ('precio_carburante', 'precio_carburante_sin_impuestos')
       AND dimensiones ? 'frecuencia';
    ASSERT n = 0, 'Migración 128: quedan series de carburante con frecuencia';
    SELECT count(*) INTO n FROM indicadores.indicador
     WHERE codigo IN ('precio_carburante', 'precio_carburante_sin_impuestos')
       AND expresion_defecto = '{"carburante": "gasolina_95"}'::jsonb;
    ASSERT n = 2, 'Migración 128: la expresión por defecto no quedó en gasolina 95';
END $$;
