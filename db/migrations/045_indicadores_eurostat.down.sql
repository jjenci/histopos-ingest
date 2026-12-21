-- Revierte la ingesta regional de Eurostat (mapeo NUTS + taxonomia + alta).
--
-- DESTRUCTIVO, igual que el `down` de la 036 y el de la 044: `fuente_serie.indicador`
-- tiene FK contra `indicador.codigo`, asi que retirar los codigos exige retirar antes
-- las series publicadas bajo ellos y sus observaciones.
--
-- Se retiran DOS conjuntos, no uno:
--   · las series de los 3 codigos nuevos, y
--   · TODAS las series de `eurostat_dissemination`, incluidas las que reutilizan
--     codigo ajeno (`poblacion`, `esperanza_vida`, `tasa_paro_oit`).
-- Esos tres codigos NO se borran —los creo otra migracion y los comparten INE, FMI y
-- Banco Mundial— pero sus series de Eurostat si: dejarlas vivas mientras se borra el
-- `dataset_version` las dejaria apuntando a una edicion inexistente y saldrian de
-- `v_observacion` con `dataset` a NULL, que es el estado a medias que la 045 evita.
--
-- El raw lake (raw_sources + raw_documents + raw_snapshots + blobs) NO se toca, de
-- modo que volver a aplicar la 045 y reingerir reconstruye el estado sin volver a
-- descargar nada. Por eso tampoco se borra la fila de `raw.raw_sources`: es catalogo
-- de fuente, no dato publicado, y de ella cuelgan snapshots y runs.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND (fs.source_id = 'eurostat_dissemination'
        OR fs.indicador IN ('pib_eur', 'pib_per_capita_eur', 'renta_disponible_hogares'));

DELETE FROM indicadores.fuente_serie
 WHERE source_id = 'eurostat_dissemination'
    OR indicador IN ('pib_eur', 'pib_per_capita_eur', 'renta_disponible_hogares');

-- Politica de dato: hay que quitarla antes de borrar el indicador y el dataset, que
-- tienen FK. Se borra tanto lo que apunta al dataset de Eurostat como lo de los
-- codigos nuevos, incluida la fila ('poblacion','provincia') que la 045 escribio
-- apuntando al INE: la sembro esta migracion, asi que le toca retirarla. La regla
-- ('poblacion','*') de la 043 sigue en pie y vuelve a gobernar el nivel provincia.
DELETE FROM indicadores.preferencia_dato
 WHERE dataset = 'eurostat_dissemination'
    OR indicador IN ('pib_eur', 'pib_per_capita_eur', 'renta_disponible_hogares')
    OR (indicador, nivel) IN (
         ('poblacion', 'ccaa'),
         ('poblacion', 'provincia'),
         ('esperanza_vida', 'ccaa'),
         ('tasa_paro_oit', 'ccaa'));

-- Alta en el Gestor de datos activos: edicion primero, dataset despues (FK).
DELETE FROM indicadores.dataset_version WHERE dataset = 'eurostat_dissemination';
DELETE FROM indicadores.dataset         WHERE codigo  = 'eurostat_dissemination';

DELETE FROM indicadores.indicador
 WHERE codigo IN ('pib_eur', 'pib_per_capita_eur', 'renta_disponible_hogares');

-- El mapeo territorial se va entero: sin el, la fuente no sabria colocar un solo
-- dato, y volver a aplicar la 045 lo siembra de nuevo.
DROP TABLE geo.nuts_region;
