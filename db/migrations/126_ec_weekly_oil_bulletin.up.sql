-- Comisión Europea: Weekly Oil Bulletin, precios semanales de carburantes desde 2005 (126).
--
-- POR QUE. Ampliacion de series por pais. El Weekly Oil Bulletin publica cada lunes
-- el precio medio al consumidor de gasolina 95, gasóleo de automoción y gasóleo de calefacción,
-- con y sin impuestos, de los 27 países UE + Reino Unido. Un único xlsx histórico (4,5 MB, 1.087
-- semanas desde 2005-01-03) verificado el 2026-10-07 en
-- https://energy.ec.europa.eu/data-and-analysis/weekly-oil-bulletin_en
--
-- NUMERACION. Las 124 y 125 se escribieron en paralelo a esta: primer número libre, 126.
--
-- INDICADORES NUEVOS (€ por 1.000 l, INTENSIVOS: se ponderan, no se suman):
--   precio_carburante                 precio con impuestos
--   precio_carburante_sin_impuestos   precio sin impuestos (la diferencia es la carga fiscal)
-- Ambos con la dimensión nueva `carburante` (gasolina_95 | gasoleo_auto | gasoleo_calefaccion)
-- y `frecuencia=semanal` (decisión D3). `semanal` entra en el vocabulario de `frecuencia`.
--
-- PERIODO. Como el diario del BdE: `periodo` = AAAA-MM-DD (el lunes), `periodo_codigo` = 'W',
-- `fecha` = ese día. La etiqueta semanal de `etiquetaPeriodo` y las reglas de `INDICADOR_AGG` de
-- la app (la web) NO se tocan aquí.
--
-- LICENCIA. Aviso legal de la Comisión (Decisión 2011/833/UE): reutilización con cita. Los flags
-- los pone `catalog-load` desde `catalogs/phase1_spain_sources.csv`, que es la fuente de verdad.

INSERT INTO indicadores.dimension_valor (dimension, valor, nombre, abrev, descripcion, orden) VALUES
 ('frecuencia', 'semanal', 'Semanal', 'semanal',
  'Periodos AAAA-MM-DD (el lunes de la semana), con periodo_codigo W y fecha = ese lunes.', 5)
ON CONFLICT (dimension, valor) DO NOTHING;

INSERT INTO indicadores.dimension (clave, nombre, descripcion, ausencia, orden) VALUES
 ('carburante', 'Carburante',
  'Producto petrolífero de las series de precios de carburantes.',
  'no aplica: cada serie de precio de carburante nombra su producto', 13)
ON CONFLICT (clave) DO NOTHING;

INSERT INTO indicadores.dimension_valor (dimension, valor, nombre, abrev, descripcion, orden) VALUES
 ('carburante', 'gasolina_95',         'Gasolina 95',            'gasolina 95',
  'Euro-super 95 (Weekly Oil Bulletin, producto I).', 1),
 ('carburante', 'gasoleo_auto',        'Gasóleo de automoción',  'gasóleo',
  'Gasóleo de automoción (diésel; Weekly Oil Bulletin, producto I).', 2),
 ('carburante', 'gasoleo_calefaccion', 'Gasóleo de calefacción', 'gasóleo calef.',
  'Gasóleo de calefacción (Weekly Oil Bulletin, producto II).', 3)
ON CONFLICT (dimension, valor) DO NOTHING;

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion, expresion_defecto) VALUES
    ('precio_carburante', 'Precio de los carburantes', '€ por 1.000 l',
     'Precio medio al consumidor de gasolina 95, gasóleo de automoción y gasóleo de calefacción, con todos los impuestos (Weekly Oil Bulletin de la Comisión Europea), semanal (lunes) desde 2005. Sin carburante nombrado, gasolina 95. INTENSIVA: se pondera al agregar, no se suma.',
     '{"carburante": "gasolina_95", "frecuencia": "semanal"}'::jsonb),
    ('precio_carburante_sin_impuestos', 'Precio de los carburantes sin impuestos', '€ por 1.000 l',
     'Mismo precio que `precio_carburante` sin impuestos ni gravámenes (Weekly Oil Bulletin). La diferencia con aquel es la carga fiscal. Sin carburante nombrado, gasolina 95. INTENSIVA.',
     '{"carburante": "gasolina_95", "frecuencia": "semanal"}'::jsonb)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES
    ('ec_weekly_oil_bulletin', 'Comisión Europea: Weekly Oil Bulletin (histórico de precios)',
     'energía UE',
     'precios semanales de gasolina 95, gasóleo de automoción y gasóleo de calefacción, con y sin impuestos',
     'pais', 'Comisión Europea (DG Energía)',
     'https://energy.ec.europa.eu/data-and-analysis/weekly-oil-bulletin_en', 'download',
     'Aviso legal de la Comisión Europea (Decisión 2011/833/UE): reutilización con cita de la fuente',
     true, 'semanal', 'XLSX', 2,
     'Sembrada por la migración 126. La fuente de verdad es catalogs/phase1_spain_sources.csv.')
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'ec_weekly_oil_bulletin', 'https://commission.europa.eu/legal-notice_en',
       'Commission reuse policy (Decision 2011/833/EU)',
       'Reproduction is authorised provided the source is acknowledged (Weekly Oil Bulletin: "Reproduction is authorised provided the source is acknowledged. © European Communities").',
       'Source: European Commission, Weekly Oil Bulletin, https://energy.ec.europa.eu/data-and-analysis/weekly-oil-bulletin_en',
       'agente-dev/migracion-126', '{}'::jsonb
WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'ec_weekly_oil_bulletin');

INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad) VALUES
    ('ec_weekly_oil_bulletin', 'Weekly Oil Bulletin', 'Comisión Europea (DG Energía)',
     'Precios semanales al consumidor de carburantes, con y sin impuestos, por país (UE-27 + Reino Unido), desde 2005.', 2)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado) VALUES
    ('ec_weekly_oil_bulletin', 'ec_weekly_oil_bulletin', 'continuo', NULL, 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, 'pais', 1::smallint, 'ec_weekly_oil_bulletin',
       'Único proveedor: Weekly Oil Bulletin de la Comisión Europea.'
  FROM (VALUES ('precio_carburante'), ('precio_carburante_sin_impuestos')) AS v(indicador)
 WHERE NOT EXISTS (SELECT 1 FROM indicadores.preferencia_dato p
                    WHERE p.indicador = v.indicador AND p.nivel = 'pais'
                      AND p.dataset = 'ec_weekly_oil_bulletin');

DO $$
DECLARE n int;
BEGIN
    PERFORM 1 FROM indicadores.dimension_valor WHERE dimension = 'frecuencia' AND valor = 'semanal';
    ASSERT FOUND, 'Migración 126: falta frecuencia=semanal';
    SELECT count(*) INTO n FROM indicadores.dimension_valor WHERE dimension = 'carburante';
    ASSERT n = 3, 'Migración 126: carburante debe tener 3 valores, tiene ' || n;
    SELECT count(*) INTO n FROM indicadores.indicador
     WHERE codigo IN ('precio_carburante', 'precio_carburante_sin_impuestos');
    ASSERT n = 2, 'Migración 126: faltan indicadores: ' || n;
    PERFORM 1 FROM raw.raw_sources WHERE source_id = 'ec_weekly_oil_bulletin';
    ASSERT FOUND, 'Migración 126: falta raw_sources.ec_weekly_oil_bulletin';
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador IN ('precio_carburante', 'precio_carburante_sin_impuestos')
       AND nivel = 'pais' AND dataset = 'ec_weekly_oil_bulletin';
    ASSERT n = 2, 'Migración 126: faltan preferencias de dato: ' || n;
END $$;
