-- Mandatos subnacionales: presidentes de comunidad autonoma y gobernadores de EE. UU.
--
-- POR QUE. `hist.tenure` (053) solo tenia mandatos de polities nacionales, cargados sin
-- identidad de fila: el cargador viejo deduplica comparando fechas y crea una afirmacion nueva
-- en cada pasada. Los gobiernos de las CCAA y de los estados vienen de otra consulta (P39 de
-- las personas sobre el cargo de la unidad) y tienen que poder relanzarse sin duplicar ni
-- dejar huerfanos, como `hist.relation` (107).
--
-- QUE CAMBIA.
--   * `src_ref` (enunciado de Wikidata o clave del CSV) y `UNIQUE (assertion_id, src_ref)`:
--     la idempotencia de las cargas nuevas. Las filas viejas quedan con NULL y no chocan
--     (en un UNIQUE dos NULL son distintos).
--   * `attrs`: de que propiedad sale la fila, si se recorto a la fecha `desde` del cargo...
--   * `polity_id` ya era una FK a `public.entities` y admite el `entity_id` de la geo.entidad
--     de la CCAA o del estado: NO se crea una hist.polity por cada una (hist-ohm-sync, 134, le
--     crearia una segunda geo.entidad duplicada).
--   * `hist.v_mandato`: los mandatos de la interpretacion por defecto con su fuente, donde lo
--     editorial prevalece (patron de la 108) por (polity_id, role).
--
-- `hist.v_tenure` (053, `t.*` congelado al crearla) no cambia y no depende de las columnas
-- nuevas.

ALTER TABLE hist.tenure
    ADD COLUMN src_ref text,
    ADD COLUMN attrs jsonb NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE hist.tenure
    ADD CONSTRAINT tenure_src_ref_unica UNIQUE (assertion_id, src_ref),
    ADD CONSTRAINT tenure_attrs_objeto CHECK (jsonb_typeof(attrs) = 'object');
COMMENT ON COLUMN hist.tenure.polity_id IS
'La entidad gobernada: una hist.polity o el entity_id de la geo.entidad de una unidad subnacional (CCAA, estado de EE. UU.).';
COMMENT ON COLUMN hist.tenure.src_ref IS
'Identidad de la fila dentro de su afirmacion (wd:<enunciado>, clave de hist_gobiernos.csv). NULL en las filas de load_wikidata_hist.py, anteriores a la 152.';
COMMENT ON COLUMN hist.tenure.attrs IS
'{"prop": "P39"|"P6", "unidad_wd": <QID del cargo o de la unidad>, "recortada": true si empezaba antes de la fecha desde del cargo}.';

-- Lo editorial prevalece: una fila de fuente se oculta si una editorial del mismo (polity, rol)
-- dice lo mismo, es decir, es de la misma persona y se solapa, o es de otra persona y se solapa
-- mas de 31 dias. La tolerancia es la de `gobiernos.TOLERANCIA_DIAS`: sin ella un mandato
-- editorial con fechas al año taparia entero al titular siguiente por unos dias de solape.
-- Sin CTE (como las vistas de la 151): el filtro `polity_id = X` de hist.gobierno_en llega
-- al indice (polity_id, role) en vez de recorrer todos los mandatos en cada llamada.
CREATE VIEW hist.v_mandato AS
SELECT t.id, t.person_id, t.polity_id, t.role, t.title, t.ordinal, t.dynasty_id,
       t.de_facto, t.de_jure, t.on_behalf_of, t.start_earliest, t.start_latest,
       t.end_earliest, t.end_latest, t.precision, t.certain, t.possible,
       t.start_event_id, t.end_event_id, t.note, t.assertion_id, t.src_ref, t.attrs,
       a.evidence_kind, a.confidence,
       COALESCE(s.title, 'Editorial') AS fuente,
       COALESCE(s.license, 'editorial') AS licencia,
       (a.source_id IS NULL) AS editorial
  FROM hist.tenure t
  JOIN hist.assertion a ON a.id = t.assertion_id
  JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
  JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
  LEFT JOIN hist.source s ON s.entity_id = a.source_id
 WHERE a.source_id IS NULL
    OR NOT EXISTS (
        SELECT 1 FROM hist.tenure e
          JOIN hist.assertion ea ON ea.id = e.assertion_id AND ea.source_id IS NULL
          JOIN hist.interpretation_assertion eia ON eia.assertion_id = ea.id
          JOIN hist.interpretation ei ON ei.id = eia.interpretation_id AND ei.is_default
         WHERE e.polity_id = t.polity_id AND e.role = t.role AND e.possible && t.possible
           AND (e.person_id = t.person_id
                OR lower_inf(e.possible * t.possible) OR upper_inf(e.possible * t.possible)
                OR upper(e.possible * t.possible) - lower(e.possible * t.possible) > 31));
COMMENT ON VIEW hist.v_mandato IS
'Mandatos (hist.tenure) de la interpretacion por defecto, con fuente, licencia y si son editoriales. Una fila de fuente se oculta si una editorial del mismo polity y rol la contradice: misma persona con vigencia solapada, u otra persona solapada mas de 31 dias (108).';
