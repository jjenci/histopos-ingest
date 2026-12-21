-- Revierte la 129: las series del stock vuelven a no llevar `normalizacion`.
-- Las series % (normalizacion=pct_de_poblacion) y sus observaciones se borran; se regeneran
-- reingiriendo con el catálogo anterior o rehaciendo la ingesta.
DELETE FROM indicadores.observacion
 WHERE serie_id IN (SELECT id FROM indicadores.fuente_serie
                     WHERE source_id = 'undesa_migrant_stock_2024'
                       AND dimensiones->>'normalizacion' = 'pct_de_poblacion');
DELETE FROM indicadores.fuente_serie
 WHERE source_id = 'undesa_migrant_stock_2024' AND dimensiones->>'normalizacion' = 'pct_de_poblacion';
UPDATE indicadores.fuente_serie SET dimensiones = dimensiones - 'normalizacion'
 WHERE source_id = 'undesa_migrant_stock_2024' AND indicador = 'migrantes_internacionales';
UPDATE indicadores.indicador SET expresion_defecto = '{}'::jsonb WHERE codigo = 'migrantes_internacionales';
