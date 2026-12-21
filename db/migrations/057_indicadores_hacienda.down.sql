-- Revierte el alta de los presupuestos municipales de Hacienda (CONPREL).
--
-- DESTRUCTIVO con los datos publicados, igual que el `down` de la 049: se
-- borran las series de la fuente y sus observaciones. El indicador
-- `presupuesto` NO se borra -lo creo la taxonomia inicial y esta migracion no
-- lo invento- pero sus series SI: dejarlas vivas mientras se borra el
-- `dataset_version` las dejaria apuntando a una edicion inexistente.
--
-- El raw lake (raw_sources + raw_documents + raw_snapshots + blobs) NO se
-- toca: volver a aplicar la 057 y reingerir reconstruye el estado sin volver
-- a descargar los ficheros de CONPREL.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.source_id = 'hacienda_central_informacion';

DELETE FROM indicadores.fuente_serie
 WHERE source_id = 'hacienda_central_informacion';

-- Politica de dato: antes que el dataset, que tiene FK.
DELETE FROM indicadores.preferencia_dato
 WHERE dataset = 'hacienda_central_informacion'
    OR (indicador, nivel) = ('presupuesto', 'municipio');

-- Alta en el Gestor de datos activos: edicion primero, dataset despues (FK).
DELETE FROM indicadores.dataset_version WHERE dataset = 'hacienda_central_informacion';
DELETE FROM indicadores.dataset         WHERE codigo  = 'hacienda_central_informacion';

-- La descripcion vuelve exactamente a lo que habia antes de la 057, para que
-- el roundtrip up/down/up deje la tabla como estaba.
UPDATE indicadores.indicador
   SET descripcion = 'Presupuestos y ejecución del sector público'
 WHERE codigo = 'presupuesto';
