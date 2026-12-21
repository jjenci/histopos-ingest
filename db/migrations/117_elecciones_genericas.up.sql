-- Elecciones genericas (117): jurisdiccion, circunscripcion y resultado unico particionado.
--
-- POR QUE. `elections.*` es Espana-centrico por construccion: `resultado_provincia`
-- cuelga de `geo.provincia`, `resultado_municipio` de `codigo_ine`, y `tipo='generales'`
-- quiere decir "Congreso de los Diputados" por convencion. Para meter un segundo pais
-- (Alemania, Portugal, Italia, Francia, Chequia: resultados por circunscripcion de la
-- camara baja) hace falta el modelo `jurisdiccion x eleccion x circunscripcion` de la
-- plan "Ubicacion unica y los 6 huecos", construido sobre el
-- modelo unico de entidades de la 080 (`geo.entidad`, no `geo.ubicacion`: la 080 es
-- la forma implementada de aquel arbol).
--
-- QUE HACE.
--   1. `elections.jurisdiccion`: quien convoca (una entidad + una camara + un sistema).
--   2. `elections.eleccion` gana `jurisdiccion_id`, `escanos_totales`, `vueltas` y el
--      enlace informativo a ParlGov (`parlgov_election_id`, sin FK: las tablas
--      `*_mundo` de la 073 existen solo en la BD de desarrollo, no en git).
--   3. `elections.circunscripcion`: CUALQUIER entidad con magnitud, por eleccion y tier
--      (1 = distrito/uninominal, 2 = lista en los sistemas mixtos).
--   4. `elections.resultado`: UNA tabla de resultados particionada por eleccion (no por
--      eleccion espanola) con `vuelta`, `tier` y `preferencia` desde el primer dia:
--      anadirlos despues obligaria a reparticionar.
--   5. `elections.partido` pasa a tener la sigla unica POR JURISDICCION (NULL = el
--      catalogo espanol de siempre, intacto).
--   6. Vistas: `v_resultado` (generica), `v_resultado_circunscripcion` (lo que lee el
--      mapa para cualquier pais; Espana entra por `v_resultado_provincia`, NO se copia:
--      patron strangler) y `v_eleccion_parlgov` (contraste de escanos nacionales).
--
-- QUE NO HACE (diferido, a proposito).
--   - No mueve los datos espanoles: siguen en resultado_provincia/municipio/mesa.
--   - Censo y participacion por circunscripcion: no hay tabla generica todavia; los
--     adaptadores lo parsean y no lo guardan.
--   - Candidatos y voto preferencial: la columna existe, nadie la escribe aun.
--   - Unificar siglas entre anos (PPD -> PPD/PSD): es curacion via `canonico_id`.
--
-- El `down` es destructivo para los datos no espanoles (borra `resultado`); se
-- documenta en el fichero .down.sql.

-- ── 1. Jurisdiccion ──────────────────────────────────────────────────────────

CREATE TABLE elections.jurisdiccion (
    id             text PRIMARY KEY CHECK (id ~ '^[A-Z]{2}-[A-Z]{2,4}$'),
    entidad_id     bigint NOT NULL REFERENCES geo.entidad(id),
    camara         text NOT NULL
                   CHECK (camara IN ('congreso', 'senado', 'parlamento', 'municipal')),
    sistema        text NOT NULL
                   CHECK (sistema IN ('lista_pr', 'fptp', 'irv', 'stv', 'mmp',
                                      'dos_vueltas', 'mixto')),
    nombre_camara  text NOT NULL,
    -- Clave de la jurisdiccion en el indice de procedencia de Poliwave (119). Solo
    -- para cruzar con `jurisdiccion_fuente`; no se lee nada de poliwave.com.
    poliwave_jur   text,
    creado_en      timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE elections.jurisdiccion IS
    'Quien convoca una eleccion: una entidad (pais, region) + una camara + un sistema electoral. '
    'Es la clave que permite tener elecciones de varios paises en las mismas tablas.';
COMMENT ON COLUMN elections.jurisdiccion.camara IS
    'congreso = camara baja; parlamento = unicameral; senado; municipal.';
COMMENT ON COLUMN elections.jurisdiccion.sistema IS
    'lista_pr | fptp | irv | stv | mmp | dos_vueltas | mixto. Orienta a la app sobre que tiers y vueltas esperar.';

INSERT INTO elections.jurisdiccion (id, entidad_id, camara, sistema, nombre_camara, poliwave_jur)
SELECT v.id, geo.entidad_por_codigo('iso_3166_1_alpha3', v.iso3), v.camara, v.sistema,
       v.nombre, v.poliwave
  FROM (VALUES
    ('ES-CD', 'ESP', 'congreso',   'lista_pr',    'Congreso de los Diputados',        'ES-GEN'),
    ('DE-BT', 'DEU', 'congreso',   'mmp',         'Bundestag',                        'DE-FED'),
    ('FR-AN', 'FRA', 'congreso',   'dos_vueltas', 'Assemblée nationale',              'FR-GEN'),
    ('IT-CD', 'ITA', 'congreso',   'mixto',       'Camera dei deputati',              'IT-GEN'),
    ('PT-AR', 'PRT', 'parlamento', 'lista_pr',    'Assembleia da República',          'PT-GEN'),
    ('CZ-PS', 'CZE', 'congreso',   'lista_pr',    'Poslanecká sněmovna',              'CZ-GEN')
  ) AS v(id, iso3, camara, sistema, nombre, poliwave)
 WHERE geo.entidad_por_codigo('iso_3166_1_alpha3', v.iso3) IS NOT NULL;

-- Si falta alguna es que la BD no tiene las entidades pais de la 081: se avisa y no
-- se sigue a ciegas, porque todo lo demas cuelga de aqui.
DO $$
DECLARE faltan text;
BEGIN
    SELECT string_agg(x, ', ') INTO faltan
      FROM unnest(ARRAY['ES-CD','DE-BT','FR-AN','IT-CD','PT-AR','CZ-PS']) AS x
     WHERE NOT EXISTS (SELECT 1 FROM elections.jurisdiccion j WHERE j.id = x);
    IF faltan IS NOT NULL THEN
        RAISE EXCEPTION 'elections.jurisdiccion: no hay entidad pais (iso_3166_1_alpha3) para %', faltan;
    END IF;
END $$;

-- ── 2. La eleccion sabe de que jurisdiccion es ───────────────────────────────

ALTER TABLE elections.eleccion
    ADD COLUMN jurisdiccion_id     text REFERENCES elections.jurisdiccion(id),
    ADD COLUMN escanos_totales     smallint CHECK (escanos_totales > 0),
    ADD COLUMN vueltas             smallint NOT NULL DEFAULT 1 CHECK (vueltas BETWEEN 1 AND 2),
    ADD COLUMN parlgov_election_id integer;

COMMENT ON COLUMN elections.eleccion.jurisdiccion_id IS
    'Quien convoca. NULL solo en filas anteriores a la 117 que no sean generales espanolas.';
COMMENT ON COLUMN elections.eleccion.escanos_totales IS
    'Escanos que reparte la eleccion (350 Congreso, 630 Bundestag 2025, 577 Assemblee…).';
COMMENT ON COLUMN elections.eleccion.vueltas IS
    'Cuantas vueltas tiene el sistema (2 en Francia). `resultado.vuelta` se mueve en [1, vueltas].';
COMMENT ON COLUMN elections.eleccion.parlgov_election_id IS
    'election_id de ParlGov (elections.eleccion_mundo, solo en la BD dev) para contrastar escanos. '
    'Sin FK a proposito: esas tablas no estan en las migraciones.';

UPDATE elections.eleccion
   SET jurisdiccion_id = 'ES-CD', escanos_totales = 350
 WHERE tipo = 'generales' AND jurisdiccion_id IS NULL;

CREATE INDEX eleccion_jurisdiccion_fecha_idx
    ON elections.eleccion (jurisdiccion_id, fecha DESC);

-- ── 3. Circunscripcion ──────────────────────────────────────────────────────

CREATE TABLE elections.circunscripcion (
    eleccion_id  text   NOT NULL REFERENCES elections.eleccion(id) ON DELETE CASCADE,
    entidad_id   bigint NOT NULL REFERENCES geo.entidad(id),
    tier         smallint NOT NULL DEFAULT 1 CHECK (tier IN (1, 2)),
    escanos      smallint CHECK (escanos >= 0),
    -- Esquema de `geo.entidad_codigo` con el que el cargador identifico la entidad
    -- ('de_wahlkreis_2025', 'iso_3166_2'…). Es como la app saca el codigo visible.
    esquema      text   NOT NULL,
    PRIMARY KEY (eleccion_id, entidad_id, tier)
);

CREATE INDEX circunscripcion_entidad_idx ON elections.circunscripcion (entidad_id);

COMMENT ON TABLE elections.circunscripcion IS
    'La circunscripcion deja de ser una provincia: es cualquier entidad con magnitud, por eleccion y tier. '
    'tier 1 = distrito que elige (Wahlkreis, circonscription, collegio uninominale, distrito, kraj); '
    'tier 2 = nivel de lista de los sistemas mixtos (Land, collegio plurinominale).';
COMMENT ON COLUMN elections.circunscripcion.escanos IS
    'Magnitud. NULL cuando la fuente no la da (reparto de listas aleman anterior a 2021).';

-- ── 4. Resultado unico, particionado por eleccion ───────────────────────────

CREATE TABLE elections.resultado (
    eleccion_id    text     NOT NULL REFERENCES elections.eleccion(id) ON DELETE CASCADE,
    entidad_id     bigint   NOT NULL REFERENCES geo.entidad(id),
    candidatura_id integer  NOT NULL REFERENCES elections.candidatura(id) ON DELETE CASCADE,
    votos          bigint   NOT NULL CHECK (votos >= 0),
    escanos        smallint CHECK (escanos >= 0),
    vuelta         smallint NOT NULL DEFAULT 1 CHECK (vuelta IN (1, 2)),
    tier           smallint NOT NULL DEFAULT 1 CHECK (tier IN (1, 2)),
    preferencia    smallint CHECK (preferencia >= 1),
    PRIMARY KEY (eleccion_id, entidad_id, candidatura_id, vuelta, tier)
) PARTITION BY LIST (eleccion_id);

CREATE TABLE elections.resultado_default
    PARTITION OF elections.resultado DEFAULT;

CREATE INDEX ON elections.resultado (eleccion_id, candidatura_id);
CREATE INDEX ON elections.resultado (eleccion_id, entidad_id);

COMMENT ON TABLE elections.resultado IS
    'Resultado de una candidatura en una circunscripcion (entidad), vuelta y tier. '
    'Una particion por eleccion (elections.add_resultado_partition). Espana NO esta aqui: '
    'sigue en resultado_provincia y entra en v_resultado_circunscripcion por vista.';
COMMENT ON COLUMN elections.resultado.escanos IS
    'NULL = la fuente no da escanos en este nivel (p. ej. Zweitstimme por Wahlkreis).';
COMMENT ON COLUMN elections.resultado.preferencia IS
    'Ronda de preferencia en STV/IRV. NULL en los sistemas de una sola cuenta. Nadie la escribe aun.';

-- Igual que add_eleccion_partition (012), para la tabla generica.
-- Uso: SELECT elections.add_resultado_partition('de-bundestag-2025-02-23');
CREATE OR REPLACE FUNCTION elections.add_resultado_partition(p_eleccion_id text)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    tbl text := 'resultado_' || replace(replace(p_eleccion_id, '-', '_'), '.', '_');
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS elections.%I
             PARTITION OF elections.resultado
             FOR VALUES IN (%L)',
        tbl, p_eleccion_id
    );
END;
$$;

COMMENT ON FUNCTION elections.add_resultado_partition(text) IS
    'Crea la particion dedicada de elections.resultado para una eleccion. Idempotente.';

-- ── 5. Partidos por jurisdiccion ────────────────────────────────────────────

ALTER TABLE elections.partido
    ADD COLUMN jurisdiccion_id  text REFERENCES elections.jurisdiccion(id),
    ADD COLUMN parlgov_party_id integer,
    ADD COLUMN wikidata         text CHECK (wikidata ~ '^Q[0-9]+$');

COMMENT ON COLUMN elections.partido.jurisdiccion_id IS
    'Jurisdiccion cuyas siglas usa este partido. NULL = catalogo espanol anterior a la 117.';
COMMENT ON COLUMN elections.partido.parlgov_party_id IS
    'party_id de ParlGov (elections.partido_mundo, solo en la BD dev): familia e izquierda-derecha. Sin FK a proposito.';

-- La sigla era unica en todo el mundo. Pasa a serlo por jurisdiccion: 'PS' es el
-- Partido Socialista en Portugal y otra cosa en Francia. COALESCE porque NULL no
-- participa en UNIQUE y el catalogo espanol tiene que seguir siendo unico.
ALTER TABLE elections.partido DROP CONSTRAINT partido_sigla_key;
CREATE UNIQUE INDEX ux_partido_sigla_jurisdiccion
    ON elections.partido (sigla, COALESCE(jurisdiccion_id, ''));

-- ── 6. Vistas ───────────────────────────────────────────────────────────────

-- Forma de v_resultado_provincia (016) sobre la tabla generica: colapsa por
-- partido canonico y suma.
CREATE VIEW elections.v_resultado AS
SELECT r.eleccion_id,
       r.entidad_id,
       r.vuelta,
       r.tier,
       can.id        AS partido_id,
       can.sigla     AS sigla,
       can.nombre    AS nombre,
       can.color_hex AS color_hex,
       SUM(r.votos)   AS votos,
       SUM(r.escanos) AS escanos
  FROM elections.resultado r
  JOIN elections.candidatura c ON c.id = r.candidatura_id
  JOIN elections.partido p     ON p.id = c.partido_id
  JOIN elections.partido can   ON can.id = COALESCE(p.canonico_id, p.id)
 GROUP BY r.eleccion_id, r.entidad_id, r.vuelta, r.tier,
          can.id, can.sigla, can.nombre, can.color_hex;

COMMENT ON VIEW elections.v_resultado IS
    'Resultado generico por partido canonico. Sin Espana (ver v_resultado_circunscripcion).';

-- Lo que lee el mapa para CUALQUIER pais. Rama (a): la tabla generica. Rama (b):
-- Espana, desde v_resultado_provincia, con la provincia resuelta a su entidad
-- del modelo unico (081: origen_modelo = 'geo.provincia', codigo_legacy = id).
CREATE VIEW elections.v_resultado_circunscripcion AS
SELECT v.eleccion_id,
       v.entidad_id,
       v.vuelta,
       v.tier,
       ci.esquema,
       cod.codigo,
       e.nombre,
       ci.escanos        AS escanos_circunscripcion,
       v.partido_id, v.sigla, v.nombre AS partido, v.color_hex,
       v.votos, v.escanos
  FROM elections.v_resultado v
  JOIN elections.circunscripcion ci
    ON ci.eleccion_id = v.eleccion_id AND ci.entidad_id = v.entidad_id AND ci.tier = v.tier
  JOIN geo.entidad e ON e.id = v.entidad_id
  LEFT JOIN LATERAL (
        SELECT c.codigo
          FROM geo.entidad_codigo c
         WHERE c.entidad_id = v.entidad_id AND c.esquema = ci.esquema
         ORDER BY c.primario DESC, upper_inf(c.vigencia) DESC
         LIMIT 1
       ) cod ON true
UNION ALL
SELECT rp.eleccion_id,
       e.id              AS entidad_id,
       1                 AS vuelta,
       1                 AS tier,
       'ine_provincia'   AS esquema,
       p.codigo_ine      AS codigo,
       p.nombre,
       p.escanos_congreso AS escanos_circunscripcion,
       rp.partido_id, rp.sigla, rp.nombre AS partido, rp.color_hex,
       rp.votos, rp.escanos
  FROM elections.v_resultado_provincia rp
  JOIN geo.provincia p ON p.id = rp.provincia_id
  JOIN geo.entidad e
    ON e.origen_modelo = 'geo.provincia' AND e.codigo_legacy = p.id::text;

COMMENT ON VIEW elections.v_resultado_circunscripcion IS
    'Resultados por circunscripcion para cualquier eleccion: la tabla generica mas Espana por vista. '
    'codigo = el codigo de la entidad en el esquema con que se cargo (circunscripcion.esquema).';

-- Contraste con ParlGov (solo util donde existen las *_mundo de la 073).
CREATE VIEW elections.v_eleccion_parlgov AS
SELECT e.id AS eleccion_id, e.jurisdiccion_id, e.fecha, e.parlgov_election_id,
       v.sigla, SUM(v.escanos) AS escanos
  FROM elections.eleccion e
  JOIN elections.v_resultado v ON v.eleccion_id = e.id
 WHERE e.parlgov_election_id IS NOT NULL
 GROUP BY e.id, e.jurisdiccion_id, e.fecha, e.parlgov_election_id, v.sigla;

COMMENT ON VIEW elections.v_eleccion_parlgov IS
    'Escanos por sigla de las elecciones enlazadas a ParlGov, para compararlos con resultado_mundo a mano.';
