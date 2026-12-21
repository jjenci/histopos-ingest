-- Revierte la 091: las nueve series del WDI de estructura de edad, natalidad,
-- mortalidad, alfabetizacion, remesas y crecimiento real del PIB.
--
-- DESTRUCTIVO, igual que la 058: `fuente_serie.indicador` tiene FK contra
-- `indicador.codigo`, asi que hay que retirar antes las series y observaciones.
--
-- `crecimiento_pib_real` NO se borra: existia antes y lo sigue sirviendo el FPP
-- del FMI. Solo se retiran su serie del WDI y su preferencia de prioridad 2.
-- El dataset `wb_wdi` y su fuente tampoco se tocan (alta en la 044).

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND (fs.indicador IN ('poblacion_0_14_pct', 'poblacion_15_64_pct', 'natalidad_bruta',
                         'mortalidad_bruta', 'alfabetizacion_adultos_pct',
                         'alfabetizacion_jovenes_pct', 'remesas_recibidas', 'remesas_enviadas')
        OR (fs.indicador = 'crecimiento_pib_real' AND fs.source_id = 'wb_wdi_2026_07'));

DELETE FROM indicadores.fuente_serie
 WHERE indicador IN ('poblacion_0_14_pct', 'poblacion_15_64_pct', 'natalidad_bruta',
                     'mortalidad_bruta', 'alfabetizacion_adultos_pct',
                     'alfabetizacion_jovenes_pct', 'remesas_recibidas', 'remesas_enviadas')
    OR (indicador = 'crecimiento_pib_real' AND source_id = 'wb_wdi_2026_07');

DELETE FROM indicadores.preferencia_dato
 WHERE indicador IN ('poblacion_0_14_pct', 'poblacion_15_64_pct', 'natalidad_bruta',
                     'mortalidad_bruta', 'alfabetizacion_adultos_pct',
                     'alfabetizacion_jovenes_pct', 'remesas_recibidas', 'remesas_enviadas')
    OR (indicador = 'crecimiento_pib_real' AND dataset = 'wb_wdi');

DELETE FROM indicadores.indicador
 WHERE codigo IN ('poblacion_0_14_pct', 'poblacion_15_64_pct', 'natalidad_bruta',
                  'mortalidad_bruta', 'alfabetizacion_adultos_pct',
                  'alfabetizacion_jovenes_pct', 'remesas_recibidas', 'remesas_enviadas');
