-- Relaciones politicas ENTRE AGENTES: colonia, dependencia, protectorado, vasallaje,
-- tributo, Estado cliente, union personal, alianza y pertenencia.
--
-- POR QUE. Hasta aqui el modelo historico solo sabia quien es soberano de que TERRITORIO
-- (`hist.tie`, 1.633 filas, todas `sovereign_of`). Que Cuba en 1850 dependa de España, que
-- Marruecos sea protectorado frances o que Francia este en la OTAN no cabia en ningun sitio:
-- `hist.tie` une polity -> territorio, meter al señor en `via_polity_id` lo deja fuera de los
-- indices, y una alianza no tiene territorio. `geo.entidad_jerarquia` no tiene cuatro fechas
-- ni afirmacion, y `public.relationships` tiene fechas `NOT NULL` sin incertidumbre ni fuente.
--
-- FORMA. `hist.relation` copia la de `hist.succession` (053): entidad <-> entidad, cuatro
-- fechas con `certain`/`possible` generados por `hist.rango`, y `assertion_id NOT NULL`. Sin
-- EXCLUDE ni UNIQUE de hecho: dos fuentes pueden contradecirse (decision 3 de la 051). La
-- idempotencia de las cargas la da `UNIQUE (assertion_id, src_ref)`.
--
-- DIRECCION. Siempre subordinado -> principal (`colony_of`: sujeto = colonia). Las simetricas
-- (`personal_union_with`, `allied_with`) se guardan UNA vez con sujeto < objeto y las vistas
-- las emiten en los dos sentidos. Un CHECK no puede leer el vocabulario, asi que lo hace un
-- trigger, que de paso hace de clave foranea contra `hist.vocab`.
--
-- QUE NO SE TOCA. Ninguna fila existente salvo cuatro claves de `tie_type` sin uso (0 filas)
-- que se desactivan: vasallaje, protectorado, tributo y condominio entre AGENTES viven ahora
-- aqui, y `hist.tie` se queda con lo territorial. Un solo sitio donde decirlo.

-- ── 1. Vocabulario ──────────────────────────────────────────────────────────────

ALTER TABLE hist.vocab ADD COLUMN simetrica boolean NOT NULL DEFAULT false;
COMMENT ON COLUMN hist.vocab.simetrica IS
'Solo para relation_type: la relacion se lee igual desde los dos extremos y se guarda una vez con subject_id < object_id.';

INSERT INTO hist.vocab (kind, key, label, label_inversa, descripcion, orden, simetrica) VALUES
 ('relation_type','colony_of','es colonia de','tiene por colonia a','Colonia, colonia de la corona, colonia autonoma.', 10, false),
 ('relation_type','dependency_of','es dependencia de','tiene por dependencia a','Territorio dependiente, dominio, mandato de la Sociedad de Naciones, fideicomiso de la ONU.', 20, false),
 ('relation_type','protectorate_of','es protectorado de','protege a','Protectorado o Estado protegido: conserva gobierno propio, cede exterior y defensa.', 30, false),
 ('relation_type','vassal_of','es vasallo de','tiene por vasallo a','Vasallaje, soberania feudal o paramountcy (estados principescos).', 40, false),
 ('relation_type','tributary_to','paga tributo a','recibe tributo de','Relacion tributaria. NO cambia quien es el soberano: hist.principal_en no la sigue.', 50, false),
 ('relation_type','client_of','es Estado cliente de','tiene por Estado cliente a','Estado cliente, titere o satelite: formalmente independiente, de hecho subordinado.', 60, false),
 ('relation_type','personal_union_with','en union personal con','en union personal con','Mismo monarca o dinastia sobre Estados que siguen siendo distintos.', 70, true),
 ('relation_type','allied_with','aliado de','aliado de','Alianza. attrs.organizacion apunta a la alianza cuando la hay.', 80, true),
 ('relation_type','member_of','es miembro de','tiene por miembro a','Pertenencia a una liga, confederacion, alianza u organizacion internacional.', 90, false);

INSERT INTO hist.vocab (kind, key, label, descripcion, orden) VALUES
 ('polity_kind','military_alliance','Alianza militar','Destino de member_of (OTAN, Triple Alianza). Se crea como polity para que sea un agente con ficha.', 205);

UPDATE hist.vocab SET activo = false
 WHERE kind = 'tie_type' AND key IN ('vassal_of','protectorate_of','tributary_to','condominium_with');

-- ── 2. La tabla ─────────────────────────────────────────────────────────────────

CREATE TABLE hist.relation (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_id     uuid NOT NULL REFERENCES public.entities(id),
    object_id      uuid NOT NULL REFERENCES public.entities(id),
    relation_type  text NOT NULL,
    attrs          jsonb NOT NULL DEFAULT '{}'::jsonb,
    event_id       uuid REFERENCES hist.event(entity_id),
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'year',
    certain  daterange GENERATED ALWAYS AS (hist.rango(start_latest,   end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest))   STORED,
    src_ref        text,
    note           text NOT NULL DEFAULT '',
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id),
    CONSTRAINT relation_no_reflexiva CHECK (subject_id <> object_id),
    CONSTRAINT relation_attrs_objeto CHECK (jsonb_typeof(attrs) = 'object'),
    CONSTRAINT relation_src_ref_unica UNIQUE (assertion_id, src_ref)
);
CREATE INDEX ix_relation_subject  ON hist.relation (subject_id, relation_type);
CREATE INDEX ix_relation_object   ON hist.relation (object_id, relation_type);
CREATE INDEX ix_relation_possible ON hist.relation USING gist (possible);
COMMENT ON TABLE hist.relation IS
'Relacion politica entre dos agentes (polity, persona, organizacion), siempre subordinado -> principal. Sin exclusividad: dos fuentes que se contradicen son dos filas.';
COMMENT ON COLUMN hist.relation.attrs IS
'Detalle que depende del tipo y de la fuente: {"organizacion": <entity_id>} en allied_with, {"fechas": "inicio:calificador,fin:clase"} con el origen de cada extremo, {"recortada": true} cuando el principal esta partido en fragmentos y la fila dura lo que el suyo.';
COMMENT ON COLUMN hist.relation.src_ref IS
'Identidad de la fila dentro de su afirmacion (enunciado de Wikidata, relacion de OHM, clave del CSV). Con assertion_id es lo que hace idempotente cada carga.';

CREATE FUNCTION hist.relation_valida() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_sim boolean;
BEGIN
    SELECT simetrica INTO v_sim FROM hist.vocab WHERE kind = 'relation_type' AND key = NEW.relation_type;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'hist.relation: relation_type % no esta en hist.vocab', NEW.relation_type
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_sim AND NEW.subject_id > NEW.object_id THEN
        RAISE EXCEPTION 'hist.relation: % es simetrica y se guarda con subject_id < object_id', NEW.relation_type
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
COMMENT ON FUNCTION hist.relation_valida() IS
'Clave foranea contra hist.vocab (kind=relation_type) y forma canonica de las simetricas. Un CHECK no puede leer otra tabla.';

CREATE TRIGGER tg_relation_valida BEFORE INSERT OR UPDATE OF relation_type, subject_id, object_id
    ON hist.relation FOR EACH ROW EXECUTE FUNCTION hist.relation_valida();

-- ── 3. Vista: el mundo segun la interpretacion por defecto ──────────────────────
--
-- Patron de `hist.v_tie`. Las simetricas salen dos veces (direccion 'directa' e 'inversa',
-- con los extremos cruzados) para que «los aliados de X» sea un WHERE subject_id = X y no
-- un OR. `licencia` es 'editorial' cuando la afirmacion no tiene fuente: asi
-- `SELECT DISTINCT licencia` dice de donde sale cada fila sin NULL ambiguos.

CREATE VIEW hist.v_relation AS
WITH base AS (
    SELECT r.*, a.evidence_kind, a.confidence,
           COALESCE(s.title, 'Editorial') AS fuente,
           COALESCE(s.license, 'editorial') AS licencia
      FROM hist.relation r
      JOIN hist.assertion a ON a.id = r.assertion_id
      JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
      JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
      LEFT JOIN hist.source s ON s.entity_id = a.source_id
)
SELECT b.id, b.subject_id, b.object_id, b.relation_type, 'directa'::text AS direccion,
       b.attrs, b.event_id, b.start_earliest, b.start_latest, b.end_earliest, b.end_latest,
       b.precision, b.certain, b.possible, b.src_ref, b.note, b.assertion_id,
       b.evidence_kind, b.confidence, b.fuente, b.licencia
  FROM base b
UNION ALL
SELECT b.id, b.object_id, b.subject_id, b.relation_type, 'inversa'::text,
       b.attrs, b.event_id, b.start_earliest, b.start_latest, b.end_earliest, b.end_latest,
       b.precision, b.certain, b.possible, b.src_ref, b.note, b.assertion_id,
       b.evidence_kind, b.confidence, b.fuente, b.licencia
  FROM base b
  JOIN hist.vocab v ON v.kind = 'relation_type' AND v.key = b.relation_type AND v.simetrica;
COMMENT ON VIEW hist.v_relation IS
'hist.relation segun la interpretacion por defecto, con fuente y licencia. Las simetricas aparecen en los dos sentidos (direccion directa/inversa); las demas solo en el suyo (subordinado -> principal).';

-- ── 4. El principal vigente en una fecha ────────────────────────────────────────
--
-- Sube por colony_of | dependency_of | protectorate_of | vassal_of | client_of hasta el
-- agente que ya no depende de nadie en esa fecha (Kenia 1930 -> Reino Unido; un estado
-- principesco -> el Raj -> el Reino Unido). `tributary_to` NO se sigue: pagar tributo no
-- cambia quien manda. Tope de profundidad 8 y guarda de ciclos: una contradiccion entre
-- fuentes no puede colgar una consulta del mapa.
--
-- Desempate determinista, por si en la misma fecha hay dos principales afirmados: primero
-- la cadena mas larga (el de mas arriba), luego la que es CIERTA en esa fecha y no solo
-- posible, luego la confianza de la afirmacion, y al final el id.

CREATE FUNCTION hist.principal_en(p_entity uuid, p_fecha date)
RETURNS TABLE (principal_id uuid, directo_id uuid, relation_type text, profundidad integer, cadena uuid[])
LANGUAGE sql STABLE PARALLEL SAFE AS $$
    WITH RECURSIVE arista AS (
        SELECT v.subject_id, v.object_id, v.relation_type,
               (v.certain @> p_fecha) AS cierta,
               CASE v.confidence WHEN 'certain' THEN 0 WHEN 'probable' THEN 1
                                 WHEN 'possible' THEN 2 ELSE 3 END AS conf
          FROM hist.v_relation v
         WHERE v.direccion = 'directa'
           AND v.relation_type IN ('colony_of','dependency_of','protectorate_of','vassal_of','client_of')
           AND v.possible @> p_fecha
    ), sube AS (
        SELECT a.object_id AS cima, a.object_id AS directo, a.relation_type AS tipo, 1 AS prof,
               ARRAY[p_entity, a.object_id] AS cadena, a.cierta AS todo_cierto, a.conf AS peor_conf
          FROM arista a
         WHERE a.subject_id = p_entity
        UNION ALL
        SELECT a.object_id, s.directo, s.tipo, s.prof + 1, s.cadena || a.object_id,
               s.todo_cierto AND a.cierta, GREATEST(s.peor_conf, a.conf)
          FROM sube s
          JOIN arista a ON a.subject_id = s.cima
         WHERE s.prof < 8
           AND NOT a.object_id = ANY (s.cadena)
    )
    SELECT s.cima, s.directo, s.tipo, s.prof, s.cadena
      FROM sube s
     ORDER BY s.prof DESC, s.todo_cierto DESC, s.peor_conf, s.cima
     LIMIT 1
$$;
COMMENT ON FUNCTION hist.principal_en(uuid, date) IS
'El agente del que depende p_entity en p_fecha, subiendo la cadena de dependencias (colony/dependency/protectorate/vassal/client; no tributary). directo_id es el primer escalon y relation_type el tipo de ese escalon. Sin filas = no depende de nadie en esa fecha.';

-- ── 5. Proyeccion al modelo unico ───────────────────────────────────────────────
--
-- Lo unico que lee la app. Cada extremo se resuelve a `geo.entidad.id` por el codigo
-- `hist_polity` (211 polities viven dentro de la entidad del pais actual, 081) y si no,
-- por `entity_id` (organizaciones y polities con entidad propia). Cada relacion sale una
-- vez por cada extremo, con `direccion` en el vocabulario del explorador
-- ('saliente' = la entidad es el sujeto, 'entrante' = es el objeto) y la etiqueta ya
-- elegida (label o label_inversa) del vocabulario, no de un mapa en el codigo.

CREATE VIEW geo.v_entidad_relacion AS
WITH r AS (
    SELECT v.*, x.label, x.label_inversa
      FROM hist.v_relation v
      JOIN hist.vocab x ON x.kind = 'relation_type' AND x.key = v.relation_type
     WHERE v.direccion = 'directa'
), ext AS (
    SELECT r.*,
           COALESCE(cs.entidad_id, es.id) AS sujeto_entidad,
           COALESCE(co.entidad_id, eo.id) AS objeto_entidad
      FROM r
      LEFT JOIN geo.entidad_codigo cs ON cs.esquema = 'hist_polity' AND cs.codigo = r.subject_id::text
      LEFT JOIN geo.entidad es ON es.entity_id = r.subject_id
      LEFT JOIN geo.entidad_codigo co ON co.esquema = 'hist_polity' AND co.codigo = r.object_id::text
      LEFT JOIN geo.entidad eo ON eo.entity_id = r.object_id
)
SELECT 'h:' || e.id::text AS id, e.id AS relation_id,
       e.sujeto_entidad AS entidad_id, e.objeto_entidad AS otra_entidad_id,
       e.relation_type AS tipo, e.label AS etiqueta, 'saliente'::text AS direccion,
       o.nombre AS otro_nombre, 'entidad:id:' || o.id AS otro_urn, o.tipo AS otro_clase,
       e.possible AS vigencia, e.certain AS vigencia_cierta, e.precision,
       e.confidence, e.evidence_kind, e.fuente, e.licencia, e.attrs, e.assertion_id
  FROM ext e JOIN geo.entidad o ON o.id = e.objeto_entidad
 WHERE e.sujeto_entidad IS NOT NULL
UNION ALL
SELECT 'h:' || e.id::text, e.id,
       e.objeto_entidad, e.sujeto_entidad,
       e.relation_type, e.label_inversa, 'entrante',
       o.nombre, 'entidad:id:' || o.id, o.tipo,
       e.possible, e.certain, e.precision,
       e.confidence, e.evidence_kind, e.fuente, e.licencia, e.attrs, e.assertion_id
  FROM ext e JOIN geo.entidad o ON o.id = e.sujeto_entidad
 WHERE e.objeto_entidad IS NOT NULL;
COMMENT ON VIEW geo.v_entidad_relacion IS
'Relaciones entre agentes (hist.relation, interpretacion por defecto) vistas desde cada geo.entidad: una fila por extremo. direccion saliente = la entidad es el sujeto (es colonia de...), entrante = es el objeto (tiene por colonia a...). etiqueta ya resuelta del vocabulario.';

-- ── 6. Comando de la cola ───────────────────────────────────────────────────────
--
-- Solo el catalogo editorial se lanza desde /ingesta: es local y rapido. Los cargadores de
-- red (Wikidata, OHM) siguen siendo manuales, como los tres historicos que ya hay.

INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('hist-relaciones-load', 'Cargar relaciones historicas (catalogo editorial)',
     'Carga ingest/catalogs/hist_relaciones.csv en hist.relation como afirmacion editorial. '
     'Idempotente: borra solo las filas del catalogo que ya no estan en el CSV.',
     'geo', '[]', true, 300, false, 44)
ON CONFLICT (clave) DO NOTHING;
