-- Jerarquía de ubicaciones de 7 niveles, reflejada en la BD.
--
-- Hasta ahora el catálogo `geo.nivel` (mig. 022) solo tenía ccaa/provincia/municipio,
-- y "España" vivía como un agregado sintético ("ES") sin entidad propia. Esta migración:
--   1. Hace de NACIÓN un nivel real: tabla `geo.nacion` + España (geom = unión de CCAA)
--      + aristas belongs_to ccaa→nación. Pasa a ser el nivel raíz de la jerarquía.
--   2. Deja preparado (scaffolding, sin datos) el resto de la escalera de 7 niveles:
--      supranacional (OTAN/ONU/UE…) por encima de nación, y barrio + mesa electoral por
--      debajo de municipio. Tablas vacías + entity_types + filas de catálogo.
--   3. Añade `geo.nivel.activo`: solo los niveles con datos se exponen al frontend
--      (`getNiveles` filtra por `activo`), para no ofrecer drills a niveles vacíos.
--
-- El grafo `entities`/`relationships` (mig. 008) y el resolver de jerarquía del cliente
-- ya son genéricos: al añadir filas/aristas, drill, frontera y agregación los heredan.

-- ── 1. Catálogo de niveles: columna `activo` + las 4 filas nuevas ────────────────
ALTER TABLE geo.nivel ADD COLUMN activo boolean NOT NULL DEFAULT true;

COMMENT ON COLUMN geo.nivel.activo IS
    'Si el nivel tiene datos y se expone al frontend. Niveles scaffolding = false hasta cargar datos.';

-- depth crece hacia el detalle: supranacional(-2) ⊃ nación(-1) ⊃ ccaa(0) ⊃ provincia(1)
-- ⊃ municipio(2) ⊃ barrio(3) ⊃ mesa(4).
INSERT INTO geo.nivel (key, depth, entity_type, label_sing, label_plur, activo) VALUES
    ('supranacional', -2, 'supranacional', 'Organización supranacional', 'Organizaciones supranacionales', false),
    ('nacion',        -1, 'nacion',        'País',                       'Países',                          true),
    ('barrio',         3, 'barrio',        'Barrio',                     'Barrios',                         false),
    ('mesa',           4, 'mesa',          'Mesa electoral',             'Mesas electorales',               false);

-- ── 2. NACIÓN como nivel real ────────────────────────────────────────────────────
CREATE TABLE geo.nacion (
    id          smallserial PRIMARY KEY,
    codigo_iso  char(2)     NOT NULL UNIQUE,            -- ISO 3166-1 alpha-2: ES, FR, US…
    nombre      text        NOT NULL,
    geom        geometry(MultiPolygon, 4326),           -- puede no tener geom (scaffolding)
    entity_id   uuid        UNIQUE REFERENCES entities(id),
    deleted_at  timestamptz,
    creado_en   timestamptz NOT NULL DEFAULT now()
);

CREATE TRIGGER trg_nacion_entity
    BEFORE INSERT ON geo.nacion
    FOR EACH ROW EXECUTE FUNCTION entities_auto_register('nacion');

-- España: geom = unión disuelta de las CCAA (contorno nacional). El trigger crea su
-- entidad automáticamente.
INSERT INTO geo.nacion (codigo_iso, nombre, geom)
SELECT 'ES', 'España',
       ST_Multi(ST_Union(ca.geom))::geometry(MultiPolygon, 4326)
FROM geo.comunidad_autonoma ca
WHERE ca.deleted_at IS NULL;

-- Aristas de pertenencia: cada CCAA → España.
INSERT INTO relationships (from_entity_id, to_entity_id, rel_type, valid_from)
SELECT ca.entity_id, n.entity_id, 'belongs_to', '1978-12-06'
FROM geo.comunidad_autonoma ca
CROSS JOIN (SELECT entity_id FROM geo.nacion WHERE trim(codigo_iso) = 'ES') n
WHERE ca.deleted_at IS NULL;

-- ── 3. Scaffolding (tablas vacías) para supranacional / barrio / mesa ────────────
CREATE TABLE geo.supranacional (
    id          smallserial PRIMARY KEY,
    codigo      text        NOT NULL UNIQUE,            -- OTAN, ONU, UE…
    nombre      text        NOT NULL,
    geom        geometry(MultiPolygon, 4326),
    entity_id   uuid        UNIQUE REFERENCES entities(id),
    deleted_at  timestamptz,
    creado_en   timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER trg_supranacional_entity
    BEFORE INSERT ON geo.supranacional
    FOR EACH ROW EXECUTE FUNCTION entities_auto_register('supranacional');

CREATE TABLE geo.barrio (
    id           serial      PRIMARY KEY,
    codigo_ine   text        NOT NULL UNIQUE,           -- municipio(5) + distrito/barrio
    nombre       text        NOT NULL,
    municipio_id integer     NOT NULL REFERENCES geo.municipio(id),
    geom         geometry(MultiPolygon, 4326),
    entity_id    uuid        UNIQUE REFERENCES entities(id),
    deleted_at   timestamptz,
    creado_en    timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER trg_barrio_entity
    BEFORE INSERT ON geo.barrio
    FOR EACH ROW EXECUTE FUNCTION entities_auto_register('barrio');

CREATE TABLE geo.mesa_electoral (
    id             serial      PRIMARY KEY,
    codigo_ine     text        NOT NULL UNIQUE,         -- municipio + distrito + sección + mesa
    nombre         text,
    municipio_id   integer     NOT NULL REFERENCES geo.municipio(id),
    barrio_id      integer     REFERENCES geo.barrio(id),
    seccion_censal text,
    entity_id      uuid        UNIQUE REFERENCES entities(id),
    deleted_at     timestamptz,
    creado_en      timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER trg_mesa_entity
    BEFORE INSERT ON geo.mesa_electoral
    FOR EACH ROW EXECUTE FUNCTION entities_auto_register('mesa');
