-- OIT / ILOSTAT: paro trimestral desestacionalizado y salario minimo legal (122).
--
-- POR QUE. Ampliacion de series por pais. ILOSTAT publica, por pais y bajo CC BY 4.0
-- (datos desde el 2023-05-03), el paro trimestral desestacionalizado UNE_DEA1_SEX_AGE_RT_Q
-- (71 areas, hasta 2026Q2, por sexo y edad) y el salario minimo legal EAR_INEE_CUR_NB_A
-- (175 areas desde 1980, en moneda local, USD y PPA). Verificado el 2026-10-07 con
-- https://rplumber.ilo.org/data/indicator/?id=...&format=.csv (200 los dos).
--
-- NO HAY INDICADORES NUEVOS: `tasa_paro_oit` y `salario_minimo` ya existen. Las series nuevas
-- se distinguen por `dimensiones` (catalogs/series_catalog.csv, dueno de ellas):
--   tasa_paro_oit   {frecuencia: trimestral, grupo_edad: 15_mas | 15_24, [sexo]}
--   salario_minimo  {frecuencia: anual, moneda: LCU | USD | int$}
--
-- DATO POR DEFECTO INTACTO. Eurostat sigue siendo el titular de la expresion trimestral a secas
-- ({frecuencia: trimestral}, 15-74 anos: Espana 2026-T2 = 10,2; OIT daria 10,064 para 15+).
-- Por eso las series de la OIT llevan `grupo_edad` y no compiten por esa celda, y se declara
-- la preferencia de Eurostat de forma explicita. Las expresiones de la OIT las sirve solo la
-- OIT. El salario minimo mensual en euros (expresion `{}`) tampoco cambia: las del ILO llevan
-- `frecuencia=anual`, eje que la app trata como AUSENTE por defecto.
--
-- LICENCIA. CC BY 4.0, los cuatro flags permisivos: los pone `catalog-load` desde
-- `catalogs/phase1_spain_sources.csv`, que es la fuente de verdad.

INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES
    ('ilo_ilostat', 'OIT: ILOSTAT, paro trimestral y salario mínimo',
     'mercado de trabajo',
     'tasa de paro trimestral desestacionalizada (UNE_DEA1_SEX_AGE_RT_Q) y salario mínimo legal (EAR_INEE_CUR_NB_A)',
     'pais', 'Organización Internacional del Trabajo (ILO)',
     'https://ilostat.ilo.org/data/bulk/', 'api',
     'CC BY 4.0 (datos desde el 3 de mayo de 2023) con atribución a la OIT',
     true, 'trimestral / anual', 'CSV (rplumber.ilo.org bulk)', 2,
     'Sembrada por la migración 122. La fuente de verdad es catalogs/phase1_spain_sources.csv.')
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'ilo_ilostat', 'https://www.ilo.org/rights-and-permissions',
       'CC BY 4.0',
       'As of 3 May 2023, databases and datasets together with the accompanying referential metadata are covered by the Creative Commons CC BY 4.0 licence. This licence does not apply to microdata submitted by or obtained from constituents and partner institutions that is restricted solely to the ILO''s use.',
       'Source: ILO, ILOSTAT (UNE_DEA1_SEX_AGE_RT_Q, EAR_INEE_CUR_NB_A), https://ilostat.ilo.org/data/',
       'agente-dev/migracion-122', '{}'::jsonb
WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'ilo_ilostat');

-- Prioridad 3 (Eurostat = 2): a igualdad de preferencia, Eurostat gana.
INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad) VALUES
    ('ilo_ilostat', 'ILOSTAT: paro trimestral y salario mínimo', 'Organización Internacional del Trabajo',
     'Paro trimestral desestacionalizado por sexo y edad (71 áreas) y salario mínimo legal anual en moneda local, USD y PPA (175 áreas).', 3)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado) VALUES
    ('ilo_ilostat', 'ilo_ilostat', 'continuo', NULL, 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, dimensiones, nota)
SELECT 'tasa_paro_oit', 'pais', 1::smallint, 'eurostat_dissemination',
       '{"frecuencia": "trimestral"}'::jsonb,
       'El paro trimestral por defecto es el de Eurostat (15-74 años). La OIT (15+ y jóvenes) lleva grupo_edad y se sirve sola en sus expresiones.'
WHERE NOT EXISTS (
    SELECT 1 FROM indicadores.preferencia_dato
     WHERE indicador = 'tasa_paro_oit' AND nivel = 'pais'
       AND dimensiones = '{"frecuencia": "trimestral"}'::jsonb AND prioridad = 1);

DO $$
DECLARE n int;
BEGIN
    PERFORM 1 FROM raw.raw_sources WHERE source_id = 'ilo_ilostat';
    ASSERT FOUND, 'Migración 122: falta raw_sources.ilo_ilostat';
    PERFORM 1 FROM indicadores.dataset_version WHERE dataset = 'ilo_ilostat';
    ASSERT FOUND, 'Migración 122: falta dataset_version de ilo_ilostat';
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'tasa_paro_oit' AND nivel = 'pais' AND dataset = 'eurostat_dissemination';
    ASSERT n = 1, 'Migración 122: falta la preferencia de Eurostat para el paro trimestral';
END $$;
