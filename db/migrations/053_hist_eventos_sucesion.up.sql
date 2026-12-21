-- Fase 5 del modelo historico: eventos, sucesiones y mandatos.
--
-- POR QUE. Las fases 1-4 (051, 052) trajeron 1.633 entidades politicas y sus lindes
-- fechadas, identificadas por QID de Wikidata. Pero una linde que aparece y desaparece no
-- dice POR QUE: quien la sucedio, quien la goberno, que hecho la abrio o la cerro. Eso es
-- lo que Wikidata SI afirma con P1365/P1366 (sustituye a / sustituido por), P35/P6 (jefe
-- de Estado / jefe de gobierno, con P580/P582 de inicio y fin) y P571/P576 (fecha de
-- fundacion / disolucion). Sin estas tres tablas esa informacion no tiene donde caer.
--
-- QUE NO SE TOCA. `hist.polity`, `hist.territory`, `hist.territory_shape`, `hist.tie` y
-- `hist.entity_name` quedan exactamente igual salvo por los dos `*_event_id` aditivos y
-- anulables del punto 4. Ni una fila de las que afirmo OpenHistoricalMap se reescribe:
-- todo lo que trae este script cuelga de una afirmacion NUEVA con fuente 'Wikidata',
-- igual que ya hizo `load_ohm_codes.py` para los codigos ISO.
--
-- POR QUE `de_facto`/`de_jure` SON NULL Y NO false. Wikidata no dice nunca si un jefe de
-- Estado ejercio el poder de verdad o solo tuvo el titulo: P35/P6 solo dan el hecho y las
-- fechas. Poner `false` seria afirmar una ausencia que la fuente no afirma. NULL es la
-- unica respuesta honesta: "esta fuente no se pronuncia".
--
-- POR QUE `succession_kind='unspecified'` Y `continuity='unknown'`. P1365/P1366 dice
-- QUE una entidad sustituye a otra, nunca COMO (continuacion, escision, fusion...). El
-- catalogo del plan (fase 10) no preveia una sucesion sin tipo conocido; sin esta clave
-- cada fila de Wikidata obligaria a adivinar un tipo que la fuente no da.

-- ── 1. Eventos ──────────────────────────────────────────────────────────────────
--
-- Un evento es una entidad mas (`entity_type='event'`), igual que polity o territory: asi
-- puede tener participantes con rol propio sin una tabla puente distinta por caso de uso.

CREATE TABLE hist.event (
    entity_id      uuid PRIMARY KEY REFERENCES public.entities(id),
    event_kind     text NOT NULL,
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'year',
    certain  daterange GENERATED ALWAYS AS (hist.rango(start_latest,   end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest))   STORED,
    place_id       uuid REFERENCES hist.territory(entity_id),
    note           text NOT NULL DEFAULT '',
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id)
);
CREATE INDEX ix_event_kind     ON hist.event (event_kind);
CREATE INDEX ix_event_possible ON hist.event USING gist (possible);
COMMENT ON TABLE hist.event IS
'Un hecho puntual o acotado que causa o acompaña cambios: creacion, disolucion, conquista, tratado... Es la entidad que enlazan start_event_id/end_event_id de tie, tenure, succession y territory_shape.';
COMMENT ON COLUMN hist.event.place_id IS 'Donde ocurrio, si se sabe y si tiene sentido (una disolucion puede no tener lugar).';

CREATE TABLE hist.event_participant (
    event_id       uuid NOT NULL REFERENCES hist.event(entity_id) ON DELETE CASCADE,
    participant_id uuid NOT NULL REFERENCES public.entities(id),
    role           text NOT NULL,
    note           text NOT NULL DEFAULT '',
    PRIMARY KEY (event_id, participant_id, role)
);
CREATE INDEX ix_event_participant_rev ON hist.event_participant (participant_id);
COMMENT ON TABLE hist.event_participant IS
'Quien tomo parte en un evento y con que papel: victor, derrotado, firmante, mediador, garante, beligerante, cedente, cesionario, sujeto.';

-- ── 2. Sucesiones ───────────────────────────────────────────────────────────────
--
-- Sin UNIQUE(predecessor_id, successor_id): dos fuentes pueden afirmar la misma arista con
-- distinto `succession_kind` -continuacion segun una, disolucion segun otra- y esa
-- coexistencia es precisamente lo que el modelo de afirmaciones existe para permitir.

CREATE TABLE hist.succession (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    predecessor_id  uuid NOT NULL REFERENCES public.entities(id),
    successor_id    uuid NOT NULL REFERENCES public.entities(id),
    succession_kind text NOT NULL,
    continuity      text NOT NULL DEFAULT 'unknown',
    share           numeric,
    event_id        uuid REFERENCES hist.event(entity_id),
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'year',
    certain  daterange GENERATED ALWAYS AS (hist.rango(start_latest,   end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest))   STORED,
    note            text NOT NULL DEFAULT '',
    assertion_id    uuid NOT NULL REFERENCES hist.assertion(id)
);
CREATE INDEX ix_succession_pred     ON hist.succession (predecessor_id);
CREATE INDEX ix_succession_succ     ON hist.succession (successor_id);
CREATE INDEX ix_succession_possible ON hist.succession USING gist (possible);
COMMENT ON COLUMN hist.succession.share IS 'Reparto informativo en una particion (p. ej. 0.4), cuando la fuente lo cuantifica. NULL = no cuantificado.';
COMMENT ON TABLE hist.succession IS
'Discontinuidad de identidad entre dos entidades. Un split o un merger son varias filas que comparten event_id, no una estructura especial.';

-- ── 3. Mandatos ─────────────────────────────────────────────────────────────────

CREATE TABLE hist.tenure (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    person_id      uuid NOT NULL REFERENCES public.entities(id),
    polity_id      uuid NOT NULL REFERENCES public.entities(id),
    role           text NOT NULL,
    title          text,
    ordinal        text,
    dynasty_id     uuid REFERENCES public.entities(id),
    de_facto       boolean,
    de_jure        boolean,
    on_behalf_of   uuid REFERENCES public.entities(id),
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'year',
    certain  daterange GENERATED ALWAYS AS (hist.rango(start_latest,   end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest))   STORED,
    start_event_id uuid REFERENCES hist.event(entity_id),
    end_event_id   uuid REFERENCES hist.event(entity_id),
    note           text NOT NULL DEFAULT '',
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id)
);
CREATE INDEX ix_tenure_polity_role ON hist.tenure (polity_id, role);
CREATE INDEX ix_tenure_person      ON hist.tenure (person_id);
CREATE INDEX ix_tenure_possible    ON hist.tenure USING gist (possible);
COMMENT ON COLUMN hist.tenure.de_facto IS 'NULL = la fuente no se pronuncia. Wikidata (P35/P6) nunca lo dice: afirmar true o false seria hablar por ella.';
COMMENT ON COLUMN hist.tenure.de_jure IS 'NULL = la fuente no se pronuncia. Mismo motivo que de_facto.';
COMMENT ON TABLE hist.tenure IS
'Quien goberno que entidad politica, con que papel. Corregencias y regencias son filas con intervalos solapados: no hay EXCLUDE que lo impida, a proposito.';

-- ── 4. Enganche de eventos a los hechos existentes ─────────────────────────────
--
-- Aditivo y anulable, tal como quedo pendiente en el diseño (§11): el mismo evento puede
-- cerrar una fila de `controls` y dejar abierta la de `sovereign_of`, que es como se
-- representa sin caso especial que "la guerra cambia el control pero no la soberania".

ALTER TABLE hist.tie            ADD COLUMN start_event_id uuid REFERENCES hist.event(entity_id);
ALTER TABLE hist.tie            ADD COLUMN end_event_id   uuid REFERENCES hist.event(entity_id);
ALTER TABLE hist.territory_shape ADD COLUMN start_event_id uuid REFERENCES hist.event(entity_id);
ALTER TABLE hist.territory_shape ADD COLUMN end_event_id   uuid REFERENCES hist.event(entity_id);

-- ── 5. Vistas: interpretacion por defecto ──────────────────────────────────────

CREATE VIEW hist.v_event AS
SELECT e.*, a.evidence_kind, a.confidence, s.title AS fuente, s.license AS licencia
FROM hist.event e
JOIN hist.assertion a ON a.id = e.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
LEFT JOIN hist.source s ON s.entity_id = a.source_id;

CREATE VIEW hist.v_succession AS
SELECT su.*, a.evidence_kind, a.confidence, s.title AS fuente, s.license AS licencia
FROM hist.succession su
JOIN hist.assertion a ON a.id = su.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
LEFT JOIN hist.source s ON s.entity_id = a.source_id;

CREATE VIEW hist.v_tenure AS
SELECT t.*, a.evidence_kind, a.confidence, s.title AS fuente, s.license AS licencia
FROM hist.tenure t
JOIN hist.assertion a ON a.id = t.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
LEFT JOIN hist.source s ON s.entity_id = a.source_id;

-- ── 6. Semillas de vocabulario ──────────────────────────────────────────────────

INSERT INTO hist.vocab (kind, key, label, descripcion, orden) VALUES
 ('event_kind','inception','Creacion','Fundacion o aparicion de una entidad politica (P571).', 10),
 ('event_kind','dissolution','Disolucion','Fin de una entidad politica (P576).', 20),
 ('event_kind','conquest','Conquista','', 30),
 ('event_kind','treaty','Tratado','', 40),
 ('event_kind','cession','Cesion','', 50),
 ('event_kind','annexation','Anexion','', 60),
 ('event_kind','independence','Independencia','', 70),
 ('event_kind','partition','Particion','', 80),
 ('event_kind','union','Union','', 90),
 ('event_kind','succession','Sucesion','', 100),
 ('event_kind','occupation','Ocupacion','', 110),
 ('event_kind','revolution','Revolucion','', 120),
 ('event_kind','war','Guerra','', 130),
 ('event_kind','battle','Batalla','', 140),
 ('event_kind','recognition','Reconocimiento','', 150),
 ('event_kind','plebiscite','Plebiscito','', 160);

INSERT INTO hist.vocab (kind, key, label, descripcion, orden) VALUES
 ('succession_kind','continuation','Continuacion','', 10),
 ('succession_kind','transformation','Transformacion','', 20),
 ('succession_kind','split','Escision','', 30),
 ('succession_kind','merger','Fusion','', 40),
 ('succession_kind','absorption','Absorcion','', 50),
 ('succession_kind','independence','Independencia','', 60),
 ('succession_kind','secession','Secesion','', 70),
 ('succession_kind','dissolution','Disolucion','', 80),
 ('succession_kind','restoration','Restauracion','', 90),
 ('succession_kind','disputed','Disputada','Las fuentes no coinciden en el tipo.', 100),
 ('succession_kind','unspecified','Sin especificar','Wikidata (P1365/P1366) afirma la arista pero no el tipo de discontinuidad.', 110);

INSERT INTO hist.vocab (kind, key, label, descripcion, orden) VALUES
 ('tenure_role','ruler','Gobernante','', 10),
 ('tenure_role','co_ruler','Corregente','', 20),
 ('tenure_role','regent','Regente','', 30),
 ('tenure_role','claimant','Pretendiente','', 40),
 ('tenure_role','provisional','Provisional','', 50),
 ('tenure_role','head_of_state','Jefe de Estado','Wikidata P35: distinto de "gobernante" cuando el sistema separa jefatura de Estado y de gobierno.', 60),
 ('tenure_role','head_of_government','Jefe de gobierno','Wikidata P6.', 70);

INSERT INTO hist.vocab (kind, key, label, descripcion, orden) VALUES
 ('continuity','full','Total','', 10),
 ('continuity','partial','Parcial','', 20),
 ('continuity','none','Ninguna','', 30),
 ('continuity','unknown','Desconocida','La fuente afirma la sucesion pero no se pronuncia sobre la continuidad juridica.', 40);

INSERT INTO hist.vocab (kind, key, label, descripcion, orden) VALUES
 ('participant_role','victor','Vencedor','', 10),
 ('participant_role','defeated','Derrotado','', 20),
 ('participant_role','signatory','Firmante','', 30),
 ('participant_role','mediator','Mediador','', 40),
 ('participant_role','guarantor','Garante','', 50),
 ('participant_role','belligerent','Beligerante','', 60),
 ('participant_role','cedent','Cedente','', 70),
 ('participant_role','cessionary','Cesionario','', 80),
 ('participant_role','subject','Sujeto','', 90);
