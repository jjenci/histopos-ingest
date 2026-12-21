-- EDGAR 2025 (JRC): emisiones de metano por pais, `emisiones_ch4` (127).
--
-- POR QUE. Ampliacion de series por pais. EDGAR_CH4_1970_2024.zip (hoja
-- `TOTALS BY COUNTRY`, 1970-2024, kt = Gg) verificado el 2026-10-07 (200, 5,3 MB, 223 codigos).
--
-- SOLO METANO. Ni CO2 ni totales de GEI: llevan CO2 fosil de la IEA (CC BY-NC-ND).
-- Se descartan en el parser AIR, SEA, EU27, GLOBAL TOTAL, SCG y ANT; los codigos que EDGAR
-- agrega (ESP+Andorra, FRA+Monaco, ITA+San Marino/Santa Sede, CHE+Liechtenstein,
-- ISR+Palestina, SDN+Sudan del Sur) lo dicen en el nombre de la serie.
--
-- LICENCIA. CC BY 4.0 (material de la UE), con cita obligatoria del informe JRC. Los flags
-- los pone `catalog-load` desde `catalogs/phase1_spain_sources.csv`.
--
-- NO AGREGABLE... al reves: en la app `INDICADOR_AGG` (la web) debe declarar
-- `emisiones_ch4` como `suma` (kt de un gas, aditivo entre paises). NO se toca aqui.

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('emisiones_ch4', 'Emisiones de metano (CH4)', 'kt',
     'Emisiones antropogénicas anuales de metano por país (EDGAR 2025, JRC), en kilotoneladas de CH4. Algunos países agregan territorios vecinos (España con Andorra, Francia con Mónaco, Italia con San Marino y Santa Sede, Suiza con Liechtenstein, Israel con Palestina, Sudán con Sudán del Sur): lo indica el nombre de la serie. Aditivo entre países (suma).')
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES
    ('edgar_2025', 'EDGAR 2025: emisiones de metano por país (JRC)',
     'emisiones de gases de efecto invernadero',
     'emisiones anuales de CH4 por país, 1970-2024 (hoja TOTALS BY COUNTRY, kt)',
     'pais', 'Joint Research Centre, Comisión Europea',
     'https://edgar.jrc.ec.europa.eu/dataset_ghg2025', 'descarga',
     'CC BY 4.0 (material de la UE) con cita del informe JRC; el CO2 de EDGAR (datos IEA) es CC BY-NC-ND y no se ingiere',
     true, 'anual (una edición por año)', 'ZIP con XLSX', 2,
     'Sembrada por la migración 127. La fuente de verdad es catalogs/phase1_spain_sources.csv.')
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'edgar_2025', 'https://edgar.jrc.ec.europa.eu/dataset_ghg2025',
       'CC BY 4.0',
       'Unless otherwise noted, material owned by the European Union is licensed under CC BY 4.0. Exception: IEA-EDGAR CO2 data, based on IEA data, are licensed under CC BY-NC-ND 4.0.',
       'Crippa, M., Guizzardi, D., Pagani, F., Banja, M., Muntean, M., et al. GHG emissions of all world countries - 2025 Report. Publications Office of the European Union, Luxembourg, 2025, doi:10.2760/9816914, JRC143227. Data: EDGAR (Emissions Database for Global Atmospheric Research) 2025, European Commission, JRC.',
       'agente-dev/migracion-127', '{}'::jsonb
WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'edgar_2025');

INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad) VALUES
    ('edgar_2025', 'EDGAR 2025: emisiones de metano', 'Joint Research Centre, Comisión Europea',
     'Emisiones anuales de CH4 por país, 1970-2024 (edición EDGAR 2025).', 2)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado) VALUES
    ('edgar_2025', 'edgar_2025', '2025', NULL, 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT 'emisiones_ch4', 'pais', 1::smallint, 'edgar_2025',
       'Único proveedor: EDGAR 2025 (JRC), kt de CH4.'
WHERE NOT EXISTS (SELECT 1 FROM indicadores.preferencia_dato
                   WHERE indicador = 'emisiones_ch4' AND nivel = 'pais' AND dataset = 'edgar_2025');

DO $$
BEGIN
    PERFORM 1 FROM indicadores.indicador WHERE codigo = 'emisiones_ch4';
    ASSERT FOUND, 'Migración 127: falta el indicador emisiones_ch4';
    PERFORM 1 FROM raw.raw_sources WHERE source_id = 'edgar_2025';
    ASSERT FOUND, 'Migración 127: falta raw_sources.edgar_2025';
    PERFORM 1 FROM indicadores.dataset_version WHERE dataset = 'edgar_2025';
    ASSERT FOUND, 'Migración 127: falta dataset_version de edgar_2025';
END $$;
