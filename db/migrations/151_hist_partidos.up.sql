-- Partidos historicos: el partido de quien gobierna, su posicion y su ideologia.
--
-- POR QUE. `hist.tenure` (053) dice quien goberno cada polity y cuando, pero no con que
-- partido: la ficha de España en 1996 sabia «José María Aznar» y no «PP». `elections.partido`
-- no sirve para esto: es el dominio electoral (siglas de candidatura de España y de cinco
-- paises, con su normalizacion) y no tiene ni fechas de afiliacion ni fuente por hecho. Aqui
-- el partido es un AGENTE historico mas, con identidad en `public.entities`, como la persona.
--
-- FORMA. Cuatro tablas con la forma de siempre de `hist.*` (cuatro fechas, `certain`/`possible`
-- generados por `hist.rango`, `assertion_id NOT NULL`) e idempotencia por
-- `UNIQUE (assertion_id, src_ref)`, como `hist.relation` (107):
--   * `hist.party`: el partido. QID en `hist.entity_code`, nombres y sigla en
--     `hist.entity_name` (`name_kind` 'common' y 'short'), fundacion/disolucion en sus
--     fechas, color de Wikidata (P465). `partido_entity_id` lo casa, si se puede, con el
--     `elections.partido` que ES ese partido (catalogo `hist_partidos.csv`): de ahi salen el
--     color del sistema y el bloque de `/admin`. Nada de esto escribe en `elections.*`.
--   * `hist.affiliation`: persona -> partido con fechas (P102 y sus calificadores). NO es una
--     columna del mandato: el partido es otro hecho, con otra fuente y otras fechas. El
--     partido de un mandato se calcula en la fecha (`hist.partido_de`, 153).
--   * `hist.party_position`: posicion en el espectro (P1387) traducida a las 8 claves de
--     `hist.posicion_politica` (eje -3..3; la transversal sin eje).
--   * `hist.party_ideology`: ideologia (P1142) tal cual, QID y etiqueta, solo para la ficha.
--
-- LO EDITORIAL PREVALECE (patron de la 108). En `hist.v_affiliation` y `hist.v_party_position`
-- una fila de una fuente se oculta si hay una editorial del mismo sujeto (persona / partido)
-- cuya vigencia posible se solape. La fila de la fuente no se borra.

-- ── 1. Vocabulario de posiciones ────────────────────────────────────────────────

CREATE TABLE hist.posicion_politica (
    key      text PRIMARY KEY CHECK (key ~ '^[a-z][a-z0-9_]*$'),
    label    text NOT NULL,
    eje      smallint CHECK (eje BETWEEN -3 AND 3),
    wikidata text[] NOT NULL DEFAULT '{}',
    orden    integer NOT NULL DEFAULT 100
);
COMMENT ON TABLE hist.posicion_politica IS
'Posicion en el espectro izquierda-derecha de un partido. eje: -3 extrema izquierda .. 3 extrema derecha; NULL = transversal (no se situa en el eje). wikidata: los valores de P1387 que equivalen a la clave (fijados contra WDQS el 2026-10-25, scripts/medir_gobiernos.py). Mismo contenido que gobiernos.POSICIONES.';

INSERT INTO hist.posicion_politica (key, label, eje, wikidata, orden) VALUES
 ('extrema_izquierda', 'Extrema izquierda', -3, '{Q1129409,Q15141601}', 10),
 ('izquierda',         'Izquierda',         -2, '{Q164597}', 20),
 ('centroizquierda',   'Centroizquierda',   -1, '{Q737014}', 30),
 ('centro',            'Centro',             0, '{Q6587194}', 40),
 ('centroderecha',     'Centroderecha',      1, '{Q844072}', 50),
 ('derecha',           'Derecha',            2, '{Q76074}', 60),
 ('extrema_derecha',   'Extrema derecha',    3, '{Q204481,Q127869500,Q23018230}', 70),
 ('transversal',       'Transversal',     NULL, '{Q1030814,Q3289782}', 80);

-- ── 2. El partido ───────────────────────────────────────────────────────────────

CREATE TABLE hist.party (
    entity_id         uuid PRIMARY KEY REFERENCES public.entities(id),
    color_hex         text CHECK (color_hex ~ '^#[0-9A-Fa-f]{6}$'),
    partido_entity_id uuid UNIQUE REFERENCES public.entities(id),
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'unknown',
    certain  daterange GENERATED ALWAYS AS (hist.rango(start_latest,   end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest))   STORED,
    note           text NOT NULL DEFAULT '',
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id)
);
CREATE INDEX ix_party_possible ON hist.party USING gist (possible);
COMMENT ON TABLE hist.party IS
'Partido politico como agente historico (entity_type party). QID en hist.entity_code, nombre y sigla en hist.entity_name, fundacion (P571) y disolucion (P576) en las fechas, color P465 en color_hex.';
COMMENT ON COLUMN hist.party.partido_entity_id IS
'entity_id del elections.partido que ES este partido (catalogo hist_partidos.csv). De ahi salen el color del sistema y el bloque (elections.espectro). NULL = sin casar.';

-- ── 3. Afiliaciones, posiciones e ideologias ────────────────────────────────────

CREATE TABLE hist.affiliation (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    person_id      uuid NOT NULL REFERENCES public.entities(id),
    party_id       uuid NOT NULL REFERENCES hist.party(entity_id) ON DELETE CASCADE,
    attrs          jsonb NOT NULL DEFAULT '{}'::jsonb,
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'unknown',
    certain  daterange GENERATED ALWAYS AS (hist.rango(start_latest,   end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest))   STORED,
    src_ref        text NOT NULL,
    note           text NOT NULL DEFAULT '',
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id),
    CONSTRAINT affiliation_attrs_objeto CHECK (jsonb_typeof(attrs) = 'object'),
    CONSTRAINT affiliation_src_ref_unica UNIQUE (assertion_id, src_ref)
);
CREATE INDEX ix_affiliation_person   ON hist.affiliation (person_id);
CREATE INDEX ix_affiliation_party    ON hist.affiliation (party_id);
CREATE INDEX ix_affiliation_possible ON hist.affiliation USING gist (possible);
COMMENT ON TABLE hist.affiliation IS
'Persona miembro de un partido (Wikidata P102 con P580/P582). Sin exclusividad: una persona puede tener varias afiliaciones solapadas o sin fecha; hist.partido_de elige una en cada fecha.';
COMMENT ON COLUMN hist.affiliation.attrs IS
'{"origen": "P102"} enunciado de la persona; {"origen": "calificador", "tenure_id": <uuid>} el partido viene como calificador P102 del enunciado del mandato (P6/P35/P39) y dura lo que el mandato; {"origen": "editorial"} catalogo hist_gobiernos.csv.';
COMMENT ON COLUMN hist.affiliation.src_ref IS
'Identidad de la fila dentro de su afirmacion (wd:<enunciado>, wd:<enunciado>|pq:P102|<QID>, clave del CSV).';

CREATE TABLE hist.party_position (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    party_id       uuid NOT NULL REFERENCES hist.party(entity_id) ON DELETE CASCADE,
    posicion       text NOT NULL REFERENCES hist.posicion_politica(key),
    posicion_qid   text CHECK (posicion_qid ~ '^Q[0-9]+$'),
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'unknown',
    certain  daterange GENERATED ALWAYS AS (hist.rango(start_latest,   end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest))   STORED,
    src_ref        text NOT NULL,
    note           text NOT NULL DEFAULT '',
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id),
    CONSTRAINT party_position_src_ref_unica UNIQUE (assertion_id, src_ref)
);
CREATE INDEX ix_party_position_party ON hist.party_position (party_id);
COMMENT ON TABLE hist.party_position IS
'Posicion de un partido en el espectro (P1387 traducido a hist.posicion_politica). posicion_qid guarda el valor original; un valor que no es una posicion (socialismo en P1387) no se carga.';

CREATE TABLE hist.party_ideology (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    party_id       uuid NOT NULL REFERENCES hist.party(entity_id) ON DELETE CASCADE,
    ideologia_qid  text NOT NULL CHECK (ideologia_qid ~ '^Q[0-9]+$'),
    etiqueta       text,
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'unknown',
    certain  daterange GENERATED ALWAYS AS (hist.rango(start_latest,   end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest))   STORED,
    src_ref        text NOT NULL,
    note           text NOT NULL DEFAULT '',
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id),
    CONSTRAINT party_ideology_src_ref_unica UNIQUE (assertion_id, src_ref)
);
CREATE INDEX ix_party_ideology_party ON hist.party_ideology (party_id);
COMMENT ON TABLE hist.party_ideology IS
'Ideologia de un partido (P1142) tal cual la da Wikidata: QID y etiqueta, sin traducir a ningun eje. Solo para la ficha.';

-- ── 4. Vistas: interpretacion por defecto, lo editorial prevalece ───────────────

-- Sin CTE a proposito: con la vista escrita como `WITH base AS (...)` (la forma de la 108) el
-- filtro de quien la consulta (`person_id = X`) no llega a la tabla y cada llamada de
-- hist.partido_de recorria todas las afiliaciones dos veces. Asi usa los indices.

CREATE VIEW hist.v_affiliation AS
SELECT f.*, a.evidence_kind, a.confidence,
       COALESCE(s.title, 'Editorial') AS fuente,
       COALESCE(s.license, 'editorial') AS licencia,
       (a.source_id IS NULL) AS editorial
  FROM hist.affiliation f
  JOIN hist.assertion a ON a.id = f.assertion_id
  JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
  JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
  LEFT JOIN hist.source s ON s.entity_id = a.source_id
 WHERE a.source_id IS NULL
    OR NOT EXISTS (
        SELECT 1 FROM hist.affiliation e
          JOIN hist.assertion ea ON ea.id = e.assertion_id AND ea.source_id IS NULL
          JOIN hist.interpretation_assertion eia ON eia.assertion_id = ea.id
          JOIN hist.interpretation ei ON ei.id = eia.interpretation_id AND ei.is_default
         WHERE e.person_id = f.person_id AND e.possible && f.possible);
COMMENT ON VIEW hist.v_affiliation IS
'hist.affiliation segun la interpretacion por defecto, con fuente y licencia (editorial si no hay fuente). Una fila de fuente se oculta si una editorial de la misma persona se solapa con ella (108).';

CREATE VIEW hist.v_party_position AS
SELECT pp.*, pol.label AS posicion_label, pol.eje, a.evidence_kind, a.confidence,
       COALESCE(s.title, 'Editorial') AS fuente,
       COALESCE(s.license, 'editorial') AS licencia,
       (a.source_id IS NULL) AS editorial
  FROM hist.party_position pp
  JOIN hist.posicion_politica pol ON pol.key = pp.posicion
  JOIN hist.assertion a ON a.id = pp.assertion_id
  JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
  JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
  LEFT JOIN hist.source s ON s.entity_id = a.source_id
 WHERE a.source_id IS NULL
    OR NOT EXISTS (
        SELECT 1 FROM hist.party_position e
          JOIN hist.assertion ea ON ea.id = e.assertion_id AND ea.source_id IS NULL
          JOIN hist.interpretation_assertion eia ON eia.assertion_id = ea.id
          JOIN hist.interpretation ei ON ei.id = eia.interpretation_id AND ei.is_default
         WHERE e.party_id = pp.party_id AND e.possible && pp.possible);
COMMENT ON VIEW hist.v_party_position IS
'hist.party_position segun la interpretacion por defecto, con etiqueta y eje de la posicion. Una fila de fuente se oculta si una editorial del mismo partido se solapa con ella (108).';
