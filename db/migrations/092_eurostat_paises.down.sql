-- Revierte la 092: las 19 series de Eurostat a nivel pais.
--
-- DESTRUCTIVO, igual que la 091: hay que retirar antes las series y observaciones
-- publicadas bajo los codigos nuevos, por la FK de `fuente_serie.indicador`.
--
-- De los cinco codigos que ya existian solo se retira la serie de Eurostat A
-- NIVEL PAIS (las regionales de la 045 no se tocan) y las preferencias que esta
-- migracion anadio. Las filas de titular (prioridad 1) de `saldo_fiscal`, `gini`
-- y `gasto_educacion_pct_pib` tambien se quitan: no existian antes y, con un
-- solo proveedor otra vez, no hacen falta.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.source_id = 'eurostat_dissemination'
   AND (fs.indicador IN ('gasto_defensa_pct_pib', 'gasto_salud_publico_pct_pib', 'matrimonios',
                         'tasa_nupcialidad', 'divorcios', 'tasa_divorcios', 'tasa_riesgo_pobreza',
                         'matriculaciones_turismos', 'tasa_paro_mensual', 'ipca_variacion_anual',
                         'rendimiento_bono_10a', 'ipi', 'comercio_minorista_volumen', 'ipri')
        OR (fs.indicador IN ('deuda_publica_bruta', 'saldo_fiscal', 'gasto_publico',
                             'gasto_educacion_pct_pib', 'gini')
            AND o.nivel = 'pais'));

DELETE FROM indicadores.fuente_serie fs
 WHERE fs.source_id = 'eurostat_dissemination'
   AND (fs.indicador IN ('gasto_defensa_pct_pib', 'gasto_salud_publico_pct_pib', 'matrimonios',
                         'tasa_nupcialidad', 'divorcios', 'tasa_divorcios', 'tasa_riesgo_pobreza',
                         'matriculaciones_turismos', 'tasa_paro_mensual', 'ipca_variacion_anual',
                         'rendimiento_bono_10a', 'ipi', 'comercio_minorista_volumen', 'ipri')
        OR (fs.indicador IN ('deuda_publica_bruta', 'saldo_fiscal', 'gasto_publico',
                             'gasto_educacion_pct_pib', 'gini')
            AND NOT EXISTS (SELECT 1 FROM indicadores.observacion o WHERE o.serie_id = fs.id)));

DELETE FROM indicadores.preferencia_dato
 WHERE indicador IN ('gasto_defensa_pct_pib', 'gasto_salud_publico_pct_pib', 'matrimonios',
                     'tasa_nupcialidad', 'divorcios', 'tasa_divorcios', 'tasa_riesgo_pobreza',
                     'matriculaciones_turismos', 'tasa_paro_mensual', 'ipca_variacion_anual',
                     'rendimiento_bono_10a', 'ipi', 'comercio_minorista_volumen', 'ipri')
    OR (nivel = 'pais' AND dataset = 'eurostat_dissemination'
        AND indicador IN ('deuda_publica_bruta', 'saldo_fiscal', 'gasto_publico',
                          'gasto_educacion_pct_pib', 'gini'))
    OR (nivel = 'pais' AND prioridad = 1
        AND (indicador, dataset) IN (('saldo_fiscal', 'imf_fm'), ('gini', 'wb_wdi'),
                                     ('gasto_educacion_pct_pib', 'wb_wdi')));

DELETE FROM indicadores.indicador
 WHERE codigo IN ('gasto_defensa_pct_pib', 'gasto_salud_publico_pct_pib', 'matrimonios',
                  'tasa_nupcialidad', 'divorcios', 'tasa_divorcios', 'tasa_riesgo_pobreza',
                  'matriculaciones_turismos', 'tasa_paro_mensual', 'ipca_variacion_anual',
                  'rendimiento_bono_10a', 'ipi', 'comercio_minorista_volumen', 'ipri');

UPDATE indicadores.dataset
   SET nombre = 'Eurostat — datos regionales (NUTS)'
 WHERE codigo = 'eurostat_dissemination';
