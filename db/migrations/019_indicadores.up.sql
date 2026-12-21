-- Esquema canónico homogéneo para series de indicadores socioeconómicos
-- (población, PIB, paro, IPC, presupuestos…), independiente del proveedor.
--
-- Invariantes que materializa este esquema:
--   1. Cada DATO (indicadores.observacion) pertenece a una SERIE
--      (indicadores.fuente_serie) → columna serie_id NOT NULL.
--   2. Cada SERIE tiene una LICENCIA: enlaza a raw.raw_sources (FK) y además
--      guarda una copia trazable de la licencia (columna licencia NOT NULL),
--      de modo que es imposible insertar una serie sin licencia.
--   3. Trazabilidad completa de cada dato: observacion.snapshot_id → raw_snapshots
--      → raw_documents → raw_sources (origen + licencia) y observacion.run_id
--      → staging.normalization_runs (cómo se normalizó, con qué versión).

CREATE SCHEMA IF NOT EXISTS indicadores;

COMMENT ON SCHEMA indicadores IS
    'Series de indicadores socioeconómicos normalizadas a un modelo homogéneo. '
    'Cada dato enlaza a su serie (fuente) y cada serie a una licencia trazable.';

-- Taxonomía homogénea de indicadores (qué se mide, con unidad por defecto).
CREATE TABLE indicadores.indicador (
    codigo          text        PRIMARY KEY,   -- 'poblacion','pib','ipc','epa_tasa_paro'…
    nombre          text        NOT NULL,
    unidad_defecto  text        NOT NULL DEFAULT '',
    descripcion     text        NOT NULL DEFAULT '',
    CHECK (btrim(codigo) <> ''),
    CHECK (btrim(nombre) <> '')
);

-- SERIE = la fuente concreta de cada dato. Enlaza a raw.raw_sources (de donde
-- hereda la licencia) y copia la licencia de forma trazable e inmutable a NULL.
CREATE TABLE indicadores.fuente_serie (
    id                    bigserial   PRIMARY KEY,
    source_id             text        NOT NULL REFERENCES raw.raw_sources(source_id),
    serie_externa         text        NOT NULL,   -- COD de la serie en el proveedor (INE: p.ej. IPC251852)
    indicador             text        NOT NULL REFERENCES indicadores.indicador(codigo),
    nombre                text        NOT NULL,
    unidad                text        NOT NULL DEFAULT '',
    periodicidad          text        NOT NULL DEFAULT '',  -- 'mensual'|'trimestral'|'anual'|…
    nivel                 text        NOT NULL DEFAULT 'desconocido'
        CHECK (nivel IN ('nacional', 'ccaa', 'provincia', 'municipio', 'desconocido')),
    url                   text,
    -- Licencia: garantía estructural de que ninguna serie existe sin licencia.
    licencia              text        NOT NULL CHECK (btrim(licencia) <> ''
                                       AND licencia !~* 'pendiente|unknown|desconocid'),
    atribucion            text,
    atribucion_requerida  boolean     NOT NULL DEFAULT true,
    -- Dimensiones no territoriales de la serie (Sexo, Grupo, Tipo de dato…)
    -- para poder filtrar en explotación sin perder el detalle del proveedor.
    metadata              jsonb       NOT NULL DEFAULT '{}'::jsonb,
    creado_en             timestamptz NOT NULL DEFAULT now(),
    actualizado_en        timestamptz NOT NULL DEFAULT now(),
    CHECK (btrim(serie_externa) <> ''),
    UNIQUE (source_id, serie_externa)
);

-- OBSERVACIÓN = cada dato individual. Cada dato pertenece a una serie (fuente).
CREATE TABLE indicadores.observacion (
    id              bigserial    PRIMARY KEY,
    serie_id        bigint       NOT NULL REFERENCES indicadores.fuente_serie(id) ON DELETE CASCADE,
    nivel           text         NOT NULL
        CHECK (nivel IN ('nacional', 'ccaa', 'provincia', 'municipio')),
    codigo_ine      text,                        -- NULL para nacional; INE 2/2/5 dígitos según nivel
    periodo         text         NOT NULL,       -- etiqueta canónica: '2025' | '2025-M12' | '2025-T3'
    anyo            smallint     NOT NULL,
    periodo_codigo  text         NOT NULL DEFAULT '',  -- código crudo del proveedor ('A','M12','T3')
    fecha           date,                        -- fecha de referencia (orden temporal)
    valor           double precision,            -- NULL = dato no disponible para ese periodo
    tipo_dato       text,                        -- 'Definitivo'|'Provisional'|'Avance'…
    -- Trazabilidad: de qué captura raw y de qué run de normalización procede.
    snapshot_id     uuid         NOT NULL REFERENCES raw.raw_snapshots(id),
    run_id          uuid         REFERENCES staging.normalization_runs(id),
    actualizado_en  timestamptz  NOT NULL DEFAULT now(),
    CHECK (codigo_ine IS NULL OR btrim(codigo_ine) <> ''),
    CHECK ((nivel = 'nacional') OR (codigo_ine IS NOT NULL)),
    -- Un dato por (serie, territorio, periodo). NULLS NOT DISTINCT trata el
    -- codigo_ine NULL (nacional) como un único valor, evitando duplicados.
    UNIQUE NULLS NOT DISTINCT (serie_id, nivel, codigo_ine, periodo)
);

CREATE INDEX ix_fuente_serie_indicador_nivel
    ON indicadores.fuente_serie (indicador, nivel);
CREATE INDEX ix_fuente_serie_source
    ON indicadores.fuente_serie (source_id);
CREATE INDEX ix_observacion_serie_fecha
    ON indicadores.observacion (serie_id, fecha);
CREATE INDEX ix_observacion_territorio
    ON indicadores.observacion (nivel, codigo_ine, periodo);
CREATE INDEX ix_observacion_snapshot
    ON indicadores.observacion (snapshot_id);

-- Vista de explotación: cada dato con su serie, fuente y licencia/atribución
-- ya resueltas, lista para la capa web (la atribución viaja con el dato).
CREATE VIEW indicadores.v_observacion AS
SELECT
    o.id,
    fs.indicador,
    o.nivel,
    o.codigo_ine,
    o.periodo,
    o.anyo,
    o.fecha,
    o.valor,
    fs.unidad,
    o.tipo_dato,
    fs.id            AS serie_id,
    fs.serie_externa,
    fs.nombre        AS serie_nombre,
    fs.metadata      AS serie_metadata,
    fs.source_id,
    fs.licencia,
    fs.atribucion,
    fs.atribucion_requerida,
    o.snapshot_id
FROM indicadores.observacion o
JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id;

COMMENT ON TABLE indicadores.fuente_serie IS
    'Serie = fuente de cada dato. FK a raw.raw_sources + copia trazable de la licencia.';
COMMENT ON TABLE indicadores.observacion IS
    'Cada dato individual; serie_id (fuente) NOT NULL y snapshot_id (raw) para trazabilidad.';
COMMENT ON COLUMN indicadores.observacion.codigo_ine IS
    'Código INE del territorio: NULL=nacional, 2 díg=CCAA/provincia, 5 díg=municipio.';

-- Semilla de la taxonomía de indicadores de Fase 1/2.
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('poblacion',      'Población',                       'personas', 'Cifras de población residente'),
    ('pib',            'Producto Interior Bruto',         'M€',       'PIB a precios de mercado'),
    ('pib_per_capita', 'PIB per cápita',                  '€',        'PIB por habitante'),
    ('ipc',            'Índice de Precios de Consumo',    'índice',   'IPC base 2021'),
    ('epa_tasa_paro',  'Tasa de paro (EPA)',              '%',        'Tasa de paro, Encuesta de Población Activa'),
    ('epa_tasa_actividad', 'Tasa de actividad (EPA)',     '%',        'Tasa de actividad, EPA'),
    ('paro_registrado','Paro registrado',                 'personas', 'Paro registrado (SEPE)'),
    ('presupuesto',    'Presupuesto / gasto público',     '€',        'Presupuestos y ejecución del sector público')
ON CONFLICT (codigo) DO NOTHING;
