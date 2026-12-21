-- Revierte la evidencia de las activas (079). Las fuentes vuelven a la
-- clasificacion INFERIDA de la 078 (el FMI recupera comercial=true, que es lo
-- que la escalera deduce de su texto) y se borran solo las filas de evidencia
-- que esta migracion inserto (captured_by). Las filas sembradas en raw_sources
-- se quedan: son de catalog-load.
UPDATE raw.raw_sources rs
   SET redistribuible = f.redistribuible,
       derivable      = f.derivable,
       comercial      = f.comercial,
       copyleft       = f.copyleft,
       licencia_clasificacion = CASE WHEN f.redistribuible IS NULL THEN NULL ELSE 'inferida' END,
       licencia_evidencia_id  = NULL
  FROM (SELECT source_id, (raw.inferir_flags_licencia(license)).* FROM raw.raw_sources) f
 WHERE f.source_id = rs.source_id
   AND rs.source_id IN ('ine_datos_abiertos', 'sepe_paro_municipios', 'hacienda_central_informacion', 'wb_wdi_2026_07', 'eurostat_dissemination', 'ggdc_mpd_2023', 'ohm_openhistoricalmap', 'imf_weo_2026_04', 'imf_fm_2026_04', 'imf_gdd_2025_09', 'imf_ara_2026_05', 'imf_fpp_2025_12', 'imf_afrreo_2026_04')
   AND rs.licencia_clasificacion = 'evidencia';

DELETE FROM raw.raw_license_evidence
 WHERE captured_by = 'agente-dev/verificacion-2026-09-14'
   AND source_id IN ('ine_datos_abiertos', 'sepe_paro_municipios', 'hacienda_central_informacion', 'wb_wdi_2026_07', 'eurostat_dissemination', 'ggdc_mpd_2023', 'ohm_openhistoricalmap', 'imf_weo_2026_04', 'imf_fm_2026_04', 'imf_gdd_2025_09', 'imf_ara_2026_05', 'imf_fpp_2025_12', 'imf_afrreo_2026_04');
