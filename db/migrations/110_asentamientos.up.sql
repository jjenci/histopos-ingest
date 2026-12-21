-- Asentamientos: el mapa por puntos, de punta a punta (110).
--
-- Tres partes que se aplican juntas, en este orden:
--   1. MODELO   atributos del punto, nombres con vigencia y referencia canonica.
--   2. MAPA     la matview que lee /api/asentamientos y su refresco.
--   3. FUENTES  Wikidata, Pleiades y OHM en raw.raw_sources, y el comando de la cola.
--
-- Iban en tres migraciones (110-112) y se funden en una para no pasar de la 110: la
-- 111 es `111_ohm_ids_canonicos` (rama feat/ohm-ids-canonicos), que tiene su propio
-- orden de despliegue, y golang-migrate no aplica nunca una version inferior a la de
-- la BD. Ninguna de las tres partes depende de esa 111.


-- ════════════════════════════════════════════════════════════════════════════
-- PARTE MODELO
-- ════════════════════════════════════════════════════════════════════════════

-- Asentamientos como sujeto del mapa: atributos, nombres con vigencia y codigo
-- canonico (110).
--
-- POR QUE. El mapa solo pinta poligonos. La 080 ya admite `tipo = 'asentamiento'`
-- en `geo.entidad` y `POINT` en `geo.entidad_frontera`, y la 081 volco ahi el
-- Nomenclator del IGN, pero faltan tres cosas para poder pintar puntos y moverlos
-- en el tiempo:
--
--   · un sitio donde guardar lo que un punto necesita y un poligono no: de que
--     clase es, cuanta gente tiene (para decidir a que zoom aparece) y si se
--     dibuja o no. El NGMEP repite el mismo lugar en varias filas (Madrid es
--     «Municipio», «Entidad singular» y «Capital de municipio»): pintarlas todas
--     pone tres puntos encima;
--   · los nombres con vigencia. `geo.entidad.nombre` es uno; una ciudad historica
--     cambia de nombre (Bizancio, Constantinopla, Estambul);
--   · un codigo que identifique al asentamiento venga de la fuente que venga, que
--     es lo que la app usa como clave y lo que `indicadores.observacion` usara
--     para colgarle un dato propio.
--
-- QUE HACE.
--   1. `geo.asentamiento`: una fila por entidad de tipo asentamiento, con su
--      clase, poblacion de referencia, si es dibujable y la vigencia cierta.
--   2. `geo.entidad_nombre`: nombres con idioma, vigencia y fuente.
--   3. Esquema de codigo `asentamiento` en `geo.entidad_codigo`: la referencia del
--      lugar en la forma `<esquema>:<codigo>` de la 110 (`ine_entidad_poblacion:
--      28079000101`, `wikidata:Q2807`, `pleiades:423025`, `ohm_node:123`), donde el
--      prefijo es un esquema real de esta misma tabla. Es INMUTABLE: no se reescribe
--      aunque luego aparezca un identificador mejor, para no dejar observaciones
--      huerfanas.
--   4. `indicadores.nivel_esquema` aprende el nivel `asentamiento`.
--
-- Es idempotente: la base de desarrollo puede haberla recibido a mano antes de
-- que `migrate` la registre.

CREATE TABLE IF NOT EXISTS geo.asentamiento (
    entidad_id      bigint PRIMARY KEY REFERENCES geo.entidad(id) ON DELETE CASCADE,
    clase           text NOT NULL
        CONSTRAINT asentamiento_clase_check CHECK (clase IN (
            'capital_estado', 'ciudad', 'ciudad_historica', 'capital_municipio',
            'nucleo', 'diseminado', 'agrupacion', 'yacimiento')),
    poblacion_ref   integer CONSTRAINT asentamiento_poblacion_check CHECK (poblacion_ref >= 0),
    -- Anyo al que corresponde `poblacion_ref`; NULL = la vigente de la fuente.
    poblacion_anyo  smallint,
    dibujable       boolean NOT NULL DEFAULT true,
    -- Tramo en que la existencia es segura. `geo.entidad.vigencia` guarda el
    -- posible; aqui va el cierto y la precision con que se conoce.
    vigencia_cierta daterange,
    certeza         text,
    -- Fuente de la que salen `geo.entidad.vigencia` y la vigencia cierta. Una
    -- fuente con más autoridad sobre las fechas (Pleiades para la Antigüedad) las
    -- sustituye; una con menos no las toca. NULL = ninguna fecha conocida.
    fuente_fechas   text,
    fuente_id       text NOT NULL,
    actualizado_en  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_asentamiento_dibujable
    ON geo.asentamiento (entidad_id) WHERE dibujable;

COMMENT ON TABLE geo.asentamiento IS
    'Atributos de las entidades de tipo asentamiento que el mapa de puntos necesita: '
    'clase, poblacion de referencia (decide a que zoom aparece), si se dibuja y la '
    'vigencia cierta. La existencia posible vive en geo.entidad.vigencia.';
COMMENT ON COLUMN geo.asentamiento.dibujable IS
    'false = el lugar ya esta representado por otra fila (el NGMEP repite cada lugar '
    'como municipio, entidad singular y nucleo) o es una agrupacion sin punto propio.';

CREATE TABLE IF NOT EXISTS geo.entidad_nombre (
    id         bigserial PRIMARY KEY,
    entidad_id bigint NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    nombre     text NOT NULL CONSTRAINT entidad_nombre_no_vacio CHECK (btrim(nombre) <> ''),
    lang       text,
    primario   boolean NOT NULL DEFAULT false,
    vigencia   daterange NOT NULL DEFAULT '(,)'
        CONSTRAINT entidad_nombre_vigencia_no_vacia CHECK (NOT isempty(vigencia)),
    fuente_id  text NOT NULL,
    -- NULLS NOT DISTINCT: un nombre sin idioma es UN valor; sin esto, recargar la
    -- misma fuente duplicaba todos los nombres sin `lang`.
    CONSTRAINT entidad_nombre_unico UNIQUE NULLS NOT DISTINCT (entidad_id, nombre, lang, fuente_id, vigencia)
);
CREATE INDEX IF NOT EXISTS ix_entidad_nombre_entidad ON geo.entidad_nombre (entidad_id);
CREATE INDEX IF NOT EXISTS ix_entidad_nombre_vigencia ON geo.entidad_nombre USING gist (vigencia);
-- Ojo con el nombre: `ix_entidad_nombre_trgm` ya es de `geo.entidad`, y con
-- IF NOT EXISTS el choque se saltaba en silencio y la tabla se quedaba sin indice.
CREATE INDEX IF NOT EXISTS ix_entidad_nombre_nombre_trgm
    ON geo.entidad_nombre USING gin (geo.plegar(nombre) gin_trgm_ops);

COMMENT ON TABLE geo.entidad_nombre IS
    'Nombres de una entidad con idioma, vigencia y fuente. geo.entidad.nombre sigue '
    'siendo el nombre por defecto; esta tabla permite rotular con el nombre que el '
    'lugar tenia en la fecha del mapa.';

-- Atributos de lo que ya esta cargado (Nomenclator del IGN).
--
-- Se dibujan las HOJAS del nomenclator: nucleos (capital o no) y diseminados. Una
-- «Entidad singular» solo se dibuja si no tiene ninguna hoja debajo (comparten los
-- nueve primeros digitos del codigo); «Municipio» y «Entidad colectiva» nunca,
-- porque son agrupaciones cuyo punto repite el de una hoja.
CREATE OR REPLACE FUNCTION geo.sincronizar_asentamientos_ign()
 RETURNS integer
 LANGUAGE plpgsql
AS $function$
DECLARE
    n integer;
BEGIN
    WITH hojas AS (
        SELECT left(codigo_ine, 9) AS p9
          FROM geo.entidad_poblacion
         WHERE tipo IN ('Capital de municipio', 'Otras entidades', 'Diseminado')
         GROUP BY 1
    ), src AS (
        SELECT e.id AS entidad_id,
               CASE ep.tipo
                   WHEN 'Capital de municipio' THEN 'capital_municipio'
                   WHEN 'Otras entidades'      THEN 'nucleo'
                   WHEN 'Entidad singular'     THEN 'nucleo'
                   WHEN 'Diseminado'           THEN 'diseminado'
                   ELSE 'agrupacion'
               END AS clase,
               ep.poblacion,
               (ep.tipo IN ('Capital de municipio', 'Otras entidades', 'Diseminado')
                OR (ep.tipo = 'Entidad singular' AND h.p9 IS NULL)) AS dibujable
          FROM geo.entidad_poblacion ep
          JOIN geo.entidad e
            ON e.origen_modelo = 'geo.entidad_poblacion' AND e.codigo_legacy = ep.id::text
          LEFT JOIN hojas h ON h.p9 = left(ep.codigo_ine, 9)
    )
    INSERT INTO geo.asentamiento AS a (entidad_id, clase, poblacion_ref, dibujable, fuente_id)
    SELECT entidad_id, clase, poblacion, dibujable, 'ign_cnig_nomenclator' FROM src
    ON CONFLICT (entidad_id) DO UPDATE
       SET clase = EXCLUDED.clase,
           poblacion_ref = EXCLUDED.poblacion_ref,
           dibujable = EXCLUDED.dibujable,
           actualizado_en = now()
     WHERE a.fuente_id = 'ign_cnig_nomenclator'
       AND (a.clase, a.poblacion_ref, a.dibujable)
           IS DISTINCT FROM (EXCLUDED.clase, EXCLUDED.poblacion_ref, EXCLUDED.dibujable);
    GET DIAGNOSTICS n = ROW_COUNT;

    -- Codigo canonico de los que aun no lo tienen.
    INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
    SELECT c.entidad_id, 'asentamiento', 'ine_entidad_poblacion:' || c.codigo, false
      FROM geo.entidad_codigo c
     WHERE c.esquema = 'ine_entidad_poblacion'
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_codigo k
                        WHERE k.entidad_id = c.entidad_id AND k.esquema = 'asentamiento');
    RETURN n;
END;
$function$;

COMMENT ON FUNCTION geo.sincronizar_asentamientos_ign() IS
    'Deriva geo.asentamiento y el codigo canonico de los asentamientos del Nomenclator '
    'del IGN ya volcados en geo.entidad. Idempotente; devuelve las filas tocadas.';

SELECT geo.sincronizar_asentamientos_ign();
ANALYZE geo.asentamiento;

INSERT INTO indicadores.nivel_esquema (nivel, esquema, prioridad, nota)
VALUES ('asentamiento', 'asentamiento', 45,
        'referencia <esquema>:<codigo> (ine_entidad_poblacion:…, wikidata:Q…, pleiades:…, ohm_node:…)')
ON CONFLICT (nivel) DO NOTHING;

DO $$
DECLARE n int; m int;
BEGIN
    -- Todo asentamiento volcado desde el nomenclator tiene atributos y codigo.
    SELECT count(*) INTO n FROM geo.entidad e
     WHERE e.origen_modelo = 'geo.entidad_poblacion'
       AND NOT EXISTS (SELECT 1 FROM geo.asentamiento a WHERE a.entidad_id = e.id);
    ASSERT n = 0, format('%s asentamientos del nomenclator sin fila en geo.asentamiento', n);

    SELECT count(*) INTO n FROM geo.asentamiento a
     WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_codigo k
                        WHERE k.entidad_id = a.entidad_id AND k.esquema = 'asentamiento');
    ASSERT n = 0, format('%s asentamientos sin codigo canonico', n);

    -- Ningun municipio se queda sin punto dibujable: su capital es una hoja.
    SELECT count(*), count(*) FILTER (WHERE a.dibujable) INTO n, m
      FROM geo.municipio mu
      JOIN geo.entidad e ON e.origen_modelo = 'geo.entidad_poblacion'
                        AND e.codigo_legacy = mu.entidad_capital_id::text
      JOIN geo.asentamiento a ON a.entidad_id = e.id;
    ASSERT n = m, format('%s capitales de municipio no dibujables', n - m);
END $$;

-- ════════════════════════════════════════════════════════════════════════════
-- PARTE MAPA
-- ════════════════════════════════════════════════════════════════════════════

-- Lo que el mapa de puntos lee: una fila por asentamiento dibujable, ya resuelta (110).
--
-- POR QUE. Servir un punto exige juntar la entidad, su codigo canonico, sus
-- atributos, el mejor de sus puntos (cada fuente guarda el suyo en
-- `geo.entidad_frontera`) y los codigos de los territorios que lo contienen. Son
-- cinco joins sobre cientos de miles de filas en cada movimiento del mapa. La app
-- no sirve tiles: pide GeoJSON por encuadre, asi que la consulta caliente tiene
-- que ser un recorrido de indice sobre una sola relacion, igual que hacen
-- `indicadores.catalogo_*` y `hist.cobertura_anual`.
--
-- QUE HACE.
--   1. `geo.rango_asentamiento(clase, poblacion)`: el zoom minimo al que aparece
--      un punto. Es lo que adelgaza el mapa en lugar del clustering: un cluster
--      no tiene valor de indicador y la app colorea cada punto con el dato activo.
--   2. `geo.asentamiento_mapa`: la matview. `a_municipio`, `a_provincia`,
--      `a_ccaa` y `a_pais` son los codigos con que la app identifica a los
--      poligonos que contienen al punto; por ellos hereda el color cuando el
--      asentamiento no tiene dato propio.
--   3. `geo.refrescar_asentamientos()`: resincroniza lo derivado del nomenclator
--      y refresca la matview. La ingesta la llama al terminar.
--
-- La precedencia entre fuentes para la POSICION es IGN > Wikidata > OHM >
-- Pleiades > Reba: la mas precisa para el lugar actual primero. Ninguna fuente
-- pisa a otra en `geo.entidad_frontera`; se elige aqui.

CREATE OR REPLACE FUNCTION geo.rango_asentamiento(clase text, poblacion integer)
 RETURNS smallint
 LANGUAGE sql
 IMMUTABLE PARALLEL SAFE
AS $function$
    SELECT (CASE
        WHEN poblacion >= 5000000 THEN 1
        WHEN poblacion >= 1000000 OR clase = 'capital_estado' THEN 2
        WHEN poblacion >= 500000 THEN 3
        WHEN poblacion >= 100000 THEN 4
        -- Una ciudad antigua casi nunca tiene población conocida: sin esto solo se
        -- veria acercandose a una provincia, y el mapa del Mediterraneo en el 100 a. C.
        -- saldria vacio a la escala en que se mira.
        WHEN poblacion >= 50000 OR clase = 'ciudad_historica' THEN 5
        WHEN poblacion >= 10000 OR clase = 'ciudad' THEN 6
        WHEN poblacion >= 5000 OR clase = 'yacimiento' THEN 7
        WHEN poblacion >= 1000 THEN 8
        WHEN clase = 'capital_municipio' THEN 9
        WHEN poblacion >= 250 THEN 10
        WHEN poblacion >= 100 THEN 11
        WHEN poblacion >= 25 THEN 12
        ELSE 13
    END)::smallint
$function$;

COMMENT ON FUNCTION geo.rango_asentamiento(text, integer) IS
    'Zoom minimo del mapa al que se dibuja un asentamiento, por clase y poblacion.';

DROP MATERIALIZED VIEW IF EXISTS geo.asentamiento_mapa;
CREATE MATERIALIZED VIEW geo.asentamiento_mapa AS
WITH punto AS (
    SELECT DISTINCT ON (f.entidad_id)
           f.entidad_id, f.geom, f.fuente_id
      FROM geo.asentamiento a
      JOIN geo.entidad_frontera f ON f.entidad_id = a.entidad_id
     WHERE a.dibujable AND geometrytype(f.geom) = 'POINT'
     ORDER BY f.entidad_id,
              CASE f.fuente_id
                  WHEN 'ign_cnig_nomenclator'   THEN 1
                  WHEN 'wikidata_asentamientos' THEN 2
                  WHEN 'ohm_openhistoricalmap'  THEN 3
                  WHEN 'openhistoricalmap'      THEN 3
                  WHEN 'pleiades_places'        THEN 4
                  ELSE 9
              END,
              upper_inf(f.vigencia) DESC, f.id
), fuentes AS (
    SELECT f.entidad_id, array_agg(DISTINCT f.fuente_id ORDER BY f.fuente_id) AS fuentes
      FROM geo.asentamiento a
      JOIN geo.entidad_frontera f ON f.entidad_id = a.entidad_id
     WHERE a.dibujable AND geometrytype(f.geom) = 'POINT'
     GROUP BY f.entidad_id
), municipio AS (
    SELECT DISTINCT ON (j.hijo_id) j.hijo_id AS entidad_id, btrim(c.codigo) AS codigo
      FROM geo.entidad_jerarquia j
      JOIN geo.entidad_codigo c ON c.entidad_id = j.padre_id AND c.esquema = 'ine_municipio'
     WHERE j.tipo = 'contiene'
     ORDER BY j.hijo_id, upper_inf(j.vigencia) DESC, upper_inf(c.vigencia) DESC, j.id
), pais AS (
    SELECT DISTINCT ON (j.hijo_id) j.hijo_id AS entidad_id, btrim(c.codigo) AS codigo
      FROM geo.entidad_jerarquia j
      JOIN geo.entidad_codigo c ON c.entidad_id = j.padre_id AND c.esquema = 'iso_3166_1_alpha3'
     WHERE j.tipo = 'contiene'
     ORDER BY j.hijo_id, upper_inf(j.vigencia) DESC, upper_inf(c.vigencia) DESC, j.id
), codigo AS (
    SELECT DISTINCT ON (k.entidad_id) k.entidad_id, k.codigo
      FROM geo.entidad_codigo k
     WHERE k.esquema = 'asentamiento'
     ORDER BY k.entidad_id, upper_inf(k.vigencia) DESC, k.codigo
)
SELECT e.id                                         AS entidad_id,
       k.codigo,
       e.nombre,
       p.geom::geometry(Point, 4326)                AS geom,
       e.vigencia,
       -- Sin fecha de fundación la vigencia empieza en -infinito y casaría con todos
       -- los años: la app no los pinta en mapas antiguos (ver getAsentamientos).
       NOT lower_inf(e.vigencia)                    AS inicio_conocido,
       a.vigencia_cierta,
       a.certeza,
       a.clase,
       a.poblacion_ref,
       geo.rango_asentamiento(a.clase, a.poblacion_ref) AS rango,
       mu.codigo                                    AS a_municipio,
       btrim(pr.codigo_ine)                         AS a_provincia,
       btrim(ca.codigo)                             AS a_ccaa,
       COALESCE(pa.codigo, CASE WHEN mu.codigo IS NOT NULL THEN 'ESP' END) AS a_pais,
       p.fuente_id,
       fu.fuentes
  FROM geo.asentamiento a
  JOIN geo.entidad e   ON e.id = a.entidad_id AND e.tipo = 'asentamiento'
  JOIN codigo k        ON k.entidad_id = e.id
  JOIN punto p         ON p.entidad_id = e.id
  JOIN fuentes fu      ON fu.entidad_id = e.id
  LEFT JOIN municipio mu ON mu.entidad_id = e.id
  LEFT JOIN geo.municipio m ON btrim(m.codigo_ine) = mu.codigo AND m.deleted_at IS NULL
  LEFT JOIN geo.provincia pr ON pr.id = m.provincia_id
  LEFT JOIN geo.comunidad_autonoma ca ON ca.id = pr.ca_id
  LEFT JOIN pais pa    ON pa.entidad_id = e.id
 WHERE a.dibujable;

-- Unico: exigido por REFRESH ... CONCURRENTLY.
CREATE UNIQUE INDEX asentamiento_mapa_pk ON geo.asentamiento_mapa (entidad_id);
CREATE UNIQUE INDEX asentamiento_mapa_codigo ON geo.asentamiento_mapa (codigo);
CREATE INDEX asentamiento_mapa_geom ON geo.asentamiento_mapa USING gist (geom);
CREATE INDEX asentamiento_mapa_vigencia ON geo.asentamiento_mapa USING gist (vigencia);
CREATE INDEX asentamiento_mapa_rango ON geo.asentamiento_mapa (rango, poblacion_ref DESC NULLS LAST);
ANALYZE geo.asentamiento_mapa;

COMMENT ON MATERIALIZED VIEW geo.asentamiento_mapa IS
    'Una fila por asentamiento dibujable, con su punto elegido entre fuentes, el zoom '
    'minimo al que aparece (rango) y los codigos de los territorios que lo contienen. '
    'Es lo unico que lee /api/asentamientos. Se refresca con geo.refrescar_asentamientos().';

CREATE OR REPLACE FUNCTION geo.refrescar_asentamientos(concurrente boolean DEFAULT true)
 RETURNS integer
 LANGUAGE plpgsql
AS $function$
DECLARE
    modo text := CASE WHEN concurrente THEN 'CONCURRENTLY' ELSE '' END;
    n integer;
BEGIN
    PERFORM geo.sincronizar_asentamientos_ign();
    EXECUTE format('REFRESH MATERIALIZED VIEW %s geo.asentamiento_mapa', modo);
    -- `REFRESH` no recalcula estadisticas y el autovacuum no entra en las matviews.
    ANALYZE geo.asentamiento_mapa;
    SELECT count(*) INTO n FROM geo.asentamiento_mapa;
    RETURN n;
END;
$function$;

COMMENT ON FUNCTION geo.refrescar_asentamientos(boolean) IS
    'Resincroniza geo.asentamiento con el nomenclator y refresca geo.asentamiento_mapa. '
    'Devuelve cuantos asentamientos quedan dibujables.';

DO $$
DECLARE n int; m int;
BEGIN
    SELECT count(*) INTO n FROM geo.asentamiento WHERE dibujable;
    SELECT count(*) INTO m FROM geo.asentamiento_mapa;
    ASSERT n = m, format('%s asentamientos dibujables pero %s en la matview', n, m);

    -- Todo punto del nomenclator hereda de un municipio vivo y, por el, de Espana.
    SELECT count(*) INTO n FROM geo.asentamiento_mapa
     WHERE fuente_id = 'ign_cnig_nomenclator'
       AND (a_municipio IS NULL OR a_provincia IS NULL OR a_ccaa IS NULL OR a_pais IS NULL);
    ASSERT n = 0, format('%s puntos del nomenclator sin contenedor completo', n);
END $$;

-- ════════════════════════════════════════════════════════════════════════════
-- PARTE FUENTES
-- ════════════════════════════════════════════════════════════════════════════

-- Fuentes y comando de los asentamientos del mundo y de la historia (110).
--
-- `ingest-asentamientos --fuente wikidata|pleiades|ohm` carga en el modelo único
-- (110) las ciudades de Wikidata, los lugares antiguos de Pleiades y los de
-- OpenHistoricalMap, y refresca `geo.asentamiento_mapa` (110).
--
-- Las fuentes se siembran aquí, y no solo en `catalogs/phase1_spain_sources.csv`,
-- por la misma trampa de orden que la 109: el gate de licencia lee
-- raw.raw_sources, y en una base recién migrada `catalog-load` aún no ha corrido.
-- `catalog-load` las pisa después con los mismos valores.

INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes,
    redistribuible, derivable, comercial, copyleft, licencia_clasificacion
) VALUES
    ('wikidata_asentamientos', 'Wikidata: ciudades', 'lugares',
     'ciudades con coordenadas, poblacion, pais y fechas de fundacion y desaparicion',
     'asentamiento', 'Wikimedia Foundation',
     'https://query.wikidata.org/', 'api', 'CC0-1.0', false,
     'continua', 'SPARQL JSON', 2,
     'Clases Q515, Q1549591, Q1637706, Q200250, Q5119 y Q15661340 por P31 directo. '
     'Enlaza con Pleiades (P1584) y con el Nomenclator (P772)',
     true, true, true, false, 'inferida'),
    ('pleiades_places', 'Pleiades: lugares del mundo antiguo', 'lugares',
     'asentamientos antiguos con periodos de ocupacion', 'asentamiento',
     'Pleiades (ISAW, NYU)',
     'https://pleiades.stoa.org/downloads', 'download',
     'CC-BY 3.0 con atribucion a Pleiades', true,
     'diaria', 'CSV gzip', 2,
     'featureTypes settlement, settlement-modern y urban. Fechas = extremos de periodo',
     true, true, true, false, 'inferida'),
    ('ohm_openhistoricalmap', 'OpenHistoricalMap', 'territorios y lugares',
     'fronteras historicas y lugares con fechas', 'pais asentamiento',
     'OpenHistoricalMap', 'https://www.openhistoricalmap.org/', 'api',
     'CC0-1.0', false, 'continua', 'Overpass JSON', 2,
     'Lugares: node place=city|town con start_date',
     true, true, true, false, 'inferida')
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('ingest-asentamientos', 'Ingerir asentamientos del mundo',
     'Ciudades de Wikidata, lugares antiguos de Pleiades o de OpenHistoricalMap. '
     'Cargar wikidata primero: es quien enlaza las otras.',
     'geo',
     '[{"nombre":"fuente","flag":"--fuente","tipo":"str","requerido":true}]',
     true, 7200, false, 43)
ON CONFLICT (clave) DO NOTHING;
