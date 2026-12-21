-- Reconcilia el Nomenclator del IGN con el historial de migraciones (109).
--
-- POR QUE. Un trabajo anterior (2026-09-13) creo en la BD de desarrollo la tabla
-- `geo.entidad_poblacion`, la columna `geo.municipio.entidad_capital_id`, el
-- nivel `entidad` de `geo.nivel` y el comando `ingest-nomenclator` de
-- `ops.comando`... y su cierre git se omitio: ni la migracion ni el adaptador
-- llegaron a ninguna rama. La BD de desarrollo tiene los objetos; el repo, no.
-- Una BD reconstruida desde las migraciones los perdia todos.
--
-- QUE HACE. Declara esos objetos TAL COMO ESTAN en la BD de desarrollo (volcados
-- con pg_dump el 2026-10-05, no copiados del encargo, que proponia un esquema
-- distinto: ver «Diferencias» abajo). Es IDEMPOTENTE: cada sentencia lleva
-- IF NOT EXISTS u ON CONFLICT DO NOTHING, asi que
--   * en la BD de desarrollo no cambia nada (los COMMENT se reescriben iguales);
--   * en una BD que llega aqui sin los objetos, los crea vacios, y los llena
--     despues el comando `ingest-nomenclator`.
-- No carga datos: DDL y semillas de catalogo, nada mas. El volcado de los
-- asentamientos al modelo unico (geo.entidad y sus tres relaciones) lo hace el
-- propio comando al terminar cada carga (`load.sincronizar_asentamientos`), con
-- las mismas sentencias que la 081.
--
-- OJO, 081. `081_backfill_entidad.up.sql` lee `geo.entidad_poblacion` (lineas
-- 191-214, 293-298 y 435), y esa tabla no la crea ninguna migracion anterior:
-- en una BD vacia la 081 aborta con «relation "geo.entidad_poblacion" does not
-- exist» y esta 109 no llega a ejecutarse. Esta migracion NO arregla eso (no se
-- reescribe una migracion ya aplicada): solo deja el esquema declarado. Para
-- reconstruir desde cero hay que crear la tabla ANTES de la 081 — este fichero
-- vale tal cual para eso, porque solo depende de objetos anteriores a la 081
-- (geo.municipio 002, geo.nivel 022/026/042, ops.comando 037, raw.raw_sources).
--
-- Diferencias entre lo que se pidio y lo que de verdad se creo (manda la BD):
--   * sin `entity_id`, `deleted_at`, `suprimida_ine`, `discrepante_ine` ni
--     trigger `entities_auto_register`: el nodo del grafo de un asentamiento lo
--     da de alta el modelo unico (`geo.entidad.entity_id`), no esta tabla;
--   * `altitud integer` (no `altitud_m smallint`) y `geom` NOT NULL;
--   * indices `ix_entidad_poblacion_municipio` y `ix_entidad_poblacion_tipo`
--     (no los tres del encargo: ni lower(nombre) ni gist(geom));
--   * nivel `entidad` con entity_type = 'entidad_poblacion' y tiene_geom = true
--     (el encargo decia 'entidad' y false);
--   * `geo.municipio.poblacion` no tiene COMMENT (el encargo lo pedia).

-- ── 1. La fuente, antes que el nivel ──────────────────────────────────────────
-- `geo.nivel.geom_source_id` tiene FK contra raw.raw_sources, y en una BD recien
-- migrada `catalog-load` todavia no ha corrido (misma trampa de orden que la 042
-- resolvio para `ine_cartografia_seccionado`). Valores de
-- `catalogs/phase1_spain_sources.csv`; `catalog-load` los pisa despues.
INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES (
    'ign_cnig_nomenclator',
    'Nomenclator geografico',
    'territorios y lugares',
    'nombres oficiales entidades y toponimia',
    'nacional ccaa provincia municipio entidad singular',
    'IGN CNIG',
    'https://centrodedescargas.cnig.es/CentroDescargas/index.jsp',
    'download',
    'CC-BY 4.0 compatible Orden FOM/2807/2015',
    true,
    'periodica',
    'CSV Shapefile o descarga CNIG',
    2,
    'Complementa geometrias con nombres oficiales y toponimia'
) ON CONFLICT (source_id) DO NOTHING;

-- ── 2. La tabla de entidades de poblacion ─────────────────────────────────────
CREATE TABLE IF NOT EXISTS geo.entidad_poblacion (
    id           serial      PRIMARY KEY,
    -- prov(2) + mun(3) + colectiva(2) + singular(2) + nucleo(2)
    codigo_ine   char(11)    NOT NULL UNIQUE,
    nombre       text        NOT NULL,
    -- Literal del IGN, sin CHECK cerrado: un septimo valor en la proxima vintage
    -- no puede tumbar la ingesta.
    tipo         text        NOT NULL,
    municipio_id integer     NOT NULL REFERENCES geo.municipio(id),
    poblacion    integer,
    altitud      integer,
    geom         geometry(Point, 4326) NOT NULL,
    creado_en    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_entidad_poblacion_municipio ON geo.entidad_poblacion (municipio_id);
CREATE INDEX IF NOT EXISTS ix_entidad_poblacion_tipo      ON geo.entidad_poblacion (tipo);

COMMENT ON TABLE geo.entidad_poblacion IS
    'Toponimia y entidades de población del Nomenclátor IGN/CNIG (NGMEP). La capital de un municipio NO es la entidad "..000101": sale de MUNICIPIOS.COD_INE_CAPITAL (ver geo.municipio.entidad_capital_id).';
COMMENT ON COLUMN geo.entidad_poblacion.tipo IS
    'Literal de ENTIDADES.csv (seis valores: Municipio, Capital de municipio, Entidad singular, Entidad colectiva, Diseminado, Otras entidades). Copiado tal cual: el layout del código rompe en 349 filas medidas.';

-- ── 3. La capital de cada municipio ───────────────────────────────────────────
-- La FK en linea recibe el nombre `municipio_entidad_capital_id_fkey`, el mismo
-- que tiene en la BD de desarrollo. Con la columna ya creada, no hace nada.
ALTER TABLE geo.municipio
    ADD COLUMN IF NOT EXISTS entidad_capital_id integer REFERENCES geo.entidad_poblacion(id);

COMMENT ON COLUMN geo.municipio.entidad_capital_id IS
    'Entidad "Capital de municipio" de MUNICIPIOS.COD_INE_CAPITAL (Nomenclátor IGN). No asumir que es la entidad de código "<codigo_ine>00101": no lo es en general.';

-- ── 4. El nivel, catalogado e INACTIVO ────────────────────────────────────────
-- depth 5 (4 = mesa, 6 = barrio; `depth` es UNIQUE). Inactivo a proposito: las
-- entidades son puntos, no una particion poligonal del municipio, y no son un
-- escalon de drill del mapa. Sin objetivo de conflicto: cubre tanto la PK (key)
-- como el UNIQUE (depth).
INSERT INTO geo.nivel (key, depth, entity_type, label_sing, label_plur,
                       activo, tiene_geom, geom_source_id)
VALUES ('entidad', 5, 'entidad_poblacion', 'Entidad de población', 'Entidades de población',
        false, true, 'ign_cnig_nomenclator')
ON CONFLICT DO NOTHING;

-- ── 5. El comando, encolable ──────────────────────────────────────────────────
-- En paralelo con `worker.COMANDOS` (test_worker.py compara los dos lados).
-- `ops.job.comando` tiene FK contra esta tabla: sin la fila, el comando no puede
-- ni registrar su bitacora.
INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('ingest-nomenclator', 'Ingerir el Nomenclátor del IGN',
     'Entidades de población y toponimia; rellena poblacion y capital de geo.municipio.',
     'geo', '[]', true, 3600, false, 42)
ON CONFLICT (clave) DO NOTHING;
