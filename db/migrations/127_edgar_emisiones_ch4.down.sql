-- Revierte la 127. DESTRUCTIVO: borra las observaciones y series de edgar_2025.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id AND fs.source_id = 'edgar_2025';
DELETE FROM indicadores.fuente_serie WHERE source_id = 'edgar_2025';
DELETE FROM indicadores.preferencia_dato WHERE indicador = 'emisiones_ch4' OR dataset = 'edgar_2025';
DELETE FROM indicadores.dataset_version WHERE dataset = 'edgar_2025';
DELETE FROM indicadores.dataset WHERE codigo = 'edgar_2025';
DELETE FROM indicadores.indicador WHERE codigo = 'emisiones_ch4';
DELETE FROM raw.raw_license_evidence WHERE source_id = 'edgar_2025';
DELETE FROM raw.raw_sources WHERE source_id = 'edgar_2025';
