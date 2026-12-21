-- Índices anuales en fichero: PNUD (IDH y compuestos), ONU DESA (migrantes), WIPO GII y Transparencia Internacional (124).
--
-- POR QUE. Ampliacion de series por pais. Cuatro ficheros descargables, una fuente por EDICION:
--   undp_hdr_2025              PNUD HDR 2025, CSV ancho 1990-2023, CC BY 3.0 IGO
--   undesa_migrant_stock_2024  ONU DESA International Migrant Stock 2024, XLSX (clave M49), CC BY 3.0 IGO
--   wipo_gii_2025              WIPO GII 2025, model_2025.csv; SOLO las filas calculadas por la WIPO (CODE=Index)
--   ti_cpi_2025                Transparencia Internacional CPI 2025, XLSX Strict, CC BY-ND 4.0
-- Verificados el 2026-10-07 (los cuatro, 200).
--
-- FUERA DE ALCANCE por licencia: `co2_prod` del PNUD (Global Carbon Project) y las filas de indicador del GII
-- (datos de terceros). Se descartan antes de guardar el blob (sources/undp.py, sources/wipo.py).
--
-- LICENCIA. Los flags los pone `catalog-load` desde `catalogs/phase1_spain_sources.csv`, que es la fuente de
-- verdad. TI es CC BY-ND 4.0 -> derivable=false (decision D2): se publica TAL CUAL y la app impide agregar
-- o derivar con ella (`puedeDerivar`).
--
-- NO AGREGABLES EN LA APP. Las reglas de `INDICADOR_AGG` de los codigos nuevos viven en el repo de la app
-- (la web) y NO se tocan aqui. Propuesta: `idh`, `idh_ajustado_desigualdad`,
-- `indice_desigualdad_genero`, `indice_desarrollo_genero`, `idh_presion_planetaria`,
-- `indice_innovacion_global` e `indice_percepcion_corrupcion` -> no_agregable (indices, no se suman ni se
-- promedian sin ponderar; el IDH se pondera por poblacion como mucho); `migrantes_internacionales` (stock
-- de personas) -> suma.
--
-- `idh` lleva variantes por `sexo` (mujeres, hombres) como las del paro de la OIT; el total (dimensiones
-- vacias) es la expresion por defecto. `migrantes_internacionales` igual.

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('idh', 'Índice de Desarrollo Humano (IDH)', 'índice (0-1)',
     'IDH del PNUD: media geométrica de salud (esperanza de vida), educación (escolarización) y renta (RNB per cápita). Con sexo=mujeres/hombres, el IDH calculado solo con los datos de cada sexo.'),
    ('idh_ajustado_desigualdad', 'IDH ajustado por desigualdad (IDH-D)', 'índice (0-1)',
     'IDH del PNUD descontado por la desigualdad en salud, educación y renta dentro del país.'),
    ('indice_desigualdad_genero', 'Índice de Desigualdad de Género (PNUD)', 'índice (0-1)',
     '0 = igualdad, 1 = máxima desigualdad entre mujeres y hombres en salud reproductiva, empoderamiento y mercado laboral. Distinto del Global Innovation Index de la WIPO (que también se abrevia GII).'),
    ('indice_desarrollo_genero', 'Índice de Desarrollo de Género (GDI, PNUD)', 'índice (0-1)',
     'Cociente entre el IDH de mujeres y el de hombres; 1 = paridad.'),
    ('idh_presion_planetaria', 'IDH ajustado por presiones planetarias (PHDI)', 'índice (0-1)',
     'IDH del PNUD descontado por emisiones de CO2 y huella material per cápita.'),
    ('migrantes_internacionales', 'Migrantes internacionales (stock)', 'personas',
     'Stock de migrantes internacionales a mitad de año, por país de destino (ONU DESA, International Migrant Stock 2024). Personas nacidas fuera del país en el que residen. Años 1990-2020 cada cinco y 2024. Es un stock: se suma entre países de destino, pero no es comparable entre países sin dividir por su población.'),
    ('indice_innovacion_global', 'Índice Mundial de Innovación (GII, WIPO)', 'puntos (0-100)',
     'Puntuación global del Global Innovation Index calculada por la WIPO (media de los sub-índices de insumos y resultados).'),
    ('indice_percepcion_corrupcion', 'Índice de Percepción de la Corrupción (CPI)', 'puntos (0-100)',
     'Puntuación 0-100 (0 = muy corrupto, 100 = muy limpio) de Transparencia Internacional. Fuente CC BY-ND: se muestra tal cual y NO se agrega ni se deriva (derivable=false).')
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES
    ('undp_hdr_2025', 'PNUD: Informe sobre Desarrollo Humano 2025, índices compuestos',
     'desarrollo humano países', 'IDH, IDH por sexo, IDH-D, desigualdad de género, desarrollo de género e IDH planetario 1990-2023',
     'pais', 'United Nations Development Programme',
     'https://hdr.undp.org/data-center/documentation-and-downloads', 'download',
     'CC BY 3.0 IGO (todos los materiales de hdr.undp.org), uso comercial permitido con atribución al PNUD',
     true, 'anual', 'CSV ancho', 2,
     'Sembrada por la migración 124. La fuente de verdad es catalogs/phase1_spain_sources.csv.'),
    ('undesa_migrant_stock_2024', 'ONU DESA: International Migrant Stock 2024 (por destino)',
     'migración países', 'stock de migrantes internacionales por sexo y país de destino, 1990-2024',
     'pais', 'United Nations DESA Population Division',
     'https://www.un.org/development/desa/pd/content/international-migrant-stock', 'download',
     'CC BY 3.0 IGO (declarada en el propio XLSX)',
     true, 'irregular (ediciones 2020 y 2024)', 'XLSX', 2,
     'Sembrada por la migración 124. La fuente de verdad es catalogs/phase1_spain_sources.csv.'),
    ('wipo_gii_2025', 'WIPO: Global Innovation Index 2025',
     'innovación mundial y países', 'puntuación global del Índice Mundial de Innovación 2025 (solo filas calculadas por la WIPO)',
     'pais', 'World Intellectual Property Organization',
     'https://www.wipo.int/web-publications/global-innovation-index-2025/en/index.html', 'download',
     'CC BY 4.0 con atribución a la WIPO',
     true, 'anual', 'CSV', 2,
     'Sembrada por la migración 124. La fuente de verdad es catalogs/phase1_spain_sources.csv.'),
    ('ti_cpi_2025', 'Transparencia Internacional: Corruption Perceptions Index 2025',
     'gobernanza mundial y países', 'índice de percepción de la corrupción (0-100), 2012-2025',
     'pais', 'Transparency International',
     'https://www.transparency.org/en/cpi/2025', 'download',
     'CC BY-ND 4.0 (salvo que se indique otra cosa, y no se indica); atribución a Transparency International',
     true, 'anual', 'XLSX', 2,
     'Sembrada por la migración 124. La fuente de verdad es catalogs/phase1_spain_sources.csv.')
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'undp_hdr_2025', 'https://hdr.undp.org/copyright-and-terms-of-use',
       'CC BY 3.0 IGO',
       'Unless otherwise noted, all materials on hdr.undp.org are licensed under the Creative Commons Attribution 3.0 IGO licence (CC BY 3.0 IGO).',
       'Source: UNDP, Human Development Report 2025, https://hdr.undp.org/data-center',
       'agente-dev/migracion-124', '{}'::jsonb
WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'undp_hdr_2025');

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'undesa_migrant_stock_2024', 'https://www.un.org/development/desa/pd/content/international-migrant-stock',
       'CC BY 3.0 IGO',
       'Copyright © 2024 by United Nations, made available under a Creative Commons license CC BY 3.0 IGO: http://creativecommons.org/licenses/by/3.0/igo/',
       'Source: United Nations, DESA, Population Division (2024). International Migrant Stock 2024.',
       'agente-dev/migracion-124', '{}'::jsonb
WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'undesa_migrant_stock_2024');

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'wipo_gii_2025', 'https://www.wipo.int/web-publications/global-innovation-index-2025/en/copyright.html',
       'CC BY 4.0',
       'This work is licensed under Creative Commons Attribution 4.0 International. The user is allowed to reproduce, distribute, adapt, translate and publicly perform this publication, including for commercial purposes, without explicit permission, provided that the content is accompanied by an acknowledgement that WIPO is the source and that it is clearly indicated if changes were made to the original content.',
       'Source: WIPO, Global Innovation Index 2025, https://www.wipo.int/web-publications/global-innovation-index-2025/',
       'agente-dev/migracion-124', '{}'::jsonb
WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'wipo_gii_2025');

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'ti_cpi_2025', 'https://www.transparency.org/en/terms-conditions',
       'CC BY-ND 4.0',
       'Terms of use of transparency.org and footer of the CPI 2025 page: unless otherwise indicated, content is licensed under Creative Commons Attribution-NoDerivatives 4.0 International (CC BY-ND 4.0). No change is indicated for the CPI 2025 dataset.',
       'Source: Transparency International, Corruption Perceptions Index 2025, https://www.transparency.org/en/cpi/2025',
       'agente-dev/migracion-124', '{}'::jsonb
WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'ti_cpi_2025');

INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad) VALUES
    ('undp_hdr', 'Human Development Report 2025: índices compuestos', 'United Nations Development Programme',
     'Series 1990-2023 de los índices compuestos del Informe sobre Desarrollo Humano 2025 del PNUD (~190 países).', 2),
    ('undesa_migrant_stock', 'International Migrant Stock 2024', 'United Nations DESA Population Division',
     'Stock de migrantes internacionales por sexo y país de destino (1990-2020 cada cinco años y 2024), de la División de Población de la ONU.', 2),
    ('wipo_gii', 'Global Innovation Index 2025', 'World Intellectual Property Organization',
     'Puntuación global del GII 2025 (~139 economías), calculada por la WIPO. Los indicadores de terceros del fichero no se ingieren.', 2),
    ('ti_cpi', 'Corruption Perceptions Index 2025', 'Transparency International',
     'Puntuación 0-100 del CPI 2012-2025 (182 países). Fuente CC BY-ND: se publica sin modificar y no es derivable.', 2)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado) VALUES
    ('undp_hdr', 'undp_hdr_2025', '2025', DATE '2025-05-06', 'vigente'),
    ('undesa_migrant_stock', 'undesa_migrant_stock_2024', '2024', NULL::date, 'vigente'),
    ('wipo_gii', 'wipo_gii_2025', '2025', DATE '2025-09-16', 'vigente'),
    ('ti_cpi', 'ti_cpi_2025', '2025', DATE '2026-02-10', 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota) VALUES
    ('idh', 'pais', 1::smallint, 'undp_hdr', 'Único proveedor: PNUD.'),
    ('idh_ajustado_desigualdad', 'pais', 1::smallint, 'undp_hdr', 'Único proveedor: PNUD.'),
    ('indice_desigualdad_genero', 'pais', 1::smallint, 'undp_hdr', 'Único proveedor: PNUD.'),
    ('indice_desarrollo_genero', 'pais', 1::smallint, 'undp_hdr', 'Único proveedor: PNUD.'),
    ('idh_presion_planetaria', 'pais', 1::smallint, 'undp_hdr', 'Único proveedor: PNUD.'),
    ('migrantes_internacionales', 'pais', 1::smallint, 'undesa_migrant_stock', 'Único proveedor: ONU DESA.'),
    ('indice_innovacion_global', 'pais', 1::smallint, 'wipo_gii', 'Único proveedor: WIPO.'),
    ('indice_percepcion_corrupcion', 'pais', 1::smallint, 'ti_cpi', 'Único proveedor: Transparencia Internacional.')
ON CONFLICT DO NOTHING;

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.indicador
     WHERE codigo IN ('idh','idh_ajustado_desigualdad','indice_desigualdad_genero','indice_desarrollo_genero',
                      'idh_presion_planetaria','migrantes_internacionales','indice_innovacion_global',
                      'indice_percepcion_corrupcion');
    ASSERT n = 8, 'Migración 124: faltan indicadores (hay ' || n || ' de 8)';
    SELECT count(*) INTO n FROM raw.raw_sources
     WHERE source_id IN ('undp_hdr_2025','undesa_migrant_stock_2024','wipo_gii_2025','ti_cpi_2025');
    ASSERT n = 4, 'Migración 124: faltan fuentes en raw_sources';
    SELECT count(*) INTO n FROM indicadores.dataset_version
     WHERE source_id IN ('undp_hdr_2025','undesa_migrant_stock_2024','wipo_gii_2025','ti_cpi_2025');
    ASSERT n = 4, 'Migración 124: faltan dataset_version';
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE dataset IN ('undp_hdr','undesa_migrant_stock','wipo_gii','ti_cpi');
    ASSERT n = 8, 'Migración 124: faltan preferencias de dato (hay ' || n || ' de 8)';
END $$;
