-- Revierte la 122. DESTRUCTIVO: borra las observaciones y series de ilo_ilostat.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.source_id = 'ilo_ilostat';
DELETE FROM indicadores.fuente_serie WHERE source_id = 'ilo_ilostat';
DELETE FROM indicadores.preferencia_dato
 WHERE indicador = 'tasa_paro_oit' AND nivel = 'pais'
   AND dataset = 'eurostat_dissemination' AND dimensiones = '{"frecuencia": "trimestral"}'::jsonb;
DELETE FROM indicadores.preferencia_dato WHERE dataset = 'ilo_ilostat';
DELETE FROM indicadores.dataset_version WHERE dataset = 'ilo_ilostat';
DELETE FROM indicadores.dataset WHERE codigo = 'ilo_ilostat';
DELETE FROM raw.raw_license_evidence WHERE source_id = 'ilo_ilostat';
DELETE FROM raw.raw_sources WHERE source_id = 'ilo_ilostat';
