-- Revierte la 120. DESTRUCTIVO: borra las observaciones y series de tipo_interes_oficial.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.indicador = 'tipo_interes_oficial';
DELETE FROM indicadores.fuente_serie WHERE indicador = 'tipo_interes_oficial';
DELETE FROM indicadores.preferencia_dato WHERE indicador = 'tipo_interes_oficial';
DELETE FROM indicadores.dataset_version WHERE dataset = 'bis_data_portal';
DELETE FROM indicadores.dataset WHERE codigo = 'bis_data_portal';
DELETE FROM raw.raw_license_evidence WHERE source_id = 'bis_data_portal';
DELETE FROM raw.raw_sources WHERE source_id = 'bis_data_portal';
DELETE FROM indicadores.indicador WHERE codigo = 'tipo_interes_oficial';
