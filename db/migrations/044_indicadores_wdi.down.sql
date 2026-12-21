-- Revierte la taxonomia demografica y social del Banco Mundial (WDI).
--
-- DESTRUCTIVO, igual que el `down` de la 036: `fuente_serie.indicador` tiene FK
-- contra `indicador.codigo`, asi que retirar los codigos exige retirar antes las
-- series publicadas bajo ellos y sus observaciones.
--
-- Se retiran DOS conjuntos, no uno:
--   · las series de los 12 codigos nuevos, y
--   · TODAS las series de `wb_wdi_2026_07`, incluida SP.POP.TOTL -> `poblacion`.
-- El codigo `poblacion` NO se borra (lo creo otra migracion y lo comparten INE y
-- FMI), pero su serie del WDI si: dejarla viva mientras se borra el
-- `dataset_version` la dejaria apuntando a una edicion inexistente y saldria de
-- `v_observacion` con `dataset` a NULL, que es justo el estado a medias que la
-- migracion venia a evitar.
--
-- El raw lake (raw_sources + raw_documents + raw_snapshots + blobs) NO se toca, de
-- modo que volver a aplicar la 044 y reingerir reconstruye el estado sin volver a
-- descargar nada. Por eso tampoco se borra la fila de `raw.raw_sources`: es
-- catalogo de fuente, no dato publicado, y de ella cuelgan snapshots y runs.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND (fs.source_id = 'wb_wdi_2026_07'
        OR fs.indicador IN (
           'superficie', 'esperanza_vida', 'fecundidad', 'poblacion_65_mas_pct',
           'poblacion_urbana_pct', 'uso_internet_pct', 'gini', 'tasa_paro_oit',
           'co2_per_capita', 'gasto_educacion_pct_pib', 'gasto_sanitario_pct_pib',
           'densidad'));

DELETE FROM indicadores.fuente_serie
 WHERE source_id = 'wb_wdi_2026_07'
    OR indicador IN (
       'superficie', 'esperanza_vida', 'fecundidad', 'poblacion_65_mas_pct',
       'poblacion_urbana_pct', 'uso_internet_pct', 'gini', 'tasa_paro_oit',
       'co2_per_capita', 'gasto_educacion_pct_pib', 'gasto_sanitario_pct_pib',
       'densidad');

-- Politica de dato: nadie la sembro en la 044 para estos codigos (un solo dataset
-- los publica, asi que no hay nada que desempatar), pero si alguien la fijo despues
-- hay que quitarla antes de borrar el indicador y el dataset, que tienen FK.
DELETE FROM indicadores.preferencia_dato
 WHERE dataset = 'wb_wdi'
    OR indicador IN (
       'superficie', 'esperanza_vida', 'fecundidad', 'poblacion_65_mas_pct',
       'poblacion_urbana_pct', 'uso_internet_pct', 'gini', 'tasa_paro_oit',
       'co2_per_capita', 'gasto_educacion_pct_pib', 'gasto_sanitario_pct_pib',
       'densidad');

-- Alta en el Gestor de datos activos: edicion primero, dataset despues (FK).
DELETE FROM indicadores.dataset_version WHERE dataset = 'wb_wdi';
DELETE FROM indicadores.dataset         WHERE codigo  = 'wb_wdi';

DELETE FROM indicadores.indicador
 WHERE codigo IN (
       'superficie', 'esperanza_vida', 'fecundidad', 'poblacion_65_mas_pct',
       'poblacion_urbana_pct', 'uso_internet_pct', 'gini', 'tasa_paro_oit',
       'co2_per_capita', 'gasto_educacion_pct_pib', 'gasto_sanitario_pct_pib',
       'densidad');
