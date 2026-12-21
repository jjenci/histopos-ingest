-- Sección censal como nivel geográfico real + mesa electoral como nivel solo-dato.
--
-- Las mesas electorales no tienen geometría propia: varias mesas comparten una
-- sección censal del INE. Por eso el nivel CON geometría que pinta el mapa es la
-- SECCIÓN CENSAL (código CUSEC = provincia(2)+municipio(3)+distrito(2)+sección(3)),
-- y la MESA queda como hoja de DATO por debajo (sin geom; se muestra en el panel).
--
-- Esta migración:
--   1. Añade `geo.nivel.tiene_geom` para distinguir niveles que el mapa pinta/drillea
--      de los niveles solo-dato (mesa).
--   2. Reordena el catálogo `geo.nivel`: libera depth=3 (aparca `barrio`, sigue inactivo)
--      e inserta `seccion` (depth=3, activo) como nuevo nivel HOJA del mapa. `mesa` (depth 4)
--      SIGUE inactivo: es solo-dato y se consulta desde el panel (Inspector) vía
--      /api/results?nivel=mesa al seleccionar una sección, NO es un nivel de drill del mapa
--      (no tiene geometría). Banda activa contigua: …provincia(1) ⊃ municipio(2) ⊃ sección(3).
--   3. Crea `geo.seccion_censal` (con geom nullable: una sección sin geometría de la vintage
--      cargada sigue admitiendo datos y sale como hueco en el mapa).
--   4. Enlaza `geo.mesa_electoral` con su sección vía FK `seccion_id`.

-- ── 1. Catálogo: columna `tiene_geom` ────────────────────────────────────────────
ALTER TABLE geo.nivel ADD COLUMN tiene_geom boolean NOT NULL DEFAULT true;
COMMENT ON COLUMN geo.nivel.tiene_geom IS
    'Si el nivel tiene geometría propia que el mapa pinta/drillea. Niveles solo-dato (mesa) = false.';

-- ── 2. Reordenar niveles: liberar depth=3, insertar sección, activar mesa ─────────
-- depth es UNIQUE: aparcamos barrio (inactivo, sin datos) fuera de la banda activa.
UPDATE geo.nivel SET depth = 6 WHERE key = 'barrio';

INSERT INTO geo.nivel (key, depth, entity_type, label_sing, label_plur, activo, tiene_geom) VALUES
    ('seccion', 3, 'seccion', 'Sección censal', 'Secciones censales', true, true);

-- Mesa NO se activa como nivel del mapa (no tiene geometría). Marca solo-dato por claridad;
-- se sirve por /api/results?nivel=mesa (desglose en el Inspector), no por la jerarquía.
UPDATE geo.nivel SET tiene_geom = false WHERE key = 'mesa';

-- ── 3. geo.seccion_censal (nivel con geometría) ───────────────────────────────────
CREATE TABLE geo.seccion_censal (
    id           serial      PRIMARY KEY,
    codigo_ine   char(10)    NOT NULL UNIQUE,           -- CUSEC = prov(2)+muni(3)+distrito(2)+sección(3)
    nombre       text,                                  -- "Distrito 01 Sección 002" o NULL
    municipio_id integer     NOT NULL REFERENCES geo.municipio(id),
    geom         geometry(MultiPolygon, 4326),          -- nullable: vintage mismatch ⇒ hueco, dato igual carga
    entity_id    uuid        UNIQUE REFERENCES entities(id),
    deleted_at   timestamptz,
    creado_en    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_seccion_municipio ON geo.seccion_censal (municipio_id);
CREATE INDEX gix_seccion_geom      ON geo.seccion_censal USING gist (geom);

CREATE TRIGGER trg_seccion_entity
    BEFORE INSERT ON geo.seccion_censal
    FOR EACH ROW EXECUTE FUNCTION entities_auto_register('seccion');

-- ── 4. Mesa → sección (FK real; se rellena en la ingesta) ─────────────────────────
ALTER TABLE geo.mesa_electoral ADD COLUMN seccion_id integer REFERENCES geo.seccion_censal(id);
CREATE INDEX ix_mesa_seccion ON geo.mesa_electoral (seccion_id);
