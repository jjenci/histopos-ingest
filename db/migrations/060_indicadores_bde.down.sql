-- Revierte el alta del Banco de España (crédito a AAPP y OSR).
--
-- DESTRUCTIVO con los datos publicados, igual que el `down` de la 049: se
-- borran las series de la fuente y sus observaciones. El indicador
-- `credito_aapp_osr_bde` SÍ se borra aquí, al revés que `paro_registrado` en la
-- 049 — esta migración lo creó, así que el roundtrip up/down lo deshace entero.
--
-- El raw lake (raw_sources + raw_license_evidence + raw_documents +
-- raw_snapshots + blobs) NO se toca: no es dato publicado, es evidencia y
-- catálogo de fuente, y de ella cuelgan snapshots y runs. Volver a aplicar la
-- 060 y reingerir reconstruye el estado sin volver a descargar ni a verificar
-- la licencia.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.source_id = 'bde_estadisticas';

DELETE FROM indicadores.fuente_serie
 WHERE source_id = 'bde_estadisticas';

-- Politica de dato: antes que el dataset, que tiene FK.
DELETE FROM indicadores.preferencia_dato
 WHERE dataset = 'bde_estadisticas'
    OR indicador = 'credito_aapp_osr_bde';

-- Alta en el Gestor de datos activos: edicion primero, dataset despues (FK).
DELETE FROM indicadores.dataset_version WHERE dataset = 'bde_estadisticas';
DELETE FROM indicadores.dataset         WHERE codigo  = 'bde_estadisticas';

DELETE FROM indicadores.indicador WHERE codigo = 'credito_aapp_osr_bde';
