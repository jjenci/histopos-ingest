-- Referencia territorial declarada y reparto de datos por polity (143).
--
-- EL PROBLEMA. Maddison publica «poblacion de ESP en 1500 = 6,8 M» y la ingesta lo
-- cuelga del pais ACTUAL por su ISO-3 (`resolver_entidad` sin fecha): en el mapa
-- historico de 1500 ese valor cae sobre la polity «España» (que en OHM empieza en
-- 1479) y Navarra, el trozo del Reino de Portugal y la Ceuta portuguesa que caen
-- dentro de la frontera actual no reciben nada, igual que las 147 polities de 1500
-- sin ISO-3 (Portugal, Francia, Inglaterra, los estados italianos...). No habia
-- ninguna manera de decir A QUE TERRITORIO se refiere un dato ni de REPARTIRLO.
--
-- QUE TRAE.
--   1. El eje `referencia` en `indicadores.dimension`: a que territorio se refiere un
--      dato. AUSENTE = fronteras actuales del pais (lo que publican Maddison, Banco
--      Mundial, FMI, WPP: nada de lo cargado cambia). `epoca` = las fronteras del
--      agente en la fecha del dato (y la referencia de todo valor repartido).
--      `agente` = dato institucional sin geometria (deuda de un Estado), que nunca
--      se reparte por area. Es una dimension y no una columna porque `condDimensiones`,
--      el catalogo (087/106) y la clave de expresion de la web ya van por dimensiones:
--      asi el selector ensena «fronteras actuales / de la epoca» sin codigo nuevo.
--   2. `calculo = 'repartido'` en `fuente_serie` (la 048 trajo observado/derivado; la
--      BD viva admite ademas `estimado`, que ninguna migracion de main declara: aqui
--      se formaliza) con su rama en el CHECK de `derivacion`. Tambien se formalizan
--      `observacion.valor_sd/valor_ic_bajo/valor_ic_alto`, que estaban en la BD viva
--      sin migracion.
--   3. `hist.lindes_en(fecha)`: la regla con la que el mapa elige UNA linde por
--      territorio y su soberano en una fecha (decisiones 1-4 de `getGeomPaisesHist`
--      en la web), en SQL, para que la ingesta reparta exactamente sobre lo que la
--      app pinta. La web sigue con su copia hasta que se unifique (fase 2).
--   4. Las tablas del reparto: `hist.reparto_pais` (area de tierra de cada pais
--      actual), `hist.reparto_area` (area de cada linde historica dentro de cada
--      pais actual: cache POR LINDE, no por año, porque la geometria de una linde no
--      cambia con el año; lo que cambia es que lindes coexisten), `hist.reparto_solape`
--      (area comun de dos lindes que coexisten dentro de un pais: OHM dibuja el
--      imperio Y sus partes, y sin esto la suma pasa de 1 —Italia 1500 daba 1,018—)
--      y `hist.reparto_peso` (peso por año, origen = pais actual, destino = polity,
--      metodo area|proxy|manual). La vista `hist.v_reparto_peso` aplica la
--      precedencia manual > proxy > area POR (año, origen): un conjunto manual
--      sustituye entero al calculado, como la 108 hace con las relaciones.
--   5. `indicadores.observacion_reparto`: por cada observacion repartida, con que
--      metodo, que fraccion del territorio de la polity cubren los origenes con dato
--      y de que origenes sale. Es lo que la ficha ensena para que un valor repartido
--      nunca parezca observado.
--   6. El comando `hist-reparto` en la cola (`ops.comando`; su par es worker.COMANDOS).
--
-- QUE NO HACE. No carga datos (la trampa de las 042/045): las areas, los pesos y las
-- series repartidas las escribe `datamaps-ingest hist-reparto`, que hay que lanzar
-- despues de cada `hist-ohm-sync` (los `shape_id` nuevos invalidan la cache en
-- cascada). Sobre una BD vacia solo crea vocabulario, tablas y funciones.

-- ── 1. El eje `referencia` ───────────────────────────────────────────────────

INSERT INTO indicadores.dimension (clave, nombre, descripcion, ausencia, orden) VALUES
 ('referencia', 'Referencia territorial',
  'A que territorio se refiere el dato. Sin la clave, a las fronteras ACTUALES del '
  'pais, que es lo que publican Maddison, el Banco Mundial o el FMI aunque la cifra '
  'sea del año 1500. `epoca`: a las fronteras del agente en la fecha del dato, sea '
  'porque la fuente lo publica asi o porque se ha REPARTIDO desde las fronteras '
  'actuales (calculo = repartido). `agente`: dato institucional del agente (deuda de '
  'un Estado, gasto de una corona) sin geometria, que nunca se reparte por area.',
  'fronteras actuales del pais (CGAZ)', 15)
ON CONFLICT (clave) DO NOTHING;

INSERT INTO indicadores.dimension_valor (dimension, valor, nombre, abrev, descripcion, orden) VALUES
 ('referencia', 'epoca', 'Fronteras de la epoca', 'epoca',
  'El dato describe el territorio del agente tal como era en la fecha del dato. Si la '
  'serie es repartida (calculo = repartido), sale de las cifras por pais actual '
  'prorrateadas a las polities de ese año por el metodo que diga su procedencia.', 1),
 ('referencia', 'agente', 'Dato institucional del agente', 'agente',
  'El dato es del agente politico como institucion (su deuda, su gasto, su ejercito), '
  'no de un territorio: no tiene geometria y no se reparte.', 2)
ON CONFLICT (dimension, valor) DO NOTHING;

-- ── 2. `repartido` como calculo; lo que la BD viva ya tenia, formalizado ─────

ALTER TABLE indicadores.fuente_serie DROP CONSTRAINT IF EXISTS fuente_serie_derivacion_check;
ALTER TABLE indicadores.fuente_serie DROP CONSTRAINT IF EXISTS fuente_serie_calculo_check;
ALTER TABLE indicadores.fuente_serie
    ADD CONSTRAINT fuente_serie_calculo_check
        CHECK (calculo IN ('observado', 'derivado', 'estimado', 'repartido')),
    ADD CONSTRAINT fuente_serie_derivacion_check
        CHECK (
            (calculo IN ('observado', 'estimado') AND derivacion = '{}'::jsonb)
            OR (
                calculo = 'derivado'
                AND derivacion ? 'operacion'
                AND derivacion ? 'operandos'
                AND derivacion ? 'formula'
                AND jsonb_typeof(derivacion -> 'operandos') = 'array'
                AND jsonb_array_length(derivacion -> 'operandos') >= 2
            )
            OR (
                -- Repartida: desde que serie (source_id, indicador, dimensiones), con que
                -- metodos y con que formula legible. Los pesos concretos van en
                -- hist.reparto_peso y la cobertura por valor en observacion_reparto.
                calculo = 'repartido'
                AND derivacion ->> 'operacion' = 'reparto'
                AND jsonb_typeof(derivacion -> 'origen') = 'object'
                AND jsonb_typeof(derivacion -> 'metodos') = 'array'
                AND derivacion ? 'formula'
            )
        );

COMMENT ON COLUMN indicadores.fuente_serie.calculo IS
    'Como se obtuvo la serie: `observado` = la fuente la publica tal cual; `derivado` = '
    'la calculamos a partir de otras series de la MISMA captura (048); `estimado` = '
    'estimacion propia con incertidumbre (valor_sd/valor_ic_*); `repartido` = valores por '
    'pais actual prorrateados a las polities de cada año (143, hist-reparto). Determina '
    'lo que la ficha de procedencia puede decir.';

ALTER TABLE indicadores.observacion
    ADD COLUMN IF NOT EXISTS valor_sd      double precision,
    ADD COLUMN IF NOT EXISTS valor_ic_bajo double precision,
    ADD COLUMN IF NOT EXISTS valor_ic_alto double precision;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conrelid = 'indicadores.observacion'::regclass
                      AND conname = 'observacion_ic_check') THEN
        ALTER TABLE indicadores.observacion
            ADD CONSTRAINT observacion_ic_check
            CHECK (valor_ic_bajo IS NULL OR valor_ic_alto IS NULL OR valor_ic_bajo <= valor_ic_alto);
    END IF;
END
$$;

-- ── 3. La linde de cada territorio en una fecha, como la pinta el mapa ───────

CREATE OR REPLACE FUNCTION hist.lindes_en(p_fecha date)
RETURNS TABLE (
    shape_id     uuid,
    territory_id uuid,
    polity_id    uuid,
    entidad_id   bigint,
    alpha3       text,
    codigo       text,
    nombre       text,
    polity_kind  text
)
LANGUAGE sql STABLE AS $$
    -- Copia fiel de `getGeomPaisesHist` (web/lib/queries.ts): si una regla cambia alli,
    -- cambia aqui, o el reparto no cuadrara con lo que se pinta.
    --   1. Una linde por territorio: la vigente ese dia, con precision conocida,
    --      prefiriendo la que lo es con CERTEZA y, entre varias, la de vigencia mas corta.
    --   2. Su soberano ese dia (`sovereign_of` sin exigir exclusividad: OHM no la afirma).
    --   3. La entidad del modelo unico de ese soberano (una fila `hist_polity` por polity).
    --   4. El codigo con el que la web la identifica: ISO-3 si lo tiene, si no
    --      `entidad:id:N`, si no `hist_polity:` / `hist_territory:`.
    WITH elegidas AS (
        SELECT DISTINCT ON (sh.territory_id)
               sh.id, sh.territory_id, sh.possible AS sh_possible
          FROM hist.v_shape sh
         WHERE sh.possible @> p_fecha
           AND sh."precision" <> 'unknown'
         ORDER BY sh.territory_id,
                  (sh.certain @> p_fecha) DESC,
                  COALESCE(upper(sh.possible) - lower(sh.possible), 2147483647)
    )
    SELECT e.id            AS shape_id,
           e.territory_id,
           ent.subject_id  AS polity_id,
           ent.entidad_id,
           cod.code        AS alpha3,
           COALESCE(cod.code, 'entidad:id:' || ent.entidad_id,
                    'hist_polity:' || ent.subject_id,
                    'hist_territory:' || e.territory_id) AS codigo,
           COALESCE(ent.nombre, cod.code, 'entidad:id:' || ent.entidad_id,
                    'hist_polity:' || ent.subject_id,
                    'hist_territory:' || e.territory_id) AS nombre,
           ent.polity_kind
      FROM elegidas e
      LEFT JOIN LATERAL (
          SELECT t.subject_id, p.polity_kind,
                 (SELECT n.name FROM hist.v_name n
                   WHERE n.entity_id = t.subject_id
                   ORDER BY (n.lang = 'es') DESC, (n.lang = 'en') DESC,
                            n.is_primary DESC, n.name
                   LIMIT 1) AS nombre,
                 (SELECT k.entidad_id FROM geo.entidad_codigo k
                   WHERE k.esquema = 'hist_polity' AND k.codigo = t.subject_id::text
                   ORDER BY k.entidad_id
                   LIMIT 1) AS entidad_id
            FROM hist.tie t
            LEFT JOIN hist.polity p ON p.entity_id = t.subject_id
           WHERE t.territory_id = e.territory_id AND t.tie_type = 'sovereign_of'
           ORDER BY (t.possible @> p_fecha) DESC,
                    (t.possible && e.sh_possible) DESC,
                    (t.certain @> p_fecha) DESC NULLS LAST,
                    t.exclusive DESC,
                    upper_inf(t.possible) DESC,
                    upper(t.possible) DESC NULLS FIRST,
                    t.subject_id
           LIMIT 1
      ) ent ON true
      LEFT JOIN LATERAL (
          SELECT c.code FROM hist.v_entity_code c
           WHERE c.entity_id = ent.subject_id AND c.scheme = 'iso_3166_1_alpha3'
           ORDER BY c.is_primary DESC, c.code
           LIMIT 1
      ) cod ON true
$$;

COMMENT ON FUNCTION hist.lindes_en(date) IS
'Las lindes que el mapa historico pinta en una fecha (una por territorio, la cierta y mas ajustada), con su soberano, su geo.entidad y el codigo con que la web la identifica (ISO-3 o entidad:id:N). Misma regla que getGeomPaisesHist en la web; la usa hist-reparto para que el reparto cuadre con el dibujo (143).';

-- ── 4. Las tablas del reparto ─────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS hist.reparto_pais (
    pais_entidad_id bigint   PRIMARY KEY REFERENCES geo.entidad(id) ON DELETE CASCADE,
    country_id      smallint NOT NULL UNIQUE REFERENCES world.country(id) ON DELETE CASCADE,
    area_km2        double precision NOT NULL CHECK (area_km2 > 0),
    actualizado_en  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE hist.reparto_pais IS
'Area de tierra firme (CGAZ, geom_simple, geografica) de cada pais actual, por su geo.entidad (origen world.country). Denominador de peso_origen. La llena hist-reparto.';

CREATE TABLE IF NOT EXISTS hist.reparto_area (
    shape_id        uuid   NOT NULL REFERENCES hist.territory_shape(id) ON DELETE CASCADE,
    pais_entidad_id bigint NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    area_km2        double precision NOT NULL CHECK (area_km2 >= 0),
    PRIMARY KEY (shape_id, pais_entidad_id)
);
CREATE INDEX IF NOT EXISTS ix_reparto_area_pais ON hist.reparto_area (pais_entidad_id);
COMMENT ON TABLE hist.reparto_area IS
'km2 de cada linde historica (recortada a tierra firme, hist.shape_tierra) dentro de cada pais actual (CGAZ). Cache POR LINDE: la geometria no depende del año. Una linde sin fila aqui no se ha medido; la mide hist-reparto. Al reemplazar las lindes (hist-ohm-sync) las filas caen en cascada.';

CREATE TABLE IF NOT EXISTS hist.reparto_solape (
    shape_a         uuid   NOT NULL REFERENCES hist.territory_shape(id) ON DELETE CASCADE,
    shape_b         uuid   NOT NULL REFERENCES hist.territory_shape(id) ON DELETE CASCADE,
    pais_entidad_id bigint NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    area_km2        double precision NOT NULL CHECK (area_km2 >= 0),
    PRIMARY KEY (shape_a, shape_b, pais_entidad_id),
    CHECK (shape_a < shape_b)
);
CREATE INDEX IF NOT EXISTS ix_reparto_solape_b ON hist.reparto_solape (shape_b);
COMMENT ON TABLE hist.reparto_solape IS
'km2 comunes a dos lindes historicas que pueden coexistir (vigencias que se cruzan) dentro de un pais actual. OHM dibuja el imperio Y sus constituyentes (Tawantinsuyu y sus suyos, España y Napoles); al repartir, la linde MAS PEQUEÑA se queda con el solape (la mas concreta sabe mas), y la grande lo pierde. Solo pares con shape_a < shape_b. Una fila de 0 km2 es la marca de «par medido, sin solape apreciable»: sin ella el par se volveria a medir en cada ejecucion.';

CREATE TABLE IF NOT EXISTS hist.reparto_peso (
    anio               integer NOT NULL,
    origen_entidad_id  bigint  NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    destino_entidad_id bigint  NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    metodo             text    NOT NULL CHECK (metodo IN ('area', 'proxy', 'manual')),
    area_km2           double precision CHECK (area_km2 IS NULL OR area_km2 >= 0),
    -- Fraccion del ORIGEN (pais actual) que va al destino: es lo que multiplica el valor.
    peso_origen        numeric NOT NULL CHECK (peso_origen >= 0 AND peso_origen <= 1),
    -- Fraccion del DESTINO (polity) que ese origen cubre: sumada sobre los origenes con
    -- dato da la cobertura del valor repartido.
    peso_destino       numeric CHECK (peso_destino IS NULL OR (peso_destino >= 0 AND peso_destino <= 1)),
    assertion_id       uuid REFERENCES hist.assertion(id),
    detalles           jsonb NOT NULL DEFAULT '{}'::jsonb,
    actualizado_en     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (anio, origen_entidad_id, destino_entidad_id, metodo),
    CHECK (metodo <> 'manual' OR assertion_id IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS ix_reparto_peso_destino ON hist.reparto_peso (destino_entidad_id, anio);
COMMENT ON TABLE hist.reparto_peso IS
'Peso con que el dato de un pais actual (origen, geo.entidad de world.country) se reparte a una polity (destino, geo.entidad) en un año, por metodo. `area`: area exclusiva de la linde de la polity dentro del pais / area del pais (1 de julio del año, lindes de hist.lindes_en, solapes resueltos a favor de la linde mas pequeña). `proxy`: en proporcion a otra serie (fase 2). `manual`: declarado, con afirmacion editorial. La suma de peso_origen por (año, origen) es <= 1: el resto es territorio sin agente conocido y NO se reparte. La lee hist.v_reparto_peso.';

CREATE OR REPLACE VIEW hist.v_reparto_peso AS
WITH precedencia AS (
    SELECT anio, origen_entidad_id,
           min(CASE metodo WHEN 'manual' THEN 1 WHEN 'proxy' THEN 2 ELSE 3 END) AS rango
      FROM hist.reparto_peso
     GROUP BY anio, origen_entidad_id
)
SELECT p.anio, p.origen_entidad_id, p.destino_entidad_id, p.metodo,
       p.area_km2, p.peso_origen, p.peso_destino, p.assertion_id, p.detalles
  FROM hist.reparto_peso p
  JOIN precedencia r
    ON r.anio = p.anio AND r.origen_entidad_id = p.origen_entidad_id
 WHERE CASE p.metodo WHEN 'manual' THEN 1 WHEN 'proxy' THEN 2 ELSE 3 END = r.rango;

COMMENT ON VIEW hist.v_reparto_peso IS
'Los pesos EFECTIVOS: por cada (año, origen) solo el metodo de mas precedencia que tenga filas (manual > proxy > area). Un conjunto manual sustituye entero al calculado, no se mezcla con el (si no, la suma pasaria de 1). Es lo que hist-reparto multiplica.';

-- ── 5. La procedencia de cada valor repartido ─────────────────────────────────

CREATE TABLE IF NOT EXISTS indicadores.observacion_reparto (
    observacion_id bigint  PRIMARY KEY REFERENCES indicadores.observacion(id) ON DELETE CASCADE,
    metodo         text    NOT NULL CHECK (metodo IN ('area', 'proxy', 'manual', 'mixto')),
    -- Fraccion del territorio de la polity cubierta por origenes CON dato ese año.
    cobertura      numeric NOT NULL CHECK (cobertura >= 0 AND cobertura <= 1),
    n_origenes     integer NOT NULL CHECK (n_origenes >= 1),
    -- [{"entidad_id": 281531, "codigo": "ESP", "nombre": "España", "peso": 0.9747, "valor": 6800000}]
    origenes       jsonb   NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(origenes) = 'array'),
    actualizado_en timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE indicadores.observacion_reparto IS
'Por cada observacion de una serie repartida (fuente_serie.calculo = repartido): con que metodo se repartio, que fraccion del territorio de la polity cubren los paises actuales con dato ese año y de que origenes sale (codigo, peso, valor). La web lo pega como procedencia «repartido» para que el valor nunca parezca observado. La escribe hist-reparto.';

-- ── 6. El comando en la cola ──────────────────────────────────────────────────
-- Sin punto y coma dentro de las cadenas: tests/test_worker.py corta la semilla por el
-- primero.

INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('hist-reparto', 'Repartir datos por pais actual a las polities historicas',
     'Mide cada linde historica dentro de los paises actuales (cache por linde), calcula '
     'los pesos por año y escribe las series repartidas (referencia = epoca, calculo = '
     'repartido) de un dataset. Lanzar despues de hist-ohm-sync. Con --dry-run hace todo '
     'y deshace. Con --sin-areas no vuelve a medir lindes. Con --rehacer-areas las mide '
     'todas de nuevo.',
     'series',
     '[{"nombre":"dataset","flag":"--dataset","tipo":"str","requerido":false,"ayuda":"Dataset de origen (por defecto ggdc_mpd)"},'
      '{"nombre":"dry_run","flag":"--dry-run","tipo":"bool","requerido":false},'
      '{"nombre":"sin_areas","flag":"--sin-areas","tipo":"bool","requerido":false},'
      '{"nombre":"rehacer_areas","flag":"--rehacer-areas","tipo":"bool","requerido":false}]',
     true, 7200, false, 46)
ON CONFLICT (clave) DO NOTHING;

-- ── Autocomprobacion ──────────────────────────────────────────────────────────

DO $$
DECLARE n int;
BEGIN
    PERFORM 1 FROM indicadores.dimension WHERE clave = 'referencia';
    ASSERT FOUND, 'falta la dimension referencia';
    -- La regla de seleccion da lo mismo que la copia inline que usaba el mapa: una
    -- linde por territorio con precision conocida y vigente ese dia.
    SELECT count(*) INTO n FROM hist.lindes_en(DATE '1500-07-01');
    IF n <> (SELECT count(DISTINCT sh.territory_id) FROM hist.v_shape sh
              WHERE sh.possible @> DATE '1500-07-01' AND sh."precision" <> 'unknown') THEN
        RAISE EXCEPTION 'hist.lindes_en no da una linde por territorio (% filas)', n;
    END IF;
END
$$;
