-- Revierte la 125. DESTRUCTIVO: borra observaciones y series de eia_opendata y
-- ember_electricity, los cuatro indicadores y la dimension fuente_energia.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.source_id IN ('eia_opendata', 'ember_electricity');
DELETE FROM indicadores.fuente_serie WHERE source_id IN ('eia_opendata', 'ember_electricity');
DELETE FROM indicadores.preferencia_dato
 WHERE dataset IN ('eia_opendata', 'ember_electricity');
DELETE FROM indicadores.dataset_version WHERE dataset IN ('eia_opendata', 'ember_electricity');
DELETE FROM indicadores.dataset WHERE codigo IN ('eia_opendata', 'ember_electricity');
DELETE FROM raw.raw_license_evidence WHERE source_id IN ('eia_opendata', 'ember_electricity');
DELETE FROM raw.raw_sources WHERE source_id IN ('eia_opendata', 'ember_electricity');
DELETE FROM indicadores.indicador
 WHERE codigo IN ('consumo_electricidad', 'generacion_electricidad',
                  'capacidad_electrica', 'produccion_crudo');
DELETE FROM indicadores.dimension WHERE clave = 'fuente_energia';
