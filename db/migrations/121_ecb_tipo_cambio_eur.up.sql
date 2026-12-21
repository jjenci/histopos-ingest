-- BCE: tipos de cambio de referencia mensuales frente al euro, EXR/M..EUR.SP00.A (121).
--
-- POR QUE. Ampliacion de series por pais. El BCE publica la media mensual del
-- tipo de cambio de referencia de 44 divisas frente al euro (1999-01 -> 2026-09), 29 vivas.
-- Verificado el 2026-10-07: https://data-api.ecb.europa.eu/service/data/EXR/M..EUR.SP00.A
-- ?format=csvdata (200, 2,7 MB). Los tipos oficiales (flujo FM) NO se ingieren: salen del BIS.
--
-- VALOR. Moneda nacional por euro, TAL CUAL, sin invertir ni convertir. La divisa se traduce
-- al pais emisor (nivel `pais`, ISO-3); las divisas retiradas por el euro (GRD, CYP, EEK...)
-- conservan su serie historica en su pais. El euro no tiene fila: es el denominador.
--
-- LICENCIA (decision D2 = derivable=false). Los terminos del BCE exigen que las estadisticas
-- "are not modified": se ingiere sin tocar y la app impide agregar, fusionar o derivar con
-- ella (`puedeDerivar`). Los flags los pone `catalog-load` desde
-- `catalogs/phase1_spain_sources.csv`, que es la fuente de verdad.
--
-- CODIGO NUEVO `tipo_cambio_eur`, no `tipo_cambio` (BdE, la esta repartiendo `bde/variantes`).
--
-- NO AGREGABLE EN LA APP. La regla `no_agregable` de `INDICADOR_AGG` vive en el repo de la
-- app (la web) y NO se toca aqui: hay que anadir `tipo_cambio_eur` a mano (un tipo
-- de cambio no se suma ni se promedia entre paises).

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('tipo_cambio_eur', 'Tipo de cambio frente al euro', 'moneda nacional por €',
     'Tipo de cambio de referencia del BCE (EXR, media mensual): unidades de la moneda nacional del país por 1 euro, sin invertir. Cada divisa se asigna a su país emisor; las divisas retiradas al entrar en el euro conservan su serie histórica. Fuente que prohíbe modificar los datos (derivable=false). NO agregable: un tipo de cambio no se suma ni se promedia entre países (ver INDICADOR_AGG en la app).')
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES
    ('ecb_data_portal', 'BCE: tipos de cambio de referencia frente al euro (EXR)',
     'divisas', 'tipo de cambio de referencia mensual de 44 divisas frente al euro',
     'pais', 'Banco Central Europeo',
     'https://data.ecb.europa.eu/data/datasets/EXR', 'api',
     'Aviso legal del BCE (https://www.ecb.europa.eu/services/disclaimer/html/index.en.html): reutilización con cita de la fuente siempre que las estadísticas no se modifiquen',
     true, 'diaria; solo se ingiere la media mensual', 'API SDMX 2.1 CSV sin clave', 2,
     'Sembrada por la migración 121. La fuente de verdad es catalogs/phase1_spain_sources.csv.')
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'ecb_data_portal', 'https://www.ecb.europa.eu/services/disclaimer/html/index.en.html',
       'ECB statistics reuse policy',
       'Reproduction of ECB statistics is allowed provided the source is acknowledged and the statistics are not modified.',
       'Source: ECB, euro foreign exchange reference rates (EXR), https://data.ecb.europa.eu/data/datasets/EXR',
       'agente-dev/migracion-121', '{}'::jsonb
WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'ecb_data_portal');

INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad) VALUES
    ('ecb_data_portal', 'Euro foreign exchange reference rates (EXR)', 'Banco Central Europeo',
     'Portal de datos del BCE, flujo EXR mensual (media): 44 divisas frente al euro desde 1999.', 2)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado) VALUES
    ('ecb_data_portal', 'ecb_data_portal', 'continuo', NULL, 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT 'tipo_cambio_eur', 'pais', 1::smallint, 'ecb_data_portal',
       'Único proveedor: BCE EXR (media mensual, moneda nacional por euro).'
ON CONFLICT DO NOTHING;

DO $$
DECLARE n int;
BEGIN
    PERFORM 1 FROM indicadores.indicador WHERE codigo = 'tipo_cambio_eur';
    ASSERT FOUND, 'Migración 121: falta el indicador tipo_cambio_eur';
    PERFORM 1 FROM raw.raw_sources WHERE source_id = 'ecb_data_portal';
    ASSERT FOUND, 'Migración 121: falta raw_sources.ecb_data_portal';
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'tipo_cambio_eur' AND nivel = 'pais' AND dataset = 'ecb_data_portal';
    ASSERT n = 1, 'Migración 121: falta la preferencia de dato de tipo_cambio_eur';
END $$;
