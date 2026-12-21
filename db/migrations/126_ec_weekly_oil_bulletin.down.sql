-- Revierte la 126. DESTRUCTIVO: borra observaciones y series de los dos indicadores de carburantes.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.indicador IN ('precio_carburante', 'precio_carburante_sin_impuestos');
DELETE FROM indicadores.fuente_serie
 WHERE indicador IN ('precio_carburante', 'precio_carburante_sin_impuestos');
DELETE FROM indicadores.preferencia_dato
 WHERE indicador IN ('precio_carburante', 'precio_carburante_sin_impuestos');
DELETE FROM indicadores.dataset_version WHERE dataset = 'ec_weekly_oil_bulletin';
DELETE FROM indicadores.dataset WHERE codigo = 'ec_weekly_oil_bulletin';
DELETE FROM raw.raw_license_evidence WHERE source_id = 'ec_weekly_oil_bulletin';
DELETE FROM raw.raw_sources WHERE source_id = 'ec_weekly_oil_bulletin';
DELETE FROM indicadores.indicador
 WHERE codigo IN ('precio_carburante', 'precio_carburante_sin_impuestos');
DELETE FROM indicadores.dimension_valor WHERE dimension = 'carburante';
DELETE FROM indicadores.dimension WHERE clave = 'carburante';
DELETE FROM indicadores.dimension_valor WHERE dimension = 'frecuencia' AND valor = 'semanal';
