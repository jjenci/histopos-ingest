-- Procedencia de TODO dato, no solo de los indicadores.
--
-- El invariante 2 de la migración 019 ("cada serie tiene una licencia") solo
-- cubre `indicadores.*`. Los otros dos cuerpos de datos de la app quedaron sin
-- atar a `raw.raw_sources`, y por tanto sin licencia comprobable:
--
--   · `elections.*`   — resultados, censo y participación. La fuente existe en el
--                       catálogo (`mir_infoelectoral_resultados`) desde la 007,
--                       pero ninguna tabla electoral la referencia.
--   · `geo.*`         — las geometrías que pinta el mapa. `world.country_boundary`
--                       sí tiene su `world.source` (mig. 025); las españolas no.
--
-- Consecuencia visible: la atribución de la interfaz era un literal escrito a
-- mano, imposible de verificar contra la BD y silenciosamente falsa en cuanto
-- cambiara una fuente. Esta migración le da a cada dato un enlace real.
--
-- Qué hace:
--   1. Cataloga la cartografía seccionada del INE, que se venía usando sin estar
--      en `raw.raw_sources` (la descarga `sources/ine_seccionado.py`).
--   2. `elections.eleccion.source_id` → de qué dataset salió cada elección.
--   3. `geo.nivel.geom_source_id` → de qué dataset salió la geometría de cada nivel.
--   4. Amplía `indicadores.v_observacion` con proveedor, URLs, estado de la fuente
--      y fecha de captura, para que sea de verdad el contrato único con la web
--      que la 019 declaraba (hasta hoy la vista no la usaba nadie).
--
-- NO añade `snapshot_id` a las tablas electorales: `ingest/datamaps_ingest/load.py`
-- las escribe directamente, sin pasar por el raw lake (solo `indicadores.py` lo
-- usa), así que la columna quedaría siempre nula. Atar lo electoral al raw lake es
-- trabajo aparte; el enlace a la fuente ya permite responder por licencia.
--
-- NUMERACIÓN: va en la 042 y no en la 037 porque las 037-041 están en la rama
-- `feat/ingesta-ops` (sin mergear) y YA están aplicadas en la BD de desarrollo,
-- que corre la v41. Al mergear ambas ramas la secuencia queda contigua; una BD
-- que reciba esta 042 sin las 037-041 nunca las aplicaría después.

-- ── 1. La cartografía seccionada del INE, catalogada ─────────────────────────
-- `ine_datos_abiertos` es la API de INEbase (datos), no el seccionado censal
-- (geometrías): son descargas distintas, con formato y cadencia distintos.
-- Etiquetar las secciones con aquella fuente sería mentir sobre su origen.
INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES (
    'ine_cartografia_seccionado',
    'Cartografia digital del seccionado censal',
    'territorios',
    'geometrias secciones censales',
    'seccion',
    'Instituto Nacional de Estadistica',
    'https://www.ine.es/prodyser/cartografia/',
    'download',
    'Condiciones de reutilizacion INE datos abiertos con atribucion',
    true,
    'anual',
    'Shapefile comprimido ZIP',
    1,
    'Descarga seccionado_<anio>.zip. Origen de geo.seccion_censal.geom.'
) ON CONFLICT (source_id) DO NOTHING;

-- ── 2. Procedencia de los datos electorales ──────────────────────────────────
-- Nullable a propósito: una elección cargada a mano o desde otro proveedor sigue
-- siendo válida, y la interfaz sabe decir "fuente no registrada". Un NOT NULL
-- aquí convertiría un hueco de metadatos en un fallo de carga.
ALTER TABLE elections.eleccion
    ADD COLUMN source_id text REFERENCES raw.raw_sources(source_id);

COMMENT ON COLUMN elections.eleccion.source_id IS
    'Dataset del que salieron los resultados de esta eleccion (raw.raw_sources). '
    'De aqui cuelgan licencia y atribucion de todo elections.* para esa eleccion.';

CREATE INDEX ix_eleccion_source ON elections.eleccion (source_id);

-- Todo lo cargado hasta hoy viene de los ficheros DAT de InfoElectoral.
UPDATE elections.eleccion SET source_id = 'mir_infoelectoral_resultados';

-- ── 3. Procedencia de las geometrias ─────────────────────────────────────────
-- El catalogo de niveles es el sitio natural: son 8 filas y la geometria de un
-- nivel viene toda del mismo dataset.
ALTER TABLE geo.nivel
    ADD COLUMN geom_source_id text REFERENCES raw.raw_sources(source_id);

COMMENT ON COLUMN geo.nivel.geom_source_id IS
    'Dataset del que salen las geometrias de este nivel (raw.raw_sources). '
    'NULL = nivel sin geometria propia o sin fuente registrada. El nivel mundial '
    'no se sirve desde aqui: sus limites cuelgan de world.country_boundary.source_id.';

-- Lineas Limite del IGN: ccaa, provincia y municipio salen de ahi, y la geometria
-- de nacion es la union de las CCAA (mig. 023), asi que hereda el mismo origen.
UPDATE geo.nivel
   SET geom_source_id = 'ign_cnig_lineas_limite'
 WHERE key IN ('nacion', 'ccaa', 'provincia', 'municipio');

UPDATE geo.nivel
   SET geom_source_id = 'ine_cartografia_seccionado'
 WHERE key = 'seccion';

-- `mesa` no tiene geometria (tiene_geom = false), y `supranacional`/`barrio` estan
-- inactivos y vacios: se quedan en NULL, que es la verdad.

-- ── 4. La vista de explotacion, completa ─────────────────────────────────────
-- CREATE OR REPLACE solo admite AÑADIR columnas al final, que es justo lo que se
-- hace: las 19 columnas de la 019 conservan nombre, tipo y orden, de modo que
-- cualquier consumidor existente sigue funcionando byte a byte.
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
    -- Añadido en la 042: lo que faltaba para responder "de donde sale este dato".
    fs.url           AS serie_url,
    rs.name          AS fuente_nombre,
    rs.provider      AS proveedor,
    rs.official_url  AS fuente_url,
    rs.ingestion_status AS fuente_estado,
    sn.fetched_at    AS capturado_en
FROM indicadores.observacion o
JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
LEFT JOIN raw.raw_sources rs     ON rs.source_id = fs.source_id
LEFT JOIN raw.raw_snapshots sn   ON sn.id = o.snapshot_id;

COMMENT ON VIEW indicadores.v_observacion IS
    'Cada dato con su serie, fuente, licencia, atribucion y captura ya resueltas. '
    'Contrato unico con la capa web para la procedencia de un indicador.';
