-- Energia: EIA (INTL.zip) y Ember mensual, con la dimension `fuente_energia` (125).
--
-- POR QUE. Ampliacion de series por pais. La EIA publica, por pais y en
-- dominio publico, el consumo, la generacion y la capacidad electricas anuales
-- 1980-2024 (por fuente) y la produccion de crudo anual y mensual (1973-2026). Ember
-- publica la generacion mensual por fuente (CC BY 4.0). Verificado el 2026-10-07:
--   https://www.eia.gov/opendata/bulk/INTL.zip                                  (24 MB, 200)
--   https://storage.googleapis.com/emb-prod-bkt-publicdata/public-downloads/
--     monthly_full_release_long_format.csv                                      (70 MB, 200)
--
-- DIMENSION `fuente_energia`, como `sexo` (093) y `frecuencia` (094): el desglose por
-- fuente es una EXPRESION de `generacion_electricidad` / `capacidad_electrica`, no un
-- codigo por fuente. LA AUSENCIA ES "TODAS LAS FUENTES (TOTAL)" y es la unica forma de
-- decirlo: no hay valor `total`. La app debe tratar la ausencia en la peticion como
-- "solo series sin la clave" (`AUSENCIA_DIMENSION` en web/lib/core/claveIndicador.ts;
-- NO se toca aqui: repo de ingesta).
--
-- ATENCION: `fosil`, `renovable` y `limpia` son AGREGADOS de las fuentes simples
-- (`limpia` = renovable + nuclear, definicion de Ember). No se pueden sumar con ellas.
--
-- FRECUENCIA. Lo anual es la frecuencia principal (sin clave, como el resto de series
-- anuales): EIA electricidad = `{}` / `{fuente_energia: x}`. Lo mensual lleva
-- `frecuencia=mensual`: Ember (generacion, demanda) y la produccion mensual de crudo.
--
-- SIN PRECIOS NI RESERVAS (alcance de la ficha).
--
-- LICENCIA. EIA: dominio publico (obra del Gobierno de EE. UU.). Ember: CC BY 4.0. Los
-- flags los pone `catalog-load` desde `catalogs/phase1_spain_sources.csv`.

INSERT INTO indicadores.dimension (clave, nombre, descripcion, ausencia, orden) VALUES
 ('fuente_energia', 'Fuente de energia',
  'Fuente primaria de la electricidad generada o de la capacidad instalada. Solo la llevan las series desglosadas por fuente.',
  'todas las fuentes (total)', 12)
ON CONFLICT (clave) DO NOTHING;

INSERT INTO indicadores.dimension_valor (dimension, valor, nombre, abrev, descripcion, orden) VALUES
 ('fuente_energia', 'carbon',          'Carbón',                  'carbón',     'Carbón (hulla, lignito).', 1),
 ('fuente_energia', 'gas',             'Gas natural',             'gas',        'Gas natural.', 2),
 ('fuente_energia', 'petroleo',        'Petróleo',                'petróleo',   'Derivados del petróleo (EIA).', 3),
 ('fuente_energia', 'otros_fosiles',   'Otros fósiles',           'otros fós.', 'Otros combustibles fósiles (gases de proceso, etc.).', 4),
 ('fuente_energia', 'nuclear',         'Nuclear',                 'nuclear',    'Energía nuclear.', 5),
 ('fuente_energia', 'hidroelectrica',  'Hidroeléctrica',          'hidro',      'Hidroeléctrica (sin bombeo en la EIA).', 6),
 ('fuente_energia', 'eolica',          'Eólica',                  'eólica',     'Energía eólica.', 7),
 ('fuente_energia', 'solar',           'Solar',                   'solar',      'Solar fotovoltaica y termosolar.', 8),
 ('fuente_energia', 'bioenergia',      'Bioenergía',              'bioenergía', 'Biomasa, biogás y residuos renovables.', 9),
 ('fuente_energia', 'geotermica',      'Geotérmica',              'geotérmica', 'Energía geotérmica.', 10),
 ('fuente_energia', 'otras_renovables','Otras renovables',        'otras ren.', 'Otras renovables (Ember: mareomotriz, geotérmica y otras).', 11),
 ('fuente_energia', 'fosil',           'Total fósil (agregado)',  'fósil',      'AGREGADO de todas las fuentes fósiles. No sumar con las fuentes simples.', 20),
 ('fuente_energia', 'renovable',       'Total renovable (agregado)', 'renovable','AGREGADO de todas las renovables. No sumar con las fuentes simples.', 21),
 ('fuente_energia', 'limpia',          'Total limpia (agregado)', 'limpia',     'AGREGADO renovables + nuclear (definición de Ember). No sumar con las fuentes simples.', 22)
ON CONFLICT (dimension, valor) DO NOTHING;

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('consumo_electricidad', 'Consumo de electricidad', 'TWh',
     'Consumo neto de electricidad (EIA, anual 1980-2024; Ember, demanda mensual). Cantidad: se SUMA al agregar.'),
    ('generacion_electricidad', 'Generación de electricidad', 'TWh',
     'Generación neta de electricidad (EIA anual 1980-2024; Ember mensual). Sin la dimensión fuente_energia es el total; con ella, el desglose por fuente. Cantidad: se SUMA al agregar.'),
    ('capacidad_electrica', 'Capacidad eléctrica instalada', 'GW',
     'Potencia eléctrica instalada (EIA, anual 1980-2024). Sin fuente_energia es el total; con ella, el desglose por fuente. Cantidad: se SUMA al agregar.'),
    ('produccion_crudo', 'Producción de crudo', 'miles de barriles al día',
     'Producción de petróleo crudo incluidos condensados de yacimiento (EIA, anual desde 1973 y mensual con frecuencia=mensual). Es un caudal medio diario: se SUMA entre países.')
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES
    ('eia_opendata', 'EIA: International Energy Statistics (INTL)',
     'energía',
     'consumo, generación y capacidad eléctricas por fuente y producción de crudo, por país',
     'pais', 'U.S. Energy Information Administration (EIA)',
     'https://www.eia.gov/opendata/bulk/INTL.zip', 'api',
     'Dominio público (obra del Gobierno de EE. UU.); se pide citar a la EIA como fuente',
     true, 'anual / mensual', 'JSON-lines en ZIP (bulk INTL.zip)', 2,
     'Sembrada por la migración 125. La fuente de verdad es catalogs/phase1_spain_sources.csv.'),
    ('ember_electricity', 'Ember: Monthly Electricity Data',
     'energía',
     'generación eléctrica mensual por fuente y demanda mensual, por país',
     'pais', 'Ember',
     'https://ember-energy.org/data/monthly-electricity-data/', 'download',
     'CC BY 4.0 con atribución a Ember',
     true, 'mensual', 'CSV largo', 2,
     'Sembrada por la migración 125. La fuente de verdad es catalogs/phase1_spain_sources.csv.')
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'eia_opendata', 'https://www.eia.gov/about/copyrights_reuse.php',
       'Public domain (US Government work)',
       'Unless otherwise noted, the information on the EIA website is in the public domain and may be reproduced, published or otherwise used without EIA permission. We request that EIA be cited as the data source.',
       'Source: U.S. Energy Information Administration (EIA), International Energy Statistics, https://www.eia.gov/international/data/world',
       'agente-dev/migracion-125', '{}'::jsonb
WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'eia_opendata');

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'ember_electricity', 'https://ember-energy.org/creative-commons/',
       'CC BY 4.0',
       'Ember publishes its data under the Creative Commons Attribution 4.0 International licence (CC BY 4.0): you are free to share and adapt it, including commercially, as long as you give appropriate credit to Ember.',
       'Source: Ember, Monthly Electricity Data, https://ember-energy.org/data/monthly-electricity-data/',
       'agente-dev/migracion-125', '{}'::jsonb
WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'ember_electricity');

INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad) VALUES
    ('eia_opendata', 'EIA: International Energy Statistics', 'U.S. Energy Information Administration',
     'Electricidad (consumo, generación y capacidad, por fuente) y producción de crudo, anual y mensual, por país.', 2),
    ('ember_electricity', 'Ember: Monthly Electricity Data', 'Ember',
     'Generación eléctrica mensual por fuente y demanda mensual por país.', 3)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado) VALUES
    ('eia_opendata',      'eia_opendata',      'continuo', NULL, 'vigente'),
    ('ember_electricity', 'ember_electricity', 'continuo', NULL, 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

-- La EIA es el titular de lo anual; Ember solo sirve la expresion mensual, que la EIA
-- no tiene para electricidad. Crudo y capacidad: un unico proveedor.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, 'pais', 1::smallint, 'eia_opendata', 'Titular del dato anual.'
  FROM (VALUES ('consumo_electricidad'), ('generacion_electricidad'),
               ('capacidad_electrica'), ('produccion_crudo')) AS v(indicador)
 WHERE NOT EXISTS (SELECT 1 FROM indicadores.preferencia_dato p
                    WHERE p.indicador = v.indicador AND p.nivel = 'pais'
                      AND p.dataset = 'eia_opendata');

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, dimensiones, nota)
SELECT v.indicador, 'pais', 1::smallint, 'ember_electricity',
       '{"frecuencia": "mensual"}'::jsonb, 'Unico proveedor de la expresion mensual de electricidad.'
  FROM (VALUES ('consumo_electricidad'), ('generacion_electricidad')) AS v(indicador)
 WHERE NOT EXISTS (SELECT 1 FROM indicadores.preferencia_dato p
                    WHERE p.indicador = v.indicador AND p.nivel = 'pais'
                      AND p.dataset = 'ember_electricity');

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.dimension_valor WHERE dimension = 'fuente_energia';
    ASSERT n = 14, 'Migración 125: fuente_energia debe tener 14 valores, tiene ' || n;
    PERFORM 1 FROM indicadores.dimension_valor WHERE dimension = 'fuente_energia' AND valor = 'total';
    ASSERT NOT FOUND, 'Migración 125: fuente_energia=total no debe existir: el total es la AUSENCIA de la clave';
    SELECT count(*) INTO n FROM indicadores.fuente_serie WHERE dimensiones ? 'fuente_energia';
    ASSERT n = 0, 'Migración 125: ninguna serie debe llevar fuente_energia antes, hay ' || n;
    SELECT count(*) INTO n FROM indicadores.indicador
     WHERE codigo IN ('consumo_electricidad', 'generacion_electricidad',
                      'capacidad_electrica', 'produccion_crudo');
    ASSERT n = 4, 'Migración 125: faltan indicadores: ' || n;
    SELECT count(*) INTO n FROM raw.raw_sources WHERE source_id IN ('eia_opendata', 'ember_electricity');
    ASSERT n = 2, 'Migración 125: faltan fuentes en raw_sources';
    SELECT count(*) INTO n FROM indicadores.dataset_version
     WHERE dataset IN ('eia_opendata', 'ember_electricity');
    ASSERT n = 2, 'Migración 125: faltan dataset_version';
END $$;
