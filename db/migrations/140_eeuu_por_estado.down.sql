-- Revierte la 140: observaciones, series, fuentes y el codigo `renta_personal`.

DELETE FROM indicadores.fuente_serie
 WHERE source_id IN ('bls_timeseries', 'bea_regional', 'cdc_nchs_marriage_divorce', 'census_poverty');
DELETE FROM indicadores.dataset_version
 WHERE source_id IN ('bls_timeseries', 'bea_regional', 'cdc_nchs_marriage_divorce', 'census_poverty');
DELETE FROM indicadores.dataset
 WHERE codigo IN ('bls_timeseries', 'bea_regional', 'cdc_nchs_marriage_divorce', 'census_poverty');
DELETE FROM raw.raw_license_evidence
 WHERE source_id IN ('bls_timeseries', 'bea_regional', 'cdc_nchs_marriage_divorce', 'census_poverty');
DELETE FROM indicadores.indicador WHERE codigo = 'renta_personal';
-- raw.raw_sources se queda: sus snapshots y documentos son historia del raw lake.
