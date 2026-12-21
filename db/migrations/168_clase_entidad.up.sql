-- 168 · Clase de entidad (fase 3 de la generalización).
--
-- POR QUÉ. Una entidad de geo.entidad solo tiene un `tipo` grueso (territorio, asentamiento,
-- agrupación). Qué clase de unidad es (el mundo, una región de la ONU, un país, una división,
-- una sección, una circunscripción, una mesa, una polity histórica) solo se deduce de
-- `origen_modelo`, una columna de transición que nombra la tabla del modelo viejo de la que
-- salió la fila (ING-29). Quien necesita saberlo (la app, por nivel textual o por prefijo
-- de código) lo adivina. Aquí la clase pasa a ser un dato de la entidad, con vocabulario.
--
-- QUÉ AÑADE.
--   geo.clase_entidad          el vocabulario: clase, nombre y orden.
--   geo.clase_por_origen(o, t) la clase que corresponde a un (origen_modelo, tipo).
--   geo.entidad.clase          la columna, con FK al vocabulario y CHECK de no nula.
--   trg_entidad_clase          la rellena en toda alta (los sincronizar_*, la gestión, los
--                              cargadores) y en toda fila que se toque sin ella, y la recalcula
--                              si cambian el origen o el tipo.
--
-- LA CORRESPONDENCIA (BD del PC, 2026-11-10, 1.266.922 filas; las 17 parejas distintas):
--   world.admin_area · territorio           947.432  division
--   geo.municipio · territorio                8.132  division
--   geo.provincia · territorio                   52  division
--   geo.comunidad_autonoma · territorio          20  division
--   indicadores.observacion · territorio          2  division (Cerdedo y Cotobade, municipios
--                                                    extintos que solo nombraban los datos, 082)
--   geo.seccion_censal · territorio          36.446  unidad_estadistica
--   geo.mesa_electoral · territorio          87.478  mesa
--   world.country · territorio                  249  pais
--   world.subregion · agrupacion                 23  region_estadistica
--   world.region · agrupacion                     6  region_estadistica
--   indicadores.nivel_mundo · territorio          1  mundo
--   hist.polity · territorio                  1.300  polity
--   hist.polity · agrupacion                     39  polity (alianzas y organizaciones: OTAN,
--                                                    ONU, Pacto de Varsovia, Liga Hanseática;
--                                                    viven en hist.polity como las demás)
--   geo.entidad_poblacion · asentamiento    145.818  asentamiento
--   wikidata_asentamientos · asentamiento    12.872  asentamiento
--   ohm_openhistoricalmap · asentamiento     16.721  asentamiento
--   pleiades_places · asentamiento           10.331  asentamiento
-- Y dos orígenes que el código crea aunque hoy no haya filas: elections.circunscripcion
-- (elecciones_load, circunscripcion) y geo.nacion (081, una nación sin país: pais).
-- Sin origen conocido (lo creado ya en el modelo único: la gestión de territorios, 132, o un
-- origen nuevo), decide el tipo: asentamiento, region_estadistica o division. La gestión
-- cambia después el origen de lo que da de alta en el mapa (a world.country o a
-- geo.comunidad_autonoma/provincia/municipio, 132): por eso el trigger también salta con
-- UPDATE, como el de la 082.
--
-- EL RELLENO VA FUERA. golang-migrate manda el fichero en un solo mensaje y Postgres lo
-- ejecuta como una transacción implícita: el ACCESS EXCLUSIVE del ADD COLUMN se retiene
-- hasta el COMMIT. Medido en una copia de geo.entidad (1.266.922 filas, 7 índices, dos de
-- ellos GIN de trigramas) en el contenedor del PC: el UPDATE de todas las filas tarda 229 s,
-- así que con el relleno dentro la web no podría leer geo.entidad durante casi 4 minutos.
-- Partir en lotes dentro de la misma transacción no suelta nada. Por eso esta migración solo
-- cambia el esquema (ensayada en la BD del PC: 0,24 s de ACCESS EXCLUSIVE) y deja las
-- restricciones NOT VALID; el relleno lo hace `datamaps_ingest.cli entidad-clase` en lotes de
-- 100.000 ids con COMMIT por lote (solo locks de fila: la web sigue leyendo y dando de alta)
-- y termina con los VALIDATE (SHARE UPDATE EXCLUSIVE, que no bloquea lecturas ni
-- escrituras). Mientras tanto el trigger rellena toda fila que se dé de alta o se toque, así
-- que nadie tropieza con el CHECK; el CHECK guarda lo que se salte el trigger (una
-- restauración con los triggers apagados).
-- Una tabla que cabe en un lote (el baseline vacío, una BD de tests) se rellena y se valida
-- aquí mismo: `migrate up` la deja completa sin el comando.
--
-- ORDEN. Primero lo que no toca geo.entidad (vocabulario, funciones, GRANT), para que el
-- ACCESS EXCLUSIVE dure lo mínimo; luego la columna sin defecto (solo catálogo, no
-- reescribe), el trigger antes que las restricciones (lo que entre después del COMMIT ya
-- trae su clase) y la FK y el CHECK NOT VALID (no recorren la tabla).
--
-- No lee datos de la ingesta para decidir nada: pasa sobre el baseline vacío
-- (db/baseline/README.md).

-- ── 1. El vocabulario ───────────────────────────────────────────────────────────────
CREATE TABLE geo.clase_entidad (
    clase   text PRIMARY KEY CHECK (clase ~ '^[a-z_]+$'),
    nombre  text NOT NULL CHECK (btrim(nombre) <> ''),
    orden   smallint NOT NULL UNIQUE
);

COMMENT ON TABLE geo.clase_entidad IS
    'Clases de entidad (168): qué clase de unidad es cada fila de geo.entidad, más fina que '
    'su tipo. La de cada entidad, en geo.entidad.clase.';
COMMENT ON COLUMN geo.clase_entidad.orden IS
    'Orden en que se ofrece (de lo más amplio a lo más concreto; las históricas al final).';

INSERT INTO geo.clase_entidad (clase, nombre, orden) VALUES
    ('mundo',              'Mundo',                       10),
    ('region_estadistica', 'Región estadística',          20),
    ('pais',               'País',                        30),
    ('division',           'División administrativa',     40),
    ('unidad_estadistica', 'Unidad estadística',          50),
    ('circunscripcion',    'Circunscripción electoral',   60),
    ('mesa',               'Mesa electoral',              70),
    ('asentamiento',       'Asentamiento',                80),
    ('polity',             'Entidad política histórica',  90)
ON CONFLICT (clase) DO NOTHING;

-- ── 2. La correspondencia ───────────────────────────────────────────────────────────
-- Total: para cualquier tipo válido devuelve una clase. Los orígenes con clase propia van
-- por nombre; el resto, por el tipo (ver la cabecera).
CREATE FUNCTION geo.clase_por_origen(p_origen text, p_tipo text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE
        WHEN p_tipo = 'asentamiento' THEN 'asentamiento'
        WHEN p_origen = 'indicadores.nivel_mundo' THEN 'mundo'
        WHEN p_origen IN ('world.region', 'world.subregion') THEN 'region_estadistica'
        WHEN p_origen IN ('world.country', 'geo.nacion') THEN 'pais'
        WHEN p_origen IN ('world.admin_area', 'geo.comunidad_autonoma', 'geo.provincia',
                          'geo.municipio', 'indicadores.observacion') THEN 'division'
        WHEN p_origen = 'geo.seccion_censal' THEN 'unidad_estadistica'
        WHEN p_origen = 'elections.circunscripcion' THEN 'circunscripcion'
        WHEN p_origen = 'geo.mesa_electoral' THEN 'mesa'
        WHEN p_origen = 'hist.polity' THEN 'polity'
        WHEN p_tipo = 'agrupacion' THEN 'region_estadistica'
        WHEN p_tipo = 'territorio' THEN 'division'
    END
$$;

COMMENT ON FUNCTION geo.clase_por_origen(text, text) IS
    'Clase de una entidad por su origen_modelo y su tipo (168): la usan el relleno '
    '(entidad-clase) y el trigger de alta. Sin origen conocido decide el tipo '
    '(asentamiento, region_estadistica, division). NULL solo con un tipo que geo.entidad no '
    'admite.';
-- ── 3. El trigger (la función) ──────────────────────────────────────────────────────
-- Si la fila llega sin clase (un alta, o una fila de antes del relleno que alguien toca),
-- la pone; si cambian el origen o el tipo y la sentencia no fija también la clase, la
-- recalcula.
CREATE FUNCTION geo.entidad_rellenar_clase() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.clase IS NULL
       OR (TG_OP = 'UPDATE'
           AND NEW.clase IS NOT DISTINCT FROM OLD.clase
           AND (NEW.origen_modelo IS DISTINCT FROM OLD.origen_modelo
                OR NEW.tipo IS DISTINCT FROM OLD.tipo)) THEN
        NEW.clase := geo.clase_por_origen(NEW.origen_modelo, NEW.tipo);
    END IF;
    RETURN NEW;
END $$;

-- ── 4. Permisos de la web (148) ─────────────────────────────────────────────────────
-- La columna nueva la cubre el SELECT de tabla que app_web ya tiene sobre geo.entidad; el
-- vocabulario, explícito (las DEFAULT PRIVILEGES de la 148 valen solo si migra el mismo rol).
GRANT SELECT ON geo.clase_entidad TO app_web;

-- ── 5. La columna y su trigger ──────────────────────────────────────────────────────
-- Desde aquí, ACCESS EXCLUSIVE sobre geo.entidad hasta el COMMIT: solo sentencias de
-- catálogo. Sin defecto, el ADD COLUMN no reescribe la tabla.
ALTER TABLE geo.entidad ADD COLUMN clase text;

COMMENT ON COLUMN geo.entidad.clase IS
    'Clase de unidad (geo.clase_entidad, 168): mundo, región estadística, país, división, '
    'unidad estadística, circunscripción, mesa, asentamiento o polity. La rellena '
    'trg_entidad_clase desde origen_modelo y tipo si la fila no la trae.';

CREATE TRIGGER trg_entidad_clase
    BEFORE INSERT OR UPDATE ON geo.entidad
    FOR EACH ROW EXECUTE FUNCTION geo.entidad_rellenar_clase();

-- ── 6. FK y no nula, sin recorrer la tabla ──────────────────────────────────────────
-- NOT VALID: valen ya para toda fila nueva o tocada; las de antes las comprueba el VALIDATE
-- del final del relleno.
ALTER TABLE geo.entidad
    ADD CONSTRAINT entidad_clase_fkey FOREIGN KEY (clase)
        REFERENCES geo.clase_entidad (clase) NOT VALID;
ALTER TABLE geo.entidad
    ADD CONSTRAINT entidad_clase_no_nula CHECK (clase IS NOT NULL) NOT VALID;

-- ── 7. Si cabe en un lote, aquí mismo ───────────────────────────────────────────────
-- El mismo lote que `entidad-clase` (100.000). Contar hasta 100.001 filas sin clase lee como
-- mucho esas: en una tabla grande no recorre nada más.
DO $$
BEGIN
    IF (SELECT count(*) FROM (SELECT 1 FROM geo.entidad WHERE clase IS NULL LIMIT 100001) x)
       <= 100000 THEN
        UPDATE geo.entidad
           SET clase = geo.clase_por_origen(origen_modelo, tipo)
         WHERE clase IS NULL;
        ALTER TABLE geo.entidad VALIDATE CONSTRAINT entidad_clase_fkey;
        ALTER TABLE geo.entidad VALIDATE CONSTRAINT entidad_clase_no_nula;
    END IF;
END $$;
