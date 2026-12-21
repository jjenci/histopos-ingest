-- Revierte la 121. DESTRUCTIVO: borra las observaciones y series de tipo_cambio_eur.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.indicador = 'tipo_cambio_eur';
DELETE FROM indicadores.fuente_serie WHERE indicador = 'tipo_cambio_eur';
DELETE FROM indicadores.preferencia_dato WHERE indicador = 'tipo_cambio_eur';
DELETE FROM indicadores.dataset_version WHERE dataset = 'ecb_data_portal';
DELETE FROM indicadores.dataset WHERE codigo = 'ecb_data_portal';
DELETE FROM raw.raw_license_evidence WHERE source_id = 'ecb_data_portal';
DELETE FROM raw.raw_sources WHERE source_id = 'ecb_data_portal';
DELETE FROM indicadores.indicador WHERE codigo = 'tipo_cambio_eur';
