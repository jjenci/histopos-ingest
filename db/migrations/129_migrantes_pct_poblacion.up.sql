-- Migrantes internacionales como % de la población (ONU DESA, Table 3) y `normalizacion=total` en el stock (129).
--
-- POR QUE. Ampliacion de series por pais. La «Table 3» del mismo libro de la 124
-- trae el stock como % de la población total del país de destino (España 2024 = 18,51). Para no
-- mezclar expresiones en `migrantes_internacionales` (como `poblacion`, 097), las series del stock
-- en personas pasan a llevar `normalizacion=total` y las nuevas `normalizacion=pct_de_poblacion`
-- (± `sexo`). El dato por defecto no cambia: España 2024 = 8.870.527.
-- El catálogo (`catalogs/series_catalog.csv`) cambia igual: es el dueño de las dimensiones.

UPDATE indicadores.fuente_serie
   SET dimensiones = dimensiones || '{"normalizacion": "total"}'::jsonb
 WHERE source_id = 'undesa_migrant_stock_2024'
   AND indicador = 'migrantes_internacionales'
   AND NOT (dimensiones ? 'normalizacion');

UPDATE indicadores.indicador
   SET expresion_defecto = '{"normalizacion": "total"}'::jsonb
 WHERE codigo = 'migrantes_internacionales';

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.fuente_serie
     WHERE indicador = 'migrantes_internacionales' AND NOT (dimensiones ? 'normalizacion');
    ASSERT n = 0, 'Migración 129: quedan series de migrantes sin normalizacion';
    SELECT count(*) INTO n FROM indicadores.indicador
     WHERE codigo = 'migrantes_internacionales'
       AND expresion_defecto = '{"normalizacion": "total"}'::jsonb;
    ASSERT n = 1, 'Migración 129: la expresión por defecto no quedó en normalizacion=total';
END $$;
