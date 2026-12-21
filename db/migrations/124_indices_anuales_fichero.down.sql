-- Revierte la 124. DESTRUCTIVO: borra las observaciones y series de las cuatro fuentes de indices anuales.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.source_id IN ('undp_hdr_2025','undesa_migrant_stock_2024','wipo_gii_2025','ti_cpi_2025');
DELETE FROM indicadores.fuente_serie WHERE source_id IN ('undp_hdr_2025','undesa_migrant_stock_2024','wipo_gii_2025','ti_cpi_2025');
DELETE FROM indicadores.preferencia_dato WHERE dataset IN ('undp_hdr','undesa_migrant_stock','wipo_gii','ti_cpi');
DELETE FROM indicadores.dataset_version WHERE dataset IN ('undp_hdr','undesa_migrant_stock','wipo_gii','ti_cpi');
DELETE FROM indicadores.dataset WHERE codigo IN ('undp_hdr','undesa_migrant_stock','wipo_gii','ti_cpi');
DELETE FROM raw.raw_license_evidence WHERE source_id IN ('undp_hdr_2025','undesa_migrant_stock_2024','wipo_gii_2025','ti_cpi_2025');
DELETE FROM raw.raw_sources WHERE source_id IN ('undp_hdr_2025','undesa_migrant_stock_2024','wipo_gii_2025','ti_cpi_2025');
DELETE FROM indicadores.indicador WHERE codigo IN ('idh','idh_ajustado_desigualdad','indice_desigualdad_genero','indice_desarrollo_genero','idh_presion_planetaria','migrantes_internacionales','indice_innovacion_global','indice_percepcion_corrupcion');
