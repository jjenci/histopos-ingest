-- Revierte la 086: quita las dimensiones de todas las series y devuelve a
-- Maddison su unidad publicada anterior.
UPDATE indicadores.fuente_serie SET dimensiones = '{}'::jsonb WHERE dimensiones <> '{}'::jsonb;
UPDATE indicadores.fuente_serie SET unidad = 'US$ de 2011 (PPA)'   WHERE indicador = 'pib_per_capita_ppa_2011';
UPDATE indicadores.fuente_serie SET unidad = 'M US$ de 2011 (PPA)' WHERE indicador = 'pib_real_2011';
UPDATE indicadores.indicador SET unidad_defecto = 'US$ de 2011 (PPA)'   WHERE codigo = 'pib_per_capita_ppa_2011';
UPDATE indicadores.indicador SET unidad_defecto = 'M US$ de 2011 (PPA)' WHERE codigo = 'pib_real_2011';
