-- EE. UU. por estado: BLS, BEA, CDC y Census a nivel `adm1` (140).
--
-- POR QUE. Ampliacion de series por pais. Sobre la plataforma `adm1` de la 136
-- (codigo = ISO 3166-2, `US-CA`) entran cuatro fuentes federales, medidas el 2026-10-18:
--   · BLS LAUS: tasa de paro mensual desestacionalizada, 50 estados + DC + Puerto Rico, 1976 →
--     hoy, por la API v2 (https://api.bls.gov/publicAPI/v2/timeseries/data/). El fichero plano
--     del plan (download.bls.gov/pub/time.series/la/la.data.3.AllStatesS) da 403 a este
--     servidor con cualquier User-Agent.
--   · BEA (apps.bea.gov/regional/zip/SAGDP.zip y SAINC.zip): PIB nominal y real 1997-2025;
--     renta personal (total y per capita) y poblacion 1929-2025.
--   · CDC NCHS: tasas de nupcialidad y divorcio por 1.000 hab., 1990, 1995 y 1999-2023.
--   · Census (hstpov19): tasa de pobreza oficial 1980-2025, umbral nacional.
--
-- Codigos: reutiliza `tasa_paro_mensual`, `pib` (las expresiones del WDI por pais: dolares
-- corrientes y constantes), `poblacion`, `tasa_nupcialidad`, `tasa_divorcios` y `tasa_pobreza`
-- (`umbral_pobreza=nacional`). Crea `renta_personal` (personal income del BEA; no es `renta`,
-- la renta neta media por persona del Atlas del INE, ni `renta_disponible_hogares`): total y
-- per capita, este por defecto.
--
-- Ninguna celda (indicador, nivel, expresion) tiene dos fuentes: todo es nivel `adm1` y nadie
-- mas publica ahi, asi que no hace falta `preferencia_dato`.
--
-- LICENCIA. BLS y CDC declaran dominio publico; el BEA y el Census no tienen declaracion expresa
-- y se aplica 17 U.S.C. §105 (obra federal): clasificacion `inferida`. Los flags los pone
-- `catalog-load` desde `catalogs/phase1_spain_sources.csv`.

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion, expresion_defecto) VALUES
    ('renta_personal', 'Renta personal', 'US$',
     'Personal income del BEA: rentas del trabajo, del capital y transferencias que reciben los residentes, antes de impuestos. Total (normalizacion=total, se SUMA) y per capita (por defecto, se pondera por poblacion).',
     '{"normalizacion": "per_capita"}'::jsonb)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES
    ('bls_timeseries', 'BLS: Local Area Unemployment Statistics (LAUS)', 'empleo estados de EE. UU.',
     'tasa de paro mensual desestacionalizada por estado, 1976 en adelante', 'adm1',
     'U.S. Bureau of Labor Statistics', 'https://www.bls.gov/lau/', 'api',
     'Dominio público (obra del Gobierno de EE. UU.); el BLS pide citarlo como fuente',
     true, 'mensual', 'JSON (API v2)', 2,
     'Sembrada por la migración 140. La fuente de verdad es catalogs/phase1_spain_sources.csv.'),
    ('bea_regional', 'BEA: Regional Economic Accounts (SAGDP y SAINC)', 'economia estados de EE. UU.',
     'PIB nominal y real, renta personal y poblacion por estado, anual', 'adm1',
     'U.S. Bureau of Economic Analysis', 'https://apps.bea.gov/regional/downloadzip.htm', 'download',
     'Obra del Gobierno federal (17 U.S.C. §105): dominio público; se cita al BEA',
     true, 'anual', 'CSV latin-1 en ZIP', 2,
     'Sembrada por la migración 140. La fuente de verdad es catalogs/phase1_spain_sources.csv.'),
    ('cdc_nchs_marriage_divorce', 'CDC NCHS: Marriage and Divorce Rates by State', 'demografia estados de EE. UU.',
     'tasas de nupcialidad y divorcio por estado, 1990-2023', 'adm1',
     'CDC National Center for Health Statistics', 'https://www.cdc.gov/nchs/nvss/marriage-divorce.htm', 'download',
     'Dominio público (NCHS: may be reproduced without permission); se cita a CDC/NCHS',
     true, 'anual', 'XLSX', 2,
     'Sembrada por la migración 140. La fuente de verdad es catalogs/phase1_spain_sources.csv.'),
    ('census_poverty', 'Census Bureau: Historical Poverty Tables (hstpov19)', 'pobreza estados de EE. UU.',
     'tasa de pobreza oficial por estado, 1980-2025', 'adm1',
     'U.S. Census Bureau', 'https://www.census.gov/data/tables/time-series/demo/income-poverty/historical-poverty-people.html', 'download',
     'Obra del Gobierno federal (17 U.S.C. §105): dominio público; se cita al Census Bureau',
     true, 'anual', 'XLSX', 2,
     'Sembrada por la migración 140. La fuente de verdad es catalogs/phase1_spain_sources.csv.')
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT v.source_id, v.url, v.nombre, v.texto, v.atribucion, 'agente-dev/migracion-140', '{}'::jsonb
  FROM (VALUES
    ('bls_timeseries', 'https://www.bls.gov/opub/copyright-information.htm', 'Public domain (US Government work)',
     'Material on the BLS website is in the public domain and, with appropriate credit, may be reproduced without permission.',
     'Source: U.S. Bureau of Labor Statistics, Local Area Unemployment Statistics'),
    ('bea_regional', 'https://www.bea.gov/help/guidelines-for-citing-bea', 'Public domain (17 U.S.C. §105, inferred)',
     'No explicit license found on bea.gov; works of the U.S. Government are not subject to copyright (17 U.S.C. §105). BEA asks to be cited.',
     'Source: U.S. Bureau of Economic Analysis, Regional Economic Accounts'),
    ('cdc_nchs_marriage_divorce', 'https://www.cdc.gov/other/agencymaterials.html', 'Public domain (US Government work)',
     'Most of the information on the CDC website is in the public domain and may be reproduced, published or otherwise used without permission; please cite CDC/NCHS as the source.',
     'Source: CDC/NCHS, National Vital Statistics System'),
    ('census_poverty', 'https://www.census.gov/about/policies/citation.html', 'Public domain (17 U.S.C. §105, inferred)',
     'No explicit license found on census.gov; works of the U.S. Government are not subject to copyright (17 U.S.C. §105). The Census Bureau asks to be cited.',
     'Source: U.S. Census Bureau, Current Population Survey, Annual Social and Economic Supplements')
  ) AS v(source_id, url, nombre, texto, atribucion)
 WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence e WHERE e.source_id = v.source_id);

INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad) VALUES
    ('bls_timeseries', 'BLS: Local Area Unemployment Statistics', 'U.S. Bureau of Labor Statistics',
     'Tasa de paro mensual desestacionalizada por estado de EE. UU.', 2),
    ('bea_regional', 'BEA: Regional Economic Accounts', 'U.S. Bureau of Economic Analysis',
     'PIB, renta personal y población por estado de EE. UU., anual.', 2),
    ('cdc_nchs_marriage_divorce', 'CDC NCHS: Marriage and Divorce Rates by State', 'CDC National Center for Health Statistics',
     'Tasas de nupcialidad y de divorcio por estado de EE. UU.', 2),
    ('census_poverty', 'Census Bureau: Historical Poverty Tables', 'U.S. Census Bureau',
     'Tasa de pobreza oficial por estado de EE. UU. (CPS ASEC).', 2)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado)
SELECT v.s, v.s, 'continuo', NULL, 'vigente'
  FROM (VALUES ('bls_timeseries'), ('bea_regional'), ('cdc_nchs_marriage_divorce'), ('census_poverty')) AS v(s)
ON CONFLICT (dataset, vintage) DO NOTHING;

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM raw.raw_sources
     WHERE source_id IN ('bls_timeseries', 'bea_regional', 'cdc_nchs_marriage_divorce', 'census_poverty');
    ASSERT n = 4, 'Migración 140: faltan fuentes en raw_sources: ' || n;
    SELECT count(*) INTO n FROM indicadores.dataset_version
     WHERE source_id IN ('bls_timeseries', 'bea_regional', 'cdc_nchs_marriage_divorce', 'census_poverty');
    ASSERT n = 4, 'Migración 140: faltan versiones de dataset: ' || n;
    SELECT count(*) INTO n FROM indicadores.indicador
     WHERE codigo = 'renta_personal' AND expresion_defecto = '{"normalizacion": "per_capita"}'::jsonb;
    ASSERT n = 1, 'Migración 140: falta renta_personal con su expresión por defecto';
    SELECT count(*) INTO n FROM indicadores.nivel_esquema WHERE nivel = 'adm1' AND esquema_alterno = 'iso_3166_2';
    ASSERT n = 1, 'Migración 140: necesita la 136 (adm1 con ISO 3166-2)';
END $$;
