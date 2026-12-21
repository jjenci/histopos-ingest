-- Una version activa de cada dato, en cada momento, para toda la aplicacion.
--
-- Hasta aqui la "version" de un dato no existia como concepto: el vintage vivia
-- codificado en el NOMBRE de la fuente (`imf_weo_2026_04`), asi que una edicion
-- nueva del mismo informe entraba como si fuera OTRO PROVEEDOR. Y sin fuente
-- elegida por el usuario, cual servia el numero lo decidia una heuristica de tres
-- pasos que terminaba en un dedup sin ORDER BY -- literalmente "la ultima fila que
-- devuelva Postgres". Con `poblacion` (INE en personas contra FMI en millones) y
-- `deuda_publica_bruta` (Fiscal Monitor contra Global Debt Database) eso ya es no
-- determinista hoy: la misma consulta puede devolver numeros distintos.
--
-- Esta migracion separa los dos conceptos que estaban colapsados en `source_id`:
--
--   · DATASET  -- estable a traves de ediciones. Es lo que el usuario entiende por
--                "fuente": el World Economic Outlook, la API del INE.
--   · EDICION  -- el vintage concreto (abril 2026), 1:1 con `raw.raw_sources`.
--                Conserva SU licencia, SU atribucion y SUS snapshots, que es
--                justo por lo que cada vintage merece una fila propia alli.
--
-- Y anade la politica que sustituye a la heuristica: `preferencia_dato` dice que
-- dataset sirve cada indicador en cada nivel. La sesion puede desviarse (el gestor
-- de la interfaz), pero sin eleccion explicita la respuesta es determinista y
-- auditable.
--
-- El invariante del encargo ("1 version activa en cada momento") es ESTRUCTURAL,
-- no una convencion: el indice unico parcial `ux_dataset_version_vigente` impide
-- que un dataset tenga dos ediciones vigentes a la vez.
--
-- NO se toca `raw_sources.priority` ni `raw_sources.ingestion_status`: son estado
-- de INGESTA, no de vigencia del dato. Se documentan (punto 6) para que no se
-- vuelvan a confundir con lo de aqui. Tampoco se depende de nada de la rama
-- `feat/ingesta-ops` (migraciones 037-041, sin mergear): una BD limpia creada
-- desde `main` va 036 -> 042 -> 043 y nunca vera aquellas.

-- ── 1. El dataset ────────────────────────────────────────────────────────────
CREATE TABLE indicadores.dataset (
    codigo      text PRIMARY KEY,
    nombre      text NOT NULL,
    proveedor   text NOT NULL,
    descripcion text NOT NULL DEFAULT '',
    -- Prioridad entre DATASETS que publican el MISMO indicador (1 = preferido).
    -- Es la prioridad de SELECCION del dato. No confundir con
    -- `raw.raw_sources.priority`, que es prioridad de trabajo de ingesta.
    prioridad   smallint NOT NULL DEFAULT 3 CHECK (prioridad BETWEEN 1 AND 5),
    CHECK (btrim(codigo) <> '')
);

COMMENT ON TABLE indicadores.dataset IS
    'Conjunto de datos estable a traves de sus ediciones (vintages). Es lo que la '
    'interfaz muestra como "fuente" de un dato.';

-- ── 2. La edicion (vintage) ──────────────────────────────────────────────────
CREATE TABLE indicadores.dataset_version (
    id            bigserial PRIMARY KEY,
    dataset       text NOT NULL REFERENCES indicadores.dataset(codigo) ON UPDATE CASCADE,
    -- 1:1 con el catalogo de fuentes: cada edicion conserva su licencia y su
    -- atribucion propias, que es lo correcto y no se toca.
    source_id     text NOT NULL UNIQUE REFERENCES raw.raw_sources(source_id),
    vintage       text NOT NULL,
    vigente_desde date,
    reemplaza_a   bigint REFERENCES indicadores.dataset_version(id),
    estado        text NOT NULL DEFAULT 'vigente'
        CHECK (estado IN ('vigente', 'historico', 'retirado')),
    creado_en     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (dataset, vintage),
    CHECK (reemplaza_a IS NULL OR reemplaza_a <> id)
);

-- El invariante del encargo, en el esquema.
CREATE UNIQUE INDEX ux_dataset_version_vigente
    ON indicadores.dataset_version (dataset) WHERE estado = 'vigente';

CREATE INDEX ix_dataset_version_dataset ON indicadores.dataset_version (dataset);

COMMENT ON TABLE indicadores.dataset_version IS
    'Edicion concreta de un dataset (vintage). Como maximo una vigente por dataset '
    '(ux_dataset_version_vigente). Las historicas se conservan: sus observaciones '
    'siguen siendo consultables fijando la edicion.';

COMMENT ON COLUMN indicadores.dataset_version.estado IS
    'vigente = la que sirve el dato por defecto. historico = superada por otra '
    'edicion pero consultable. retirado = no debe servirse. NO es lo mismo que '
    'raw.raw_sources.ingestion_status, que es estado OPERATIVO de la ingesta: una '
    'edicion cerrada puede estar en paused y seguir siendo la vigente para servir.';

-- ── 3. Que dataset sirve cada indicador ──────────────────────────────────────
-- Sustituye a la heuristica implicita. `nivel` = el de `indicadores.fuente_serie`
-- ('nacional','ccaa','provincia','municipio','pais'), o '*' para cualquiera. Sin
-- CHECK cerrado a proposito: los niveles los manda `geo.nivel`, y una tabla de
-- politica no debe bloquear la aparicion de un nivel nuevo.
CREATE TABLE indicadores.preferencia_dato (
    indicador      text NOT NULL REFERENCES indicadores.indicador(codigo),
    nivel          text NOT NULL,
    prioridad      smallint NOT NULL DEFAULT 1,
    dataset        text NOT NULL REFERENCES indicadores.dataset(codigo) ON UPDATE CASCADE,
    variante       jsonb NOT NULL DEFAULT '{}'::jsonb,
    -- NULL = la edicion vigente del dataset. Fijar una edicion concreta es lo que
    -- permite congelar un informe historico para toda la aplicacion.
    fijar_version  bigint REFERENCES indicadores.dataset_version(id),
    nota           text NOT NULL DEFAULT '',
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (indicador, nivel, prioridad)
);

COMMENT ON TABLE indicadores.preferencia_dato IS
    'Politica por defecto del servidor: que dataset (y opcionalmente que edicion) '
    'sirve un indicador en un nivel. Se consulta indicador+nivel y, si no hay fila, '
    'indicador+"*"; si tampoco, gana dataset.prioridad.';

-- ── 4. Backfill desde el catalogo existente ──────────────────────────────────
-- El vintage esta en el sufijo del source_id (`_2026_04`); el resto es el dataset.
-- Los nombres traen la edicion entre parentesis ("World Economic Outlook (April
-- 2026)"): se recorta para quedarse con el nombre del dataset.
INSERT INTO indicadores.dataset (codigo, nombre, proveedor, prioridad)
SELECT DISTINCT ON (1)
       regexp_replace(rs.source_id, '_\d{4}_\d{2}$', ''),
       btrim(regexp_replace(rs.name, '\s*\([^)]*\d{4}\)\s*$', '')),
       rs.provider,
       rs.priority
  FROM raw.raw_sources rs
 WHERE EXISTS (SELECT 1 FROM indicadores.fuente_serie fs WHERE fs.source_id = rs.source_id)
 ORDER BY 1, rs.source_id DESC
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado)
SELECT regexp_replace(rs.source_id, '_\d{4}_\d{2}$', ''),
       rs.source_id,
       -- '2026_04' -> '2026-04'. Una fuente de flujo continuo (la API del INE no
       -- publica ediciones) se etiqueta 'continuo': es una edicion mas, la vigente.
       COALESCE(
           NULLIF(replace(substring(rs.source_id from '\d{4}_\d{2}$'), '_', '-'), ''),
           'continuo'
       ),
       to_date(NULLIF(substring(rs.source_id from '\d{4}_\d{2}$'), ''), 'YYYY_MM'),
       'vigente'
  FROM raw.raw_sources rs
 WHERE EXISTS (SELECT 1 FROM indicadores.fuente_serie fs WHERE fs.source_id = rs.source_id);

-- Una serie sin edicion seria un dato invisible para el resolvedor. Mejor fallar
-- la migracion que servir menos datos en silencio.
DO $$
DECLARE huerfanas text;
BEGIN
    SELECT string_agg(DISTINCT fs.source_id, ', ')
      INTO huerfanas
      FROM indicadores.fuente_serie fs
      LEFT JOIN indicadores.dataset_version dv ON dv.source_id = fs.source_id
     WHERE dv.id IS NULL;
    IF huerfanas IS NOT NULL THEN
        RAISE EXCEPTION 'Migracion 043: series sin dataset_version (source_id: %)', huerfanas;
    END IF;
END $$;

-- Las dos colisiones reales del catalogo actual, resueltas explicitamente.
--
--   · poblacion: el INE la publica en PERSONAS por provincia/ccaa/municipio; el
--     WEO en MILLONES por pais. Mezclarlas es el bug conocido de unidades, asi
--     que cada nivel tiene su dueno.
--   · deuda_publica_bruta: Fiscal Monitor y Global Debt Database publican ambos.
--     Gana el Fiscal Monitor, que es la serie fiscal de referencia y va con el
--     mismo vintage que el resto de lo fiscal.
-- Se siembran por JOIN contra lo que el backfill haya creado de verdad: en una BD
-- recien migrada, sin series todavia ingeridas, no hay datasets y esto es un no-op
-- en vez de una violacion de FK. La politica la vuelve a fijar quien ingiere.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('poblacion', 'pais', 1::smallint, 'imf_weo',
         'A nivel pais el INE solo cubre Espana. Ojo: el WEO publica en millones.'),
        ('poblacion', '*', 1::smallint, 'ine_datos_abiertos',
         'Dentro de Espana manda el INE (personas, por provincia/ccaa/municipio).'),
        ('deuda_publica_bruta', '*', 1::smallint, 'imf_fm',
         'Fiscal Monitor como serie fiscal de referencia; GDD queda como alternativa.')
       ) AS v(indicador, nivel, prioridad, dataset, nota)
  JOIN indicadores.dataset d   ON d.codigo = v.dataset
  JOIN indicadores.indicador i ON i.codigo = v.indicador
ON CONFLICT DO NOTHING;

-- ── 5. La vista de explotacion, con la edicion ───────────────────────────────
-- CREATE OR REPLACE solo admite ANADIR columnas al final: las 25 de la 042
-- conservan nombre, tipo y orden, asi que los consumidores actuales no se enteran.
CREATE OR REPLACE VIEW indicadores.v_observacion AS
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
    o.snapshot_id,
    fs.url           AS serie_url,
    rs.name          AS fuente_nombre,
    rs.provider      AS proveedor,
    rs.official_url  AS fuente_url,
    rs.ingestion_status AS fuente_estado,
    sn.fetched_at    AS capturado_en,
    -- Anadido en la 043: de que edicion del dataset sale el numero.
    dv.dataset       AS dataset,
    d.nombre         AS dataset_nombre,
    dv.id            AS dataset_version_id,
    dv.vintage       AS vintage,
    dv.estado        AS vintage_estado,
    dv.vigente_desde AS vintage_desde
FROM indicadores.observacion o
JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
LEFT JOIN raw.raw_sources rs     ON rs.source_id = fs.source_id
LEFT JOIN raw.raw_snapshots sn   ON sn.id = o.snapshot_id
LEFT JOIN indicadores.dataset_version dv ON dv.source_id = fs.source_id
LEFT JOIN indicadores.dataset d          ON d.codigo = dv.dataset;

COMMENT ON VIEW indicadores.v_observacion IS
    'Cada dato con su serie, fuente, licencia, atribucion, captura y edicion del '
    'dataset ya resueltas. Contrato unico con la capa web para la procedencia.';

-- ── 6. Deslindar de la ingesta ───────────────────────────────────────────────
-- `priority` no tiene comentario y se presta justo a la confusion que esta
-- migracion viene a deshacer. `ingestion_status` NO se comenta aqui a proposito:
-- su documentacion es de la seccion /ingesta (migracion 039, rama feat/ingesta-ops)
-- y pisarla desde aqui la perderia al mergear. El deslinde por ese lado esta en el
-- comentario de `indicadores.dataset_version.estado`.
COMMENT ON COLUMN raw.raw_sources.priority IS
    'Prioridad de TRABAJO DE INGESTA (que traer antes). NO decide que fuente sirve '
    'un dato: eso es indicadores.dataset.prioridad + indicadores.preferencia_dato.';
