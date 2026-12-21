-- Explorador de Agentes · fase 1 · el modelo unico de entidades (080).
--
-- POR QUE. Una entidad politica esta modelada CUATRO veces (geo.* por nivel,
-- world.country/admin_area, hist.polity/territory, public.entities) y ninguna de
-- las cuatro tiene a la vez identidad, jerarquia, fuente y tiempo. `geo.nivel`
-- tiene UNIQUE (depth) —un nivel por profundidad en todo el mundo: Francia no
-- cabe—, `world.country_boundary` tiene PK (pais, fuente) —dos anos de la misma
-- cartografia no caben—, y `world.admin_area.parent_id` es 100 % NULL. El
-- requisito, textual: "solo un modelo de entidades politicas y su relacion de
-- jerarquia entre ellas y su relacion con sus distintas fronteras segun fuente y
-- tiempo".
--
-- QUE ANADE. Una tabla de sujetos y tres relaciones, mas la tabla de etiquetas:
--   geo.entidad            el sujeto: (tipo, identidad). Conserva el uuid del grafo.
--   geo.entidad_codigo     sus identificadores por esquema, UNICOS EN CADA INSTANTE
--                          (exclusion por solape de vigencia: el historico tiene dos
--                          'YUG' que no coexisten).
--   geo.entidad_jerarquia  aristas tipadas padre->hijo CON fuente y vigencia. CGAZ da
--                          19 hijas a Espana y Natural Earth 52: las dos se guardan.
--   geo.entidad_frontera   una forma por (entidad, fuente, vigencia). Rompe la PK
--                          (pais, fuente) de world.country_boundary.
--   geo.nivel_local        el NOMBRE de un nivel es local a un ambito: (ES,1) =
--                          "Comunidad autonoma", (FR,1) = "Region". Sin fila, la app
--                          cae al generico "Division de nivel N" y no se rompe.
--
-- QUE NO HACE. No carga datos (eso es la 081, idempotente) y no tiene lectores:
-- el mapa sigue leyendo los modelos viejos hasta la fase 5 (patron strangler).
-- La profundidad NO se materializa: depende de la fuente, y guardarla seria
-- guardar una mentira para alguna cartografia.
--
-- `fuente_id` es texto sin FK a proposito: hay tres registros de fuentes que no se
-- hablan (raw.raw_sources, world.source, hist.source) y ninguno contiene a todas
-- las cartografias. Se usa el identificador que ya usa la app (geoboundaries_cgaz,
-- natural_earth, openhistoricalmap) y los de raw.raw_sources para lo espanol.

CREATE TABLE geo.entidad (
    id             bigserial PRIMARY KEY,
    -- DEFERRABLE: el backfill crea el uuid aqui y da de alta el nodo del grafo al
    -- final de la misma transaccion, sin ida y vuelta por fila.
    entity_id      uuid NOT NULL UNIQUE
                   REFERENCES public.entities(id) DEFERRABLE INITIALLY DEFERRED,
    tipo           text NOT NULL
                   CONSTRAINT entidad_tipo_check
                   CHECK (tipo IN ('territorio', 'asentamiento', 'agrupacion')),
    nombre         text NOT NULL,
    vigencia       daterange NOT NULL DEFAULT '(,)',
    -- Columnas de transicion: de que tabla del modelo viejo salio y con que clave.
    -- Sirven para el backfill idempotente y para resolver el mapeo en la fase 5.
    origen_modelo  text,
    codigo_legacy  text,
    creado_en      timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT entidad_vigencia_no_vacia CHECK (NOT isempty(vigencia)),
    CONSTRAINT entidad_origen_unico UNIQUE (origen_modelo, codigo_legacy)
);
COMMENT ON TABLE  geo.entidad IS
    'Modelo unico de entidades (Agentes): un sujeto con identidad al que se le cuelgan hechos. Sustituye a geo.* por nivel, world.country/admin_area y hist.polity/territory.';
COMMENT ON COLUMN geo.entidad.tipo IS
    'territorio = organo estatal o division administrativa · asentamiento = entidad de poblacion (punto) · agrupacion = region estadistica u organizacion.';
COMMENT ON COLUMN geo.entidad.origen_modelo IS
    'Transicion: tabla del modelo viejo de la que salio la fila (geo.municipio, world.country, hist.polity…). NULL para lo creado ya en el modelo nuevo.';

CREATE INDEX ix_entidad_tipo        ON geo.entidad (tipo);
CREATE INDEX ix_entidad_nombre_trgm ON geo.entidad USING gin (nombre gin_trgm_ops);
CREATE INDEX ix_entidad_vigencia    ON geo.entidad USING gist (vigencia);

CREATE TABLE geo.entidad_codigo (
    entidad_id  bigint NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    esquema     text NOT NULL,
    codigo      text NOT NULL,
    primario    boolean NOT NULL DEFAULT false,
    vigencia    daterange NOT NULL DEFAULT '(,)',
    PRIMARY KEY (entidad_id, esquema, codigo),
    CONSTRAINT entidad_codigo_vigencia_no_vacia CHECK (NOT isempty(vigencia)),
    -- Un codigo identifica a UNA entidad en cada instante. Dos entidades pueden
    -- heredar el mismo codigo si no coexisten (YUG 1946-1992 y YUG 1992-2003).
    CONSTRAINT entidad_codigo_unico_en_el_tiempo
        EXCLUDE USING gist (esquema WITH =, codigo WITH =, vigencia WITH &&)
);
COMMENT ON TABLE geo.entidad_codigo IS
    'Identificadores de una entidad por esquema: iso_3166_1_alpha3, iso_3166_2, ine_municipio, nuts, wikidata, ohm_relation, geoboundaries_cgaz, natural_earth, hist_polity, hist_territory, un_m49…';
CREATE INDEX ix_entidad_codigo_lookup ON geo.entidad_codigo (esquema, codigo);

CREATE TABLE geo.entidad_jerarquia (
    id        bigserial PRIMARY KEY,
    padre_id  bigint NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    hijo_id   bigint NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    -- 'contiene' es la jerarquia administrativa. Otros tipos (soberania, miembro…)
    -- dicen "A gobierna un territorio que no es el suyo" sin duplicar el censo.
    tipo      text NOT NULL DEFAULT 'contiene',
    fuente_id text NOT NULL,
    vigencia  daterange NOT NULL DEFAULT '(,)',
    CONSTRAINT jerarquia_sin_bucle CHECK (padre_id <> hijo_id),
    CONSTRAINT jerarquia_vigencia_no_vacia CHECK (NOT isempty(vigencia)),
    CONSTRAINT jerarquia_unica_en_el_tiempo
        EXCLUDE USING gist (padre_id WITH =, hijo_id WITH =, tipo WITH =,
                            fuente_id WITH =, vigencia WITH &&)
);
COMMENT ON TABLE geo.entidad_jerarquia IS
    'Relacion tipada padre->hijo con fuente y vigencia. La jerarquia depende de la fuente igual que las fronteras: CGAZ y Natural Earth dividen Espana distinto y las dos son ciertas.';
CREATE INDEX ix_jerarquia_hijo  ON geo.entidad_jerarquia (hijo_id, tipo);
CREATE INDEX ix_jerarquia_padre ON geo.entidad_jerarquia (padre_id, tipo, fuente_id);

CREATE TABLE geo.entidad_frontera (
    id              bigserial PRIMARY KEY,
    entidad_id      bigint NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    fuente_id       text NOT NULL,
    -- `vigencia` es el rango POSIBLE (la app ya filtra `possible @> fecha` en
    -- /api/geom con asOf); `vigencia_cierta` es el rango seguro del historico.
    vigencia        daterange NOT NULL DEFAULT '(,)',
    vigencia_cierta daterange,
    certeza         text,
    geom            geometry(Geometry, 4326) NOT NULL,
    geom_simple     geometry(Geometry, 4326),
    origen_modelo   text,
    origen_id       text,
    CONSTRAINT frontera_vigencia_no_vacia CHECK (NOT isempty(vigencia)),
    -- Poligonos para lo administrativo, puntos para los asentamientos.
    CONSTRAINT frontera_tipo_geom CHECK (GeometryType(geom) IN ('MULTIPOLYGON', 'POINT')),
    CONSTRAINT frontera_origen_unico UNIQUE (origen_modelo, origen_id)
);
COMMENT ON TABLE geo.entidad_frontera IS
    'Una forma por (entidad, fuente, vigencia). Funde world.country_boundary, world.admin_area.geom, geo.*.geom y hist.territory_shape en una sola tabla con tiempo.';
CREATE INDEX ix_frontera_entidad  ON geo.entidad_frontera (entidad_id, fuente_id);
CREATE INDEX ix_frontera_vigencia ON geo.entidad_frontera USING gist (vigencia);

CREATE TABLE geo.nivel_local (
    ambito_id       bigint NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    profundidad_rel smallint NOT NULL CHECK (profundidad_rel >= 1),
    label_sing      text NOT NULL,
    label_plur      text NOT NULL,
    PRIMARY KEY (ambito_id, profundidad_rel)
);
COMMENT ON TABLE geo.nivel_local IS
    'El nombre de un nivel es local a un ambito: (Espana, 1) = Comunidad autonoma, (Francia, 1) = Region. Sin fila se usa el generico "Division de nivel N".';

-- Resolucion por codigo: la entidad que lleva ese codigo en la fecha pedida (o en
-- cualquier momento si no se da fecha; si hay varias, la mas reciente).
CREATE OR REPLACE FUNCTION geo.entidad_por_codigo(
    p_esquema text, p_codigo text, p_fecha date DEFAULT NULL
) RETURNS bigint
LANGUAGE sql STABLE AS $$
    SELECT c.entidad_id
      FROM geo.entidad_codigo c
     WHERE c.esquema = p_esquema
       AND c.codigo  = p_codigo
       AND (p_fecha IS NULL OR c.vigencia @> p_fecha)
     ORDER BY upper_inf(c.vigencia) DESC, upper(c.vigencia) DESC NULLS FIRST
     LIMIT 1
$$;
