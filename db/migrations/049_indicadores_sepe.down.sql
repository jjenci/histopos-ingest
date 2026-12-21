-- Revierte el alta del paro registrado municipal del SEPE.
--
-- DESTRUCTIVO con los datos publicados, igual que el `down` de la 044 y el de la
-- 045: se borran las series de la fuente y sus observaciones. El indicador
-- `paro_registrado` NO se borra —lo creo la taxonomia inicial y esta migracion no
-- lo invento— pero sus series SI: dejarlas vivas mientras se borra el
-- `dataset_version` las dejaria apuntando a una edicion inexistente y saldrian de
-- `v_observacion` con `dataset` a NULL, que es justo el estado a medias que la
-- 049 evita.
--
-- El raw lake (raw_sources + raw_documents + raw_snapshots + blobs) NO se toca, de
-- modo que volver a aplicar la 049 y reingerir reconstruye el estado sin volver a
-- descargar los ~200 MB de ficheros. Por eso tampoco se borra la fila de
-- `raw.raw_sources`: es catalogo de fuente, no dato publicado, y de ella cuelgan
-- snapshots y runs.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.source_id = 'sepe_paro_municipios';

DELETE FROM indicadores.fuente_serie
 WHERE source_id = 'sepe_paro_municipios';

-- Politica de dato: antes que el dataset, que tiene FK.
DELETE FROM indicadores.preferencia_dato
 WHERE dataset = 'sepe_paro_municipios'
    OR (indicador, nivel) = ('paro_registrado', 'municipio');

-- Alta en el Gestor de datos activos: edicion primero, dataset despues (FK).
DELETE FROM indicadores.dataset_version WHERE dataset = 'sepe_paro_municipios';
DELETE FROM indicadores.dataset         WHERE codigo  = 'sepe_paro_municipios';

-- La descripcion vuelve exactamente a lo que habia antes de la 049, para que el
-- roundtrip up/down/up deje la tabla como estaba.
UPDATE indicadores.indicador
   SET descripcion = 'Paro registrado (SEPE)'
 WHERE codigo = 'paro_registrado';
