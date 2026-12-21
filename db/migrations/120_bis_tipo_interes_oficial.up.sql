-- BIS: tipos de interes oficiales de bancos centrales, WS_CBPOL mensual (120).
--
-- POR QUE. Ampliacion de series por pais. El BIS publica el tipo de politica
-- monetaria de 38 bancos centrales vivos mas la zona euro (XM), con 10 series nacionales
-- discontinuadas el mes en que su pais entro en el euro (Espana: 1945-01 -> 1998-12).
-- Verificado el 2026-10-07: https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/M.
-- ?format=csv (200, 12.9 MB, 25096 filas, 49 REF_AREA).
--
-- ZONA EUR0 (decision D1 = replicar). No existe una ubicacion "zona euro" en el mapa, asi
-- que el adaptador (`sources/bis.py`, `indicadores.BisSource`) fabrica, a partir de la
-- serie XM, una serie DERIVADA (`calculo='derivado'`, migracion 048) por cada miembro desde
-- su fecha de adhesion al euro: Espana sale con tipo continuo 1945-2026 (Banco de Espana
-- hasta 1998 en el indicador `tipo_interes`, BCE despues en este). La serie XM misma NUNCA
-- se publica: no es un pais.
--
-- LICENCIA (decision D2 = BIS si es derivable). Los terminos del BIS ("Terms of permitted
-- use of BIS statistics", https://data.bis.org/help/legal) no prohiben modificar el dato,
-- a diferencia del BCE ("statistics... are not modified") y de Transparencia Internacional
-- (CC BY-ND): por eso la replicacion de XM a los miembros se hace aqui, con el BIS, y no
-- con el BCE. `derivable=true`.
--
-- CODIGO NUEVO. `tipo_interes_oficial`, no `tipo_interes` (BdE, nacional, lo esta repartiendo
-- la sesion `bde/variantes` sin mergear): usar codigos nuevos evita pisarla.
--
-- NO AGREGABLE EN LA APP. La regla `no_agregable` de `INDICADOR_AGG` vive en el repo de la
-- app (la web), no en este esquema: hay que anadir `tipo_interes_oficial` ahi a
-- mano (un tipo de interes no se suma ni se promedia sin ponderar por algo que esta fuente
-- no trae). Esta migracion NO la toca.

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('tipo_interes_oficial', 'Tipo de interés oficial', '%',
     'Tipo de interés de política monetaria fijado por el banco central o, en la zona euro, por el BCE (BIS, Central Bank Policy Rates / WS_CBPOL), mensual, fin de periodo. Los miembros de la zona euro reciben el tipo del BCE replicado desde su fecha de adhesión (serie derivada); antes de esa fecha, el tipo es el de su banco central nacional si el BIS lo publica. NO agregable: un tipo de interés no se suma ni se promedia sin ponderar por algo que esta fuente no trae (ver INDICADOR_AGG en la app).')
ON CONFLICT (codigo) DO NOTHING;

-- Los cuatro flags de licencia y `licencia_clasificacion` se dejan a NULL aquí
-- (estado `candidate`, por defecto) a propósito: `catalog-load` los pone desde
-- `catalogs/phase1_spain_sources.csv`, que es la fuente de verdad, y solo
-- entonces pasa a `active` (igual que la 095 con imf_cpi/imf_er).
INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES
    ('bis_data_portal', 'BIS: tipos de interés oficiales de bancos centrales (WS_CBPOL)',
     'bancos centrales', 'tipo de interés de política monetaria por banco central o zona monetaria',
     'pais', 'Bank for International Settlements',
     'https://data.bis.org/topics/CBPOL', 'api',
     'Terms of permitted use of BIS statistics (https://data.bis.org/help/legal): uso sin restricción con cita del BIS como fuente; uso comercial permitido sin cargo adicional a suscriptores; no prohíbe modificar ni derivar',
     true, 'mensual (también diaria; solo se ingiere la mensual)', 'API SDMX 2.1 CSV sin clave', 2,
     'Sembrada por la migración 120. La fuente de verdad es catalogs/phase1_spain_sources.csv.')
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'bis_data_portal', 'https://data.bis.org/help/legal',
       'Terms of permitted use of BIS statistics',
       'The use of the statistics is unrestricted, provided that: if the statistics are reproduced, the BIS must be cited in your publication or product as the source of the statistics; [...] if the statistics will be used in a commercial publication or product, their inclusion in the publication or product will not result in any additional charge to subscribers or other users [...]. No other use is permissible. The BIS reserves the right to alter these terms at any time.',
       'Source: Bank for International Settlements, Central Bank Policy Rates (WS_CBPOL), https://data.bis.org/topics/CBPOL',
       'agente-dev/migracion-120', '{}'::jsonb
WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'bis_data_portal');

INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad) VALUES
    ('bis_data_portal', 'Central Bank Policy Rates (WS_CBPOL)', 'Bank for International Settlements',
     'Portal de datos del BIS, flujo continuo mensual: 38 bancos centrales vivos más la zona euro (XM), con 10 series nacionales discontinuadas al entrar en el euro.', 2)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado) VALUES
    ('bis_data_portal', 'bis_data_portal', 'continuo', NULL, 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT 'tipo_interes_oficial', 'pais', 1::smallint, 'bis_data_portal',
       'Único proveedor: BIS WS_CBPOL (con la zona euro replicada a sus miembros).'
ON CONFLICT DO NOTHING;

DO $$
DECLARE n int;
BEGIN
    PERFORM 1 FROM indicadores.indicador WHERE codigo = 'tipo_interes_oficial';
    ASSERT FOUND, 'Migración 120: falta el indicador tipo_interes_oficial';
    PERFORM 1 FROM raw.raw_sources WHERE source_id = 'bis_data_portal';
    ASSERT FOUND, 'Migración 120: falta raw_sources.bis_data_portal';
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'tipo_interes_oficial' AND nivel = 'pais' AND dataset = 'bis_data_portal';
    ASSERT n = 1, 'Migración 120: falta la preferencia de dato de tipo_interes_oficial';
END $$;
